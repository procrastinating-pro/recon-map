import json
import math

import numpy as np
import pytest

from tests.fakes import damage_packet, pack_xml, position_packet, write_replay
from wotmap import packed_xml
from wotmap.classes import HT, MT, SPG, TD, class_from_tags
from wotmap.compose import compose, layer_specs
from wotmap.config import Config
from wotmap.gamefiles import parse_arena
from wotmap.heatmap import DEATH, DMG, MapGrid, add_replay, build, collect, collect_tracks, format_ok
from wotmap.live import LiveWatcher
from wotmap.packed_xml import Node
from wotmap.replay import ReplayError, iter_positions, read_battle, read_header

VEHICLES = {
    "101": {"name": "me", "team": 1, "vehicleType": "ussr:R04_T-34"},
    "102": {"name": "ally_arty", "team": 1, "vehicleType": "france:F_Arty"},
    "201": {"name": "enemy_heavy", "team": 2, "vehicleType": "germany:G_Tiger"},
    "202": {"name": "enemy_td", "team": 2, "vehicleType": "uk:GB_TD"},
}
CLASSES = {"ussr:R04_T-34": MT, "france:F_Arty": SPG, "germany:G_Tiger": HT, "uk:GB_TD": TD}
HEADER = {"mapName": "19_monastery", "mapDisplayName": "Klasztor", "playerName": "me",
          "playerVehicle": "ussr-R04_T-34", "dateTime": "23.12.2026 20:00:00", "vehicles": VEHICLES}


def make_battle_packets():
    pk = []
    for t in range(0, 300):
        # odliczanie: wszyscy na spawnie do t=30
        moving = max(0, t - 30)
        pk.append(position_packet(t + 0.5, 101, -300 + min(moving, 200) * 2.0, -300))  # MT jedzie
        pk.append(position_packet(t + 0.5, 102, -400, -400))                            # arta stoi
        pk.append(position_packet(t + 0.5, 201, 200, 200))                              # HT stoi
        if t % 2 == 0:
            pk.append(position_packet(t + 0.2, 202, 350 - min(moving, 50), 100))         # TD
    pk.append((0x05, 1.0, b"\x01\x02\x03"))  # inny pakiet – ma być pominięty
    return pk


@pytest.fixture
def replay_file(tmp_path):
    results = [{"vehicles": {}}, {"101": {"isAlive": True}, "102": {"isAlive": True},
                                  "201": {"isAlive": False}, "202": {"isAlive": True}}]
    return write_replay(tmp_path / "b.wotreplay", HEADER, make_battle_packets(), results)


@pytest.fixture
def cfg(tmp_path):
    c = Config(data_dir=tmp_path / "data", grid=32)
    c.data_dir.mkdir()
    c.classes_file.write_text(json.dumps(CLASSES))
    (c.maps_dir / "19_monastery").mkdir(parents=True)
    (c.maps_dir / "19_monastery" / "meta.json").write_text(json.dumps({"bounds": [-500, -500, 500, 500]}))
    return c


def test_header(replay_file):
    r = read_header(replay_file)
    assert r.map_name == "19_monastery"
    assert r.player_team == 1
    assert r.player_vehicle_type == "ussr:R04_T-34"
    assert r.alive_at_end()[201] is False


def test_positions_roundtrip(replay_file):
    pos = list(iter_positions(read_header(replay_file)))
    assert len(pos) == 300 * 3 + 150
    clock, vid, x, y, z = pos[0]
    assert vid == 101 and (x, z) == (-300, -300) and y == 50


def test_bad_file(tmp_path):
    p = tmp_path / "x.wotreplay"
    p.write_bytes(b"\0" * 4)
    with pytest.raises(ReplayError):
        read_header(p)


def test_heatmap_layers(replay_file, cfg):
    r = read_header(replay_file)
    g = MapGrid("19_monastery", [-500, -500, 500, 500], 32)
    stats = add_replay(g, r, collect_tracks(r, cfg), CLASSES, cfg)
    assert stats["vehicles"] == 4 and stats["unknown_class"] == 0
    occ, stat, good = g.data[:3]
    hr, hc = g.cell(200, 200)
    # wrogi HT stał cały czas → dużo "stoi w miejscu", ale zginął → mała waga "good"
    assert stat[1, HT, :, hr, hc].sum() > 200
    assert good[1, HT].sum() == pytest.approx(occ[1, HT].sum() * cfg.dead_weight)
    # MT jeździł → mało "stat" w stosunku do obecności
    assert stat[0, MT].sum() < occ[0, MT].sum()
    # odliczanie (pierwsze 30 s) pominięte
    assert occ[0, SPG].sum() < 300
    assert g.battles.tolist() == [1, 0]


def test_compose_per_class(replay_file, cfg):
    r = read_header(replay_file)
    g = MapGrid("19_monastery", [-500, -500, 500, 500], 32)
    add_replay(g, r, collect_tracks(r, cfg), CLASSES, cfg)

    arty = compose(g, SPG, team=1, phase="all")
    targets = next(l for l in arty["layers"] if l["id"] == "targets")
    t = np.array(targets["grid"])
    hr, hc = g.cell(200, 200)
    assert t[hr, hc] == t.max() == 1.0  # stojący wrogi HT to cel nr 1

    # z perspektywy drużyny 2 "cele" to stojąca drużyna 1 (arta na -400,-400)
    rev = np.array(next(l for l in compose(g, SPG, 2, "all")["layers"] if l["id"] == "targets")["grid"])
    ar, ac = g.cell(-400, -400)
    assert rev[ar, ac] > 0.5

    for cls in range(5):
        ids = [s["id"] for s in layer_specs(cls)]
        assert "positions" in ids
        out = compose(g, cls, 1, "early")
        assert len(out["layers"]) == len(ids)


def test_build_cli(replay_file, cfg):
    build([replay_file, replay_file], cfg)
    g = MapGrid.load("19_monastery", cfg.heatmaps_dir / "19_monastery.npz")
    assert g.battles.tolist() == [2, 0]
    assert json.loads(cfg.names_file.read_text())["19_monastery"] == "Klasztor"
    build([replay_file], cfg)  # domyślnie od zera
    assert MapGrid.load("19_monastery", cfg.heatmaps_dir / "19_monastery.npz").battles.tolist() == [1, 0]


def test_live_replay_only(tmp_path, replay_file):
    """Bez game.log: wykrywanie tylko z temp.wotreplay."""
    (tmp_path / "replays").mkdir()
    w = LiveWatcher(tmp_path, CLASSES)
    w.poll_once()
    assert w.state["status"] == "idle"
    temp = tmp_path / "replays" / "temp.wotreplay"
    temp.write_bytes(b"")  # gra tworzy pusty plik po bitwie
    w.poll_once()
    assert w.state["status"] == "idle"
    replay_file.replace(temp)
    w.poll_once()
    s = w.state
    assert s["status"] == "battle" and s["map"] == "19_monastery" and s["vehicle_class"] == MT and s["team"] == 1
    temp.unlink()
    w.poll_once()
    assert w.state["status"] == "idle" and w.state["last"]["map"] == "19_monastery"


LOG_HANGAR = "[2026-12-23 07:06:22.237] [INFO] [Main] [C++] Statistics: enter space spaces/h41_newyear_2027\n"
LOG_LOAD = ("[2026-12-23 07:07:41.224] [INFO] [Main] [C++] Statistics: leave space spaces/h41_newyear_2027\n"
            "[2026-12-23 07:07:43.030] [NOTICE] [Main] [SCRIPT] [scripts/client/game.py, 415] "
            "[SPACE] Loading space: spaces/19_monastery\n")
LOG_BACK = ("[2026-12-23 07:17:21.000] [INFO] [Main] [C++] Statistics: leave space spaces/19_monastery\n"
            "[2026-12-23 07:17:22.000] [NOTICE] [Main] [SCRIPT] [scripts/client/game.py, 415] "
            "[SPACE] Loading space: spaces/h41_newyear_2027\n")


def test_live_from_game_log(tmp_path, replay_file):
    (tmp_path / "replays").mkdir()
    log = tmp_path / "game.log"
    log.write_text("start\n" + LOG_HANGAR)
    w = LiveWatcher(tmp_path, CLASSES, {"19_monastery": "Klasztor"})
    w.poll_once()
    assert w.state["status"] == "idle"

    # stary, pusty temp.wotreplay nie przeszkadza; mapa z logu od razu
    (tmp_path / "replays" / "temp.wotreplay").write_bytes(b"")
    with log.open("a") as f:
        f.write(LOG_LOAD + "[2026-12-23 07:07:44.000] niedokończona linia")
    w.poll_once()
    s = w.state
    assert s["status"] == "battle" and s["map"] == "19_monastery" and s["map_display"] == "Klasztor"
    assert s["team"] is None and s["source"] == "log"
    started = s["started"]

    # gdy gra zapisze nagłówek replaya, dochodzi drużyna i klasa; czas startu bez zmian
    replay_file.replace(tmp_path / "replays" / "temp.wotreplay")
    w.poll_once()
    s = w.state
    assert s["team"] == 1 and s["vehicle_class"] == MT and s["source"] == "replay" and s["started"] == started

    with log.open("a") as f:
        f.write("\n" + LOG_BACK)
    w.poll_once()
    assert w.state["status"] == "idle" and w.state["last"]["map"] == "19_monastery"


def test_live_log_ignores_replay_of_other_map(tmp_path, replay_file):
    (tmp_path / "replays").mkdir()
    replay_file.replace(tmp_path / "replays" / "temp.wotreplay")  # 19_monastery
    (tmp_path / "game.log").write_text(LOG_LOAD.replace("19_monastery", "34_redshire"))
    w = LiveWatcher(tmp_path, CLASSES)
    w.poll_once()
    assert w.state["map"] == "34_redshire" and w.state["team"] is None


def test_live_server_started_mid_battle(tmp_path):
    """Serwer odpalony w trakcie bitwy: bitwa jest w końcówce logu."""
    (tmp_path / "game.log").write_text("x\n" * 1000 + LOG_HANGAR + LOG_LOAD)
    w = LiveWatcher(tmp_path, CLASSES)
    w.poll_once()
    assert w.state["status"] == "battle" and w.state["map"] == "19_monastery"


def test_packed_xml_roundtrip():
    root = Node("root", children=[
        Node("R04_T-34", children=[Node("id", "5"), Node("tags", "mediumTank premium")]),
        Node("G_Tiger", children=[Node("tags", "heavyTank"), Node("level", "7"), Node("flag", "x")]),
    ])
    data = pack_xml(root, typed={"level": 7, "flag": True})
    parsed = packed_xml.parse(data)
    assert [c.name for c in parsed.children] == ["R04_T-34", "G_Tiger"]
    assert parsed.text("R04_T-34/tags") == "mediumTank premium"
    assert parsed.text("G_Tiger/level") == "7"
    assert parsed.text("G_Tiger/flag") == "true"
    assert class_from_tags(parsed.text("G_Tiger/tags")) == HT


def test_parse_arena_packed():
    root = Node("root", children=[
        Node("boundingBox", children=[Node("bottomLeft", "-400 -400"), Node("upperRight", "400 400")]),
        Node("gameplayTypes", children=[Node("ctf", children=[
            Node("teamBasePositions", children=[
                Node("team1", children=[Node("position1", "-300 -300")]),
                Node("team2", children=[Node("position1", "300 300")]),
            ]),
            Node("teamSpawnPoints", children=[
                Node("team1", children=[Node("position", "-350 -320"), Node("position", "-330 -350")]),
                Node("team2", children=[Node("position", "350 320")]),
            ]),
        ])]),
    ])
    meta = parse_arena(packed_xml.parse(pack_xml(root)))
    assert meta["bounds"] == [-400, -400, 400, 400]
    assert meta["bases"]["2"] == [[300, 300]]
    assert len(meta["spawns"]["1"]) == 2


def test_text_xml():
    n = packed_xml.parse(b"<x.xml><boundingBox><bottomLeft>-1 -2</bottomLeft></boundingBox></x.xml>")
    assert n.text("boundingBox/bottomLeft") == "-1 -2"


def test_compact_descr():
    from wotmap.gamefiles import compact_descr
    assert compact_descr("germany", 35) == 8977  # G49_G_Panther, sprawdzone w game.log
    assert compact_descr("atlantis", 1) is None


LOG_TIPS = ("[2026-12-23 07:47:17.829] [INFO] [Main] [SCRIPT] [helpers.tips] Tips context for battle: "
            "{'battlesCount': 925, 'vehicleType': VehicleTypeInfoVO(compactDescr = 8977), 'arenaType': None}\n")


def test_live_vehicle_from_log(tmp_path):
    log = tmp_path / "game.log"
    log.write_text(LOG_HANGAR)
    classes = {"germany:G49_G_Panther": SPG}
    w = LiveWatcher(tmp_path, classes, vehicle_ids={8977: "germany:G49_G_Panther"})
    w.poll_once()
    with log.open("a") as f:
        f.write(LOG_TIPS + LOG_LOAD)  # w prawdziwym logu podpowiedź bywa przed ładowaniem mapy
    w.poll_once()
    s = w.state
    assert s["map"] == "19_monastery" and s["vehicle"] == "germany:G49_G_Panther" and s["vehicle_class"] == SPG
    assert s["team"] is None
    with log.open("a") as f:
        f.write(LOG_BACK)
    w.poll_once()
    assert w.state["status"] == "idle" and w._log_vehicle is None


def _raw_stream(packets):
    import struct
    return b"".join(struct.pack("<IIf", len(p), t, c) + p for t, c, p in packets)


def test_live_team_from_spawn(tmp_path):
    """Trwająca bitwa: temp.wotreplay to surowe pakiety; drużyna z pozycji startowej."""
    (tmp_path / "replays").mkdir()
    mdir = tmp_path / "maps" / "19_monastery"
    mdir.mkdir(parents=True)
    (mdir / "meta.json").write_text(json.dumps({"bases": {"1": [[0, -400]], "2": [[0, 400]]}}))
    log = tmp_path / "game.log"
    log.write_text(LOG_HANGAR)
    w = LiveWatcher(tmp_path, CLASSES, maps_dir=tmp_path / "maps")
    w.poll_once()

    temp = tmp_path / "replays" / "temp.wotreplay"
    version = (0x18, 0.0, b"\x07\x00\x00\x002.4.2.0")
    temp.write_bytes(_raw_stream([version, position_packet(0, 777, 0, 0, 0), position_packet(0, 555, 10, 350)]))
    with log.open("a") as f:
        f.write(LOG_LOAD + "[2026-12-23 08:00:31.025] [INFO] [Main] [SCRIPT] [Avatar] [INIT_STEPS] "
                           "Avatar.set_playerVehicleID 777\n")
    w.poll_once()
    assert w.state["team"] is None  # mój pojazd jeszcze w (0,0,0)

    with temp.open("ab") as f:
        f.write(_raw_stream([position_packet(1.0, 777, 20, 380)]))
    w.poll_once()
    assert w.state["team"] == 2 and w.state["source"] == "log+spawn"


def test_live_start_position_ignores_finished_replay(replay_file):
    from wotmap.replay import live_start_position
    assert live_start_position(replay_file, 101) is None


def test_autoupdate_after_battle(tmp_path, replay_file, cfg):
    import os
    import shutil
    import time as _time
    from wotmap.autoupdate import AutoUpdater

    game = tmp_path / "game"
    (game / "replays").mkdir(parents=True)
    cfg.game_dir = game
    calls = []
    up = AutoUpdater(cfg, on_update=lambda: calls.append(1), log=lambda m: None)
    hm = cfg.heatmaps_dir / "19_monastery.npz"

    assert up.check() == [] and not hm.exists()

    last = game / "replays" / "replay_last_battle.wotreplay"
    shutil.copy(replay_file, last)
    os.utime(last, (_time.time(), _time.time()))
    assert up.check() == []  # świeżo zapisany: czekamy, aż gra skończy pisać

    old = _time.time() - 10
    os.utime(last, (old, old))
    assert len(up.check()) == 1 and up.version == 1 and calls == [1]
    assert MapGrid.load("19_monastery", hm).battles.tolist() == [1, 0]
    assert up.check() == []  # ten sam plik drugi raz się nie liczy

    # kolejna bitwa nadpisuje replay_last_battle
    r = read_header(replay_file)
    write_replay(last, dict(r.header, dateTime="23.12.2026 21:00:00"), make_battle_packets())
    os.utime(last, (old + 1, old + 1))
    assert len(up.check()) == 1
    assert MapGrid.load("19_monastery", hm).battles.tolist() == [2, 0]
    assert len(list((cfg.data_dir / "replays_archive").glob("*.wotreplay"))) == 2


def test_battle_end_callback(tmp_path):
    log = tmp_path / "game.log"
    log.write_text(LOG_HANGAR + LOG_LOAD)
    ended = []
    w = LiveWatcher(tmp_path, CLASSES, on_battle_end=lambda: ended.append(1))
    w.poll_once()
    assert w.state["status"] == "battle" and ended == []
    with log.open("a") as f:
        f.write(LOG_BACK)
    w.poll_once()
    w.poll_once()
    assert ended == [1]


def battle_with_hits():
    pk = make_battle_packets()
    # wrogi TD (202) trafia MT (101) dwa razy, potem arta (102) niszczy wrogiego HT (201)
    pk += [damage_packet(100.3, 101, 202, 1200, 900), damage_packet(110.3, 101, 202, 900, 600),
           damage_packet(200.4, 201, 102, 500, -20),
           damage_packet(150.0, 201, 999, 1500, 500),        # nieznany atakujący – pomijamy
           damage_packet(151.0, 201, 102, 500, 700),          # leczenie/inna metoda – pomijamy
           damage_packet(152.0, 201, 102, 1500, 500, method=5)]
    return sorted(pk, key=lambda p: p[1])


def test_damage_and_deaths(tmp_path, cfg):
    path = write_replay(tmp_path / "h.wotreplay", HEADER, battle_with_hits())
    r = read_header(path)
    hits = read_battle(r).hits
    assert [(h.victim, h.attacker, h.damage) for h in hits] == [(101, 202, 300), (101, 202, 300), (201, 102, 500)]
    g = MapGrid("19_monastery", [-500, -500, 500, 500], 32)
    tracks, hits = collect(r, cfg)
    st = add_replay(g, r, tracks, CLASSES, cfg, hits)
    assert st["hits"] == 3 and st["kills"] == 1
    # obrażenia TD liczone w miejscu, gdzie TD stał (x=300, z=100 po ruszeniu)
    tr, tc = g.cell(300, 100)
    assert g.data[DMG, 1, TD, :, tr, tc].sum() == 600
    ar, ac = g.cell(-400, -400)
    assert g.data[DMG, 0, SPG, :, ar, ac].sum() == 500
    hr, hc = g.cell(200, 200)
    assert g.data[DEATH, 1, HT, :, hr, hc].sum() == 1 and g.data[DEATH].sum() == 1
    assert g.counts[0, MT] == 1 and g.counts[1].sum() == 2

    # zginął wg trafień (brak bloku wyników) → mała waga "good"
    assert g.data[2, 1, HT].sum() == pytest.approx(g.data[0, 1, HT].sum() * cfg.dead_weight)

    out = compose(g, SPG, 1, "all")
    pos = next(l for l in out["layers"] if l["id"] == "positions")
    assert pos["damage"] == 500 and pos["n"] == 1 and pos["low"]
    deaths = next(l for l in compose(g, HT, 2, "all")["layers"] if l["id"] == "deaths")
    assert deaths["unit"] == "count" and deaths["total"] == 1 and deaths["default"] is False


def test_grid_old_format_loads(tmp_path):
    g = MapGrid("m", [-1, -1, 1, 1], 4)
    p = tmp_path / "old.npz"
    np.savez_compressed(p, data=g.data[:3], bounds=np.array(g.bounds), battles=g.battles)
    old = MapGrid.load("m", p)
    assert old.data.shape == g.data.shape and old.counts.sum() == 0


def test_import(tmp_path, cfg):
    from wotmap.importer import import_replays
    import zipfile

    src = tmp_path / "pobrane"
    src.mkdir()
    big = dict(HEADER, vehicles={str(300 + i): {"name": f"p{i}", "team": 1 + i % 2,
                                                "vehicleType": "ussr:R04_T-34"} for i in range(14)})
    pk = [position_packet(t + 0.5, 300 + i, -300.0 + t + i, -300.0) for t in range(60) for i in range(14)]
    good = write_replay(src / "a.wotreplay", big, pk)
    with zipfile.ZipFile(src / "paczka.zip", "w") as z:
        z.write(good, "inna_nazwa.wotreplay")                  # ten sam replay w zipie = duplikat
    write_replay(src / "maly.wotreplay", HEADER, make_battle_packets())    # 4 pojazdy = odrzucony
    (src / "zepsuty.wotreplay").write_bytes(b"xx")

    msgs = []
    res = import_replays([src], cfg, log=msgs.append)
    assert (res["new"], res["duplicates"], res["rejected"]) == (1, 1, 2)
    assert len(list(cfg.import_dir.glob("*.wotreplay"))) == 1
    assert format_ok(cfg)   # pierwsza budowa = pełna, z aktualnym formatem
    assert MapGrid.load("19_monastery", cfg.heatmaps_dir / "19_monastery.npz").counts[:, MT].sum() == 14
    assert json.loads(cfg.build_stamp.read_text())["source"] == "import"

    res = import_replays([src / "a.wotreplay"], cfg, log=msgs.append)  # drugi raz: nic nowego
    assert res["new"] == 0 and res["duplicates"] == 1


def test_server_reloads_after_external_build(tmp_path, replay_file, cfg):
    from wotmap.autoupdate import AutoUpdater
    calls = []
    up = AutoUpdater(cfg, on_update=lambda: calls.append(1), log=lambda m: None)
    assert not up.poll_stamp()
    build([replay_file], cfg, source="import")   # np. ./wot.sh import w drugim terminalu
    assert up.poll_stamp() and calls == [1] and up.last["source"] == "import"
    assert not up.poll_stamp()


def test_vehicle_spec_top_config():
    from wotmap.gamefiles import _Names, _vehicle_spec, shell_range

    def gun(name, value="shared", **kids):
        return Node(name, value, [Node(k, v) if isinstance(v, str) else v for k, v in kids.items()])

    def shots(speed, gravity, dist):
        return Node("shots", children=[Node("_HE", children=[
            Node("speed", speed), Node("gravity", gravity), Node("maxDistance", dist)])])

    # arta: dwie wieże, ostatnia = top; w niej dwa działa, wybieramy wyższy poziom
    veh = Node("root", children=[Node("turrets0", children=[
        Node("Turret_1", children=[Node("circularVisionRadius", "250"), Node("guns", children=[gun("_stock")])]),
        Node("Turret_2", children=[Node("circularVisionRadius", "275"), Node("guns", children=[
            gun("_top", pitchLimits=Node("pitchLimits", children=[Node("minPitch", "0 -45 1 -45")])),
            gun("_stock"),
        ])]),
    ])])
    shared = Node("shared", children=[
        gun("_stock", "", level="6", shots=shots("400", "150", "10000"), userString="#x:_stock"),
        gun("_top", "", level="7", shots=shots("440", "149", "10000"),
            pitchLimits=Node("pitchLimits", children=[Node("minPitch", "-30")])),
    ])
    names = _Names.__new__(_Names)
    names.get = lambda ref, fallback: fallback
    spec = _vehicle_spec(veh, shared, names)
    # pitchLimits z pliku pojazdu (45°) nadpisują wspólne (30°)
    assert spec["view"] == 275 and spec["elevation"] == 45 and spec["shell_speed"] == 440
    assert spec["range"] == round(440 ** 2 / 149)

    # czołg: balistyka daleko poza maxDistance → zasięg = maxDistance
    assert shell_range(1000, 9.81, 720, 20) == 720
    # mniejsze podniesienie lufy skraca zasięg arty
    assert shell_range(440, 149, 10000, 30) == pytest.approx(440 ** 2 / 149 * math.sin(math.radians(60)))
