"""Lokalny serwer HTTP (tylko biblioteka standardowa). Otwórz http://127.0.0.1:8765
w przeglądarce na drugim monitorze albo na telefonie w tej samej sieci."""

from __future__ import annotations

import json
import mimetypes
import re
import time
from functools import lru_cache
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from .classes import CLASSES, LABELS, SHORT
from .compose import compose
from .config import Config
from .heatmap import PHASES, MapGrid
from .autoupdate import AutoUpdater
from .live import LiveWatcher

WEB_DIR = Path(__file__).parent / "web"
SAFE_NAME = re.compile(r"^[A-Za-z0-9_\-]+$")


class App:
    def __init__(self, cfg: Config):
        self.cfg = cfg
        self.classes = json.loads(cfg.classes_file.read_text()) if cfg.classes_file.exists() else {}
        self.names = json.loads(cfg.names_file.read_text()) if cfg.names_file.exists() else {}
        ids = json.loads(cfg.vehicle_ids_file.read_text()) if cfg.vehicle_ids_file.exists() else {}
        self.specs = json.loads(cfg.specs_file.read_text()) if cfg.specs_file.exists() else {}
        self.updater = AutoUpdater(cfg, on_update=self._data_changed,
                                   log=lambda m: print(time.strftime("%H:%M:%S"), m, flush=True))
        self.watcher = LiveWatcher(cfg.game_dir, self.classes, self.names, {int(k): v for k, v in ids.items()},
                                   cfg.maps_dir, on_battle_end=self.updater.notify_battle_end)

    def _data_changed(self) -> None:
        """Po auto-update: nowe nazwy map i świeże heatmapy bez restartu serwera."""
        if self.cfg.names_file.exists():
            self.names.update(json.loads(self.cfg.names_file.read_text()))
        App.grid.cache_clear()

    last_client = 0.0  # kiedy strona ostatnio pytała o stan (wot.sh nie otwiera wtedy drugiej karty)

    def state(self) -> dict:
        s = self.watcher.state
        s["data_version"] = self.updater.version
        s["last_update"] = self.updater.last
        return s

    def maps(self) -> list[dict]:
        names = {p.stem for p in self.cfg.heatmaps_dir.glob("*.npz")}
        names |= {p.name for p in self.cfg.maps_dir.glob("*") if p.is_dir()}
        out = []
        for name in sorted(names):
            out.append({
                "name": name,
                "display": self.names.get(name, name),
                "has_heatmap": (self.cfg.heatmaps_dir / f"{name}.npz").exists(),
            })
        return sorted(out, key=lambda m: (not m["has_heatmap"], m["display"]))

    def meta(self, name: str) -> dict:
        path = self.cfg.maps_dir / name / "meta.json"
        return json.loads(path.read_text()) if path.exists() else {}

    @lru_cache(maxsize=16)
    def grid(self, name: str) -> MapGrid | None:
        path = self.cfg.heatmaps_dir / f"{name}.npz"
        return MapGrid.load(name, path) if path.exists() else None

    def map_view(self, name: str, me: int, team: int, phase: str) -> dict:
        meta = self.meta(name)
        grid = self.grid(name)
        view = {
            "name": name,
            "display": self.names.get(name, name),
            "bounds": (grid.bounds if grid else None) or meta.get("bounds"),
            "bases": meta.get("bases", {}),
            "spawns": meta.get("spawns", {}),
            "minimap": f"/minimap/{name}.png" if meta.get("has_minimap") else None,
            "battles": [0, 0],
            "layers": [],
        }
        if grid is not None:
            view.update(compose(grid, me, team, phase, self.cfg.damage_share))
        return view


def make_handler(app: App):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt, *args):  # cisza w konsoli
            pass

        def _json(self, obj, status=HTTPStatus.OK):
            body = json.dumps(obj, ensure_ascii=False).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def _file(self, path: Path):
            if not path.is_file():
                return self._json({"error": "not found"}, HTTPStatus.NOT_FOUND)
            body = path.read_bytes()
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", mimetypes.guess_type(path.name)[0] or "application/octet-stream")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            url = urlparse(self.path)
            q = {k: v[0] for k, v in parse_qs(url.query).items()}
            p = url.path

            if p == "/api/state":
                if q.get("client") == "1":
                    app.last_client = time.time()
                return self._json(app.state())
            if p == "/api/clients":
                return self._json({"seconds_since_poll": round(time.time() - app.last_client, 1)
                                   if app.last_client else None})
            if p == "/api/meta":
                return self._json({
                    "classes": [{"id": i, "short": SHORT[i], "label": LABELS[i]} for i in range(len(CLASSES))],
                    "phases": list(PHASES) + ["all"],
                    "phase_bounds": [app.cfg.phase_early, app.cfg.phase_mid],
                    "maps": app.maps(),
                })
            if p == "/api/vehicles":
                # parametry z plików gry: zasięg widzenia, zasięg działa, prędkość pocisku
                return self._json(app.specs)
            if p == "/api/map":
                name = q.get("name", "")
                try:
                    me, team = int(q.get("cls", "1")), int(q.get("team", "1"))
                except ValueError:
                    return self._json({"error": "zły parametr"}, HTTPStatus.BAD_REQUEST)
                phase = q.get("phase", "all")
                if (not SAFE_NAME.match(name) or me not in range(len(CLASSES))
                        or team not in (1, 2) or phase not in (*PHASES, "all")):
                    return self._json({"error": "zły parametr"}, HTTPStatus.BAD_REQUEST)
                return self._json(app.map_view(name, me, team, phase))
            m = re.match(r"^/minimap/([A-Za-z0-9_\-]+)\.png$", p)
            if m:
                return self._file(app.cfg.maps_dir / m.group(1) / "minimap.png")
            if p == "/":
                return self._file(WEB_DIR / "index.html")
            if re.match(r"^/[a-z]+\.(js|css)$", p):
                return self._file(WEB_DIR / p.lstrip("/"))
            return self._json({"error": "not found"}, HTTPStatus.NOT_FOUND)

    return Handler


def serve(cfg: Config, host: str = "127.0.0.1") -> None:
    app = App(cfg)
    app.watcher.start()
    app.updater.start()  # auto-update po bitwie (gdy jest game_dir) + przeładowanie po imporcie
    httpd = ThreadingHTTPServer((host, cfg.port), make_handler(app))
    live = (f"{cfg.game_dir}/game.log + replays/temp.wotreplay" if cfg.game_dir
            else "wyłączone (ustaw game_dir w config.toml)")
    print(f"Serwer: http://{host}:{cfg.port}\nWykrywanie bitwy: {live}", flush=True)
    if cfg.live_replays_dir:
        print("Auto-update heatmap po każdej bitwie: włączony", flush=True)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
