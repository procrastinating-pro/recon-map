import json
import math
import struct
import time

import numpy as np
import pytest

from tests.fakes import damage_packet, pack_xml, position_packet, write_replay
from wotmap import packed_xml
from wotmap.classes import HT, LT, MT, SPG, TD, class_from_tags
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
    with log.open("a", encoding="utf-8") as f:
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

    with log.open("a", encoding="utf-8") as f:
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
    with log.open("a", encoding="utf-8") as f:
        f.write(LOG_TIPS + LOG_LOAD)  # w prawdziwym logu podpowiedź bywa przed ładowaniem mapy
    w.poll_once()
    s = w.state
    assert s["map"] == "19_monastery" and s["vehicle"] == "germany:G49_G_Panther" and s["vehicle_class"] == SPG
    assert s["team"] is None
    with log.open("a", encoding="utf-8") as f:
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
    with log.open("a", encoding="utf-8") as f:
        f.write(LOG_LOAD + "[2026-12-23 08:00:31.025] [INFO] [Main] [SCRIPT] [Avatar] [INIT_STEPS] "
                           "Avatar.set_playerVehicleID 777\n")
    w.poll_once()
    assert w.state["team"] is None  # mój pojazd jeszcze w (0,0,0)

    with temp.open("ab") as f:
        f.write(_raw_stream([position_packet(1.0, 777, 20, 380)]))
    w.poll_once()
    assert w.state["team"] == 2 and w.state["source"] == "log+spawn"


def test_live_tail_ignores_finished_replay(replay_file):
    from wotmap.replay import LiveTail
    t = LiveTail(replay_file)
    assert t.poll(101) is False and t.start is None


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
    with log.open("a", encoding="utf-8") as f:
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


def test_arrival_times(tmp_path, cfg):
    from wotmap.compose import arrival_seconds, tactical
    path = write_replay(tmp_path / "h.wotreplay", HEADER, battle_with_hits())
    r = read_header(path)
    g = MapGrid("19_monastery", [-500, -500, 500, 500], 32)
    tracks, hits = collect(r, cfg)
    for _ in range(2):   # pojedyncza próbka w komórce to za mało (ARRIVE_MIN_N)
        add_replay(g, r, tracks, CLASSES, cfg, hits)
    # nagrywał gracz z drużyny 1: czasy dotarcia tylko dla jego drużyny
    assert g.arrive_n[0].sum() == 4 and g.arrive_n[1].sum() == 0
    # MT rusza w t=30 (start bitwy) z 2 m/s: do x=+100 (400 m) dojeżdża po ~200 s
    t = arrival_seconds(g, 0, [MT])
    r0, c0 = g.cell(-300, -300)
    r1, c1 = g.cell(100, -300)
    assert t[r0, c0] < 10 and 185 <= t[r1, c1] <= 205
    assert np.isnan(t[g.cell(400, 400)])
    tac = tactical(g, MT, 2, "all")   # z perspektywy drużyny 2 wróg = drużyna 1
    assert "enemy" in tac["arrival"] and str(MT) in tac["arrival"]["enemy_by_class"]
    assert any(s["side"] == "hostile" for s in tac["symbols"])
    assert g.hit_dist[1, TD].sum() == 4 and g.hit_dist[0, SPG].sum() == 2


def _flat_terrain(h=0.0, size=400.0, step=2.0):
    from wotmap.terrain import Terrain
    n = int(size * 2 / step) + 1
    return Terrain(np.full((n, n), h, np.float32), -size, -size, step)


def test_terrain_los_and_arty_cover():
    from wotmap.terrain import arty_cover, viewshed
    t = _flat_terrain()
    bounds = [-300, -300, 300, 300]
    assert viewshed(t, bounds, 0, 0, 250, n=32)[16, 16]
    # ściana 20 m na x = 50..60: zasłania widok na wschód
    c0, c1 = int((50 + 400) / 2), int((60 + 400) / 2)
    t.h[:, c0:c1] = 20
    vis = viewshed(t, bounds, 0, 0, 280, n=60)
    row = 30  # z ≈ 0
    col_e, col_w = int((150 + 300) / 10), int((-150 + 300) / 10)
    assert not vis[row, col_e] and vis[row, col_w]
    # arta z zachodu (x=-250): tuż za ścianą (x=70) osłona, przed ścianą (x=-100) brak
    cover = arty_cover(t, bounds, [(-250.0, 0.0, 1.0)], 300.0, 150.0, n=60)
    assert cover[row, int((70 + 300) / 10)] == 1.0
    assert cover[row, int((-100 + 300) / 10)] == 0.0


def test_hull_down_ridge():
    from wotmap.terrain import hull_down
    t = _flat_terrain()
    bounds = [-100, -100, 100, 100]
    n = 20
    dirs = np.zeros((n, n, 2)); dirs[..., 0] = 1.0     # wróg na wschodzie
    xs = t.x0 + np.arange(t.h.shape[1]) * t.step
    t.h[:, (xs >= 8) & (xs <= 12)] = 1.5             # niski grzbiet 1,5 m na x ≈ 10
    hd = hull_down(t, bounds, dirs)
    row = n // 2
    col_hd = int((0 + 100) / 10)    # komórka x ∈ [0, 10): grzbiet 4–16 m przed nami
    col_far = int((-60 + 100) / 10)
    assert hd[row, col_hd] > 0.5 and hd[row, col_far] == 0


def test_vehicle_armor_and_shells():
    from wotmap.gamefiles import _Names, _vehicle_spec, shell_index
    armor = lambda *v: [Node("armor", children=[Node(f"armor_{i}", str(x)) for i, x in enumerate(v, 1)]),
                        Node("primaryArmor", "armor_1 armor_2 armor_3")]
    veh = Node("root", children=[
        Node("hull", children=[*armor(100, 80, 60), Node("maxHealth", "1200")]),
        Node("turrets0", children=[Node("T", children=[
            *armor(150, 90, 0), Node("maxHealth", "300"), Node("circularVisionRadius", "380"),
            Node("guns", children=[Node("_g", "shared")])])]),
        Node("invisibility", children=[Node("still", "0.12"), Node("moving", "0.06")]),
    ])
    shared = Node("shared", children=[Node("_g", children=[Node("level", "8"), Node("reloadTime", "7.5"),
        Node("shots", children=[Node("_ap", children=[Node("speed", "1000"), Node("gravity", "9.81"),
                                                      Node("maxDistance", "720"), Node("piercingPower", "212 195")])])])])
    shells = shell_index(Node("root", children=[Node("_ap", children=[
        Node("kind", "ARMOR_PIERCING"), Node("caliber", "88"), Node("damage", children=[Node("armor", "240")])])]))
    names = _Names.__new__(_Names)
    names.get = lambda ref, fallback: fallback
    spec = _vehicle_spec(veh, shared, names, shells)
    assert spec["hp"] == 1500 and spec["armor"] == {"hull": [100, 80, 60], "turret": [150, 90, 0]}
    assert spec["camo"] == [0.12, 0.06] and spec["reload"] == 7.5
    assert spec["shells"][0] == {"kind": "AP", "pen": [212, 195], "damage": 240, "caliber": 88.0, "speed": 1000.0}


def test_arty_reach_behind_wall():
    from wotmap.terrain import arty_reach
    t = _flat_terrain()
    bounds = [-300, -300, 300, 300]
    xs = t.x0 + np.arange(t.h.shape[1]) * t.step
    t.h[:, (xs >= 100) & (xs <= 110)] = 40       # wysoka ściana na wschód od arty
    g = arty_reach(t, bounds, -250, 0, speed=300.0, gravity=150.0, elevation=45, n=60)
    row = 30
    col = lambda x: int((x + 300) / 10)
    assert g[row, col(0)] == 1        # otwarty teren przed ścianą: doleci
    assert g[row, col(120)] == 2      # tuż za ścianą: tor zasłonięty
    # zasięg 300²/150 = 600 m od x=-250: poza nim (x > 350) już poza mapą; sprawdź blisko granicy
    g2 = arty_reach(t, bounds, -250, 0, speed=200.0, gravity=150.0, elevation=45, n=60)
    assert g2[row, col(200)] == 0     # 450 m > 200²/150 ≈ 267 m: poza zasięgiem
    # mniejsze podniesienie lufy (10°) skraca zasięg
    g3 = arty_reach(t, bounds, -250, 0, speed=300.0, gravity=150.0, elevation=10, n=60)
    assert g3[row, col(50)] == 0 and g[row, col(50)] == 1


# ---------- budynki, skład bitwy, pozycja na żywo, plan ----------

def _arena_entry(name: str, nation: int, veh: int, team: int) -> bytes:
    """Wpis listy areny jak w kliencie 2.4: … u8+descriptor, u8+nick, u8+nick widoczny, u8 drużyna …"""
    if veh > 255:
        cd = bytes([(nation << 4) | 3]) + struct.pack("<H", veh)
    else:
        cd = bytes([(nation << 4) | 1, veh])
    cd += bytes(range(12)) + b"\x00"   # 6 modułów po u16 + flagi
    nm = name.encode()
    return (b"\x40\xb3\xc4\x00\x00\x01\x04\x04\x10\xda\x0a" + bytes([len(cd)]) + cd + bytes([len(nm)]) + nm
            + bytes([len(nm)]) + nm + bytes([team]) + b"\x00\x00\x3c\xc1\xdc\x1d\x00\x00\x00\x00")


def _arena_packet(clock=0.0):
    from wotmap.replay import ARENA_PACKET
    body = b"\x2b\x15\x00\x00\x0c\x8d\x00\x01\x01\xfa\xbe\x8e" + b"".join([
        _arena_entry("Ally_1", 1, 35, 1),       # germany:G49_G_Panther (id 35)
        _arena_entry("Foe_2", 2, 277, 2),       # usa, 2-bajtowe id 277
        _arena_entry("Foe_3", 0, 1, 2),
    ]) + b"\x00" * 200
    return ARENA_PACKET, clock, body


def test_arena_roster_parse():
    from wotmap.replay import parse_arena_roster
    _, _, body = _arena_packet()
    known = {(35 << 8) | 0x11, (277 << 8) | 0x21, (1 << 8) | 0x01}
    got = {e.name: e for e in parse_arena_roster(body, known)}
    assert set(got) == {"Ally_1", "Foe_2", "Foe_3"}
    assert got["Ally_1"].vehicle_type == 8977 and got["Ally_1"].team == 1
    assert got["Foe_2"].vehicle_type == (277 << 8) | 0x21 and got["Foe_2"].team == 2


def test_live_tail_roster_and_position(tmp_path):
    from wotmap.replay import LiveTail
    path = tmp_path / "temp.wotreplay"
    path.write_bytes(_raw_stream([_arena_packet(), position_packet(1.0, 777, 20, 380), position_packet(1.0, 555, 0, 0)]))
    t = LiveTail(path)
    assert t.poll(777, track=False)
    assert len(t.roster) == 3 and t.start == (20.0, 380.0) and t.pos is None
    with path.open("ab") as f:  # dopisane w trakcie bitwy: czytamy tylko nowe bajty
        f.write(_raw_stream([position_packet(5.0, 777, 60, 300), position_packet(5.0, 555, 1, 1)]))
    assert t.poll(777, track=True)
    assert t.start == (20.0, 380.0) and t.pos == (60.0, 300.0, 5.0)


def test_live_state_has_roster(tmp_path):
    (tmp_path / "replays").mkdir()
    mdir = tmp_path / "maps" / "19_monastery"
    mdir.mkdir(parents=True)
    (mdir / "meta.json").write_text(json.dumps({"bases": {"1": [[0, -400]], "2": [[0, 400]]}}))
    log = tmp_path / "game.log"
    log.write_text(LOG_HANGAR)
    ids = {8977: "germany:G49_G_Panther", (277 << 8) | 0x21: "usa:A197_Jezevec", 257: "ussr:R04_T-34"}
    classes = {"germany:G49_G_Panther": MT, "usa:A197_Jezevec": LT, "ussr:R04_T-34": MT}
    w = LiveWatcher(tmp_path, classes, vehicle_ids=ids, maps_dir=tmp_path / "maps")
    w.poll_once()
    (tmp_path / "replays" / "temp.wotreplay").write_bytes(
        _raw_stream([_arena_packet(), position_packet(1.0, 777, 0, -380)]))
    with log.open("a", encoding="utf-8") as f:
        f.write(LOG_LOAD + "[2026-12-23 08:00:31.025] [INFO] [Main] [SCRIPT] [Avatar] [INIT_STEPS] "
                           "Avatar.set_playerVehicleID 777\n")
    w.poll_once()
    s = w.state
    assert s["team"] == 1 and s["spawn"] == [0.0, -380.0] and "position" not in s
    assert [r["name"] for r in s["roster"]["allies"]] == ["Ally_1"]
    assert {r["vehicle"] for r in s["roster"]["enemies"]} == {"usa:A197_Jezevec", "ussr:R04_T-34"}
    w.track_until = time.time() + 10   # opcja "moja pozycja na żywo"
    w.poll_once()
    assert w.state["position"] == [0.0, -380.0]


def test_obstacles_block_los_and_arty():
    from wotmap.terrain import Terrain, arty_reach, viewshed
    t = _flat_terrain()
    obs = np.full_like(t.h, np.nan)
    xs = t.x0 + np.arange(t.h.shape[1]) * t.step
    obs[:, (xs >= 100) & (xs <= 110)] = 40.0   # budynek 40 m (wierzch n.p.m.), grunt płaski
    tb = Terrain(t.h, t.x0, t.z0, t.step, obs)
    bounds = [-300, -300, 300, 300]
    col = lambda x: int((x + 300) / 10)
    assert arty_reach(t, bounds, -250, 0, 300.0, 150.0, 45, n=60)[30, col(120)] == 1   # bez budynku
    assert arty_reach(tb, bounds, -250, 0, 300.0, 150.0, 45, n=60)[30, col(120)] == 2  # za budynkiem
    assert not viewshed(tb, bounds, 0, 0, 280, n=60)[30, col(150)]
    # strzelec stojący przy samym budynku nie jest przez niego "zablokowany" na starcie toru
    assert viewshed(tb, bounds, 98, 0, 280, n=60)[30, col(-100)]


def test_keep_model_filter():
    from wotmap.gamefiles import _keep_model
    assert _keep_model("content/Buildings/hd_bld_SU_209_VHouse/normal/lod0/x.primitives", (7, 6, 5)) == "b"
    assert _keep_model("content/GatesAndFences/hd_gaf_026_WoodFence/x.primitives", (5, 2.5, 0.3)) is None
    assert _keep_model("content/Environment/hd_env_EU_001_Cliff_rocks/x.primitives", (20, 15, 20)) is None
    assert _keep_model("content/Buildings/tiny/x.primitives", (1, 1, 1)) is None
    for hollow in ("hd_bld_UNI_008_WorkshopNew_Roof_01a", "hd_bld_EU_033_KitCrashHouses_Interior_01",
                   "hd_bld_EU_028_CoverRight_crash_01"):   # pod dachem i w ruinach da się jechać
        assert _keep_model(f"content/Buildings/x/normal/lod0/{hollow}.primitives", (30, 10, 20)) is None


def test_arty_plan_cover(tmp_path, cfg):
    from wotmap.compose import tactical
    g = MapGrid("19_monastery", [-300, -300, 300, 300], 60)
    positions = np.zeros((60, 60)); positions[30, 10] = 1.0
    targets = np.zeros((60, 60)); targets[30, 20] = 1.0; targets[30, 50] = 1.0
    t = _flat_terrain()
    xs = t.x0 + np.arange(t.h.shape[1]) * t.step
    t.h[:, (xs >= 150) & (xs <= 160)] = 40       # ściana przed drugim celem
    out = tactical(g, SPG, 1, "all", t, None, positions, targets, (300.0, 150.0, 45.0))
    p1 = next(s for s in out["symbols"] if s.get("label") == "P1")
    assert p1["cover"] == 50 and p1["blocked"] == 50
    assert out["auto_reach"]["label"] == "P1" and out["no_enemy_arty"] is True


def test_live_team_with_custom_position_format(tmp_path):
    """position_packet/position_offset z config.toml działają też w trwającej bitwie."""
    from wotmap.server import App
    game = tmp_path / "game"
    (game / "replays").mkdir(parents=True)
    c = Config(game_dir=game, data_dir=tmp_path / "data", position_packet=0x0B, position_offset=12)
    mdir = c.maps_dir / "19_monastery"
    mdir.mkdir(parents=True)
    (mdir / "meta.json").write_text(json.dumps({"bases": {"1": [[0, -400]], "2": [[0, 400]]}}))
    payload = struct.pack("<III3f", 777, 0, 0, 20, 50, 380) + bytes(25)
    (game / "replays" / "temp.wotreplay").write_bytes(_raw_stream([(0x0B, 1.0, payload)]))
    (game / "game.log").write_text(LOG_HANGAR + LOG_LOAD + "Avatar.set_playerVehicleID 777\n")
    w = App(c).watcher
    w.poll_once()
    assert w.state["team"] == 2 and w.state["spawn"] == [20.0, 380.0]


def test_server_reloads_after_extract(tmp_path, cfg):
    """Extract przy działającym serwerze: nowe pojazdy i teren bez restartu."""
    from wotmap.server import App
    cfg.game_dir = tmp_path
    app = App(cfg)
    assert app.terrain("19_monastery") is None and not app.updater.poll_stamp()

    cfg.classes_file.write_text(json.dumps({**CLASSES, "usa:New": LT}))
    cfg.vehicle_ids_file.write_text(json.dumps({"33": "usa:New"}))
    cfg.specs_file.write_text(json.dumps({"usa:New": {"name": "New", "class": LT}}))
    np.savez_compressed(cfg.maps_dir / "19_monastery" / "terrain.npz",
                        h_dm=np.zeros((8, 8), np.int16), origin=np.array([-500.0, -500.0, 100.0]))
    cfg.extract_stamp.write_text("3")

    assert app.updater.poll_stamp() and app.updater.version == 1
    assert app.updater.last["source"] == "extract"
    assert "usa:New" in app.specs and app.watcher.classes["usa:New"] == LT
    assert app.watcher.vehicle_ids == {33: "usa:New"} and app.watcher._tail.known_types == {33}
    assert app.terrain("19_monastery") is not None
    assert not app.updater.poll_stamp()


def _fake_game(path):
    (path / "res" / "packages").mkdir(parents=True)
    (path / "replays").mkdir()
    (path / "version.xml").write_text("<version.xml><version> v.2.4.2.2 #1018 </version></version.xml>")
    return path


def test_launcher_creates_config(tmp_path):
    from wotmap import config
    from wotmap.launcher import StartError, ensure_config, game_version
    game = _fake_game(tmp_path / "Gry żółte" / "World_of_Tanks_EU")
    path = tmp_path / "user" / "config.toml"
    with pytest.raises(StartError):
        ensure_config(path, tmp_path)          # to nie katalog gry
    assert not path.exists()
    ensure_config(path, game)
    assert config.load(path).game_dir == game  # ścieżka przeżywa zapis i odczyt
    assert game_version(game) == "v.2.4.2.2 #1018"


def test_launcher_refresh(tmp_path, replay_file, monkeypatch):
    """Pierwszy start: extract + pełna przebudowa. Kolejny: tylko nowe bitwy."""
    import os
    import shutil
    from wotmap import gamefiles, launcher
    c = Config(game_dir=_fake_game(tmp_path / "game"), data_dir=tmp_path / "data", grid=32)
    calls = []

    def fake_extract(game_dir, data_dir, log=print):
        calls.append(1)
        data_dir.mkdir(exist_ok=True)
        c.classes_file.write_text(json.dumps(CLASSES))
        c.vehicle_ids_file.write_text("{}")
        c.specs_file.write_text("{}")
        c.extract_stamp.write_text(str(gamefiles.EXTRACT_VERSION))

    monkeypatch.setattr(gamefiles, "extract_all", fake_extract)
    old = time.time() - 60
    battle = c.live_replays_dir / "b1.wotreplay"
    shutil.copy(replay_file, battle)
    os.utime(battle, (old, old))
    launcher.refresh(c)
    launcher.refresh(c)
    heat = c.heatmaps_dir / "19_monastery.npz"
    assert calls == [1] and MapGrid.load("m", heat).battles.sum() == 1

    write_replay(battle, {**HEADER, "dateTime": "inna bitwa"}, make_battle_packets())
    os.utime(battle, (old, old))
    launcher.refresh(c)
    assert calls == [1] and MapGrid.load("m", heat).battles.sum() == 2

    (c.game_dir / "version.xml").write_text("<version>v.2.5</version>")  # patch gry
    launcher.refresh(c)
    assert calls == [1, 1] and MapGrid.load("m", heat).battles.sum() == 2


def test_open_shared_allows_delete(tmp_path):
    """Gra musi móc usunąć i podmienić temp.wotreplay, gdy go czytamy (Windows)."""
    from wotmap.oscompat import open_shared
    path = tmp_path / "temp.wotreplay"
    path.write_bytes(b"abc")
    with open_shared(path) as f:
        path.rename(tmp_path / "x.wotreplay")
        assert f.read() == b"abc"
    with pytest.raises(FileNotFoundError):
        open_shared(path)


def test_other_modes_skipped(tmp_path, cfg):
    from wotmap.importer import check_replay
    files = [write_replay(tmp_path / f"{m}.wotreplay", dict(HEADER, gameplayID=m), make_battle_packets())
             for m in ("ctf", "domination", "assault")]
    msgs = []
    build(files, cfg, log=msgs.append)
    assert MapGrid.load("m", cfg.heatmaps_dir / "19_monastery.npz").battles.sum() == 1
    assert any("bitwa spotkaniowa (1)" in m and "szturm (1)" in m for m in msgs)
    assert check_replay(files[2], cfg)[1] == "inny tryb bitwy (szturm)"


def test_battle_store_weights(tmp_path, replay_file, cfg):
    """Zapis per bitwa: suma bez wag jak dawniej, ważenie po poziomie zmienia tylko rozkład."""
    from wotmap.battles import BattleStore
    from wotmap.compose import arrival_seconds
    r = read_header(replay_file)
    direct = MapGrid("m", [-500, -500, 500, 500], 32)
    s = BattleStore("m", direct.bounds, 32)
    hits_file = write_replay(tmp_path / "h.wotreplay", HEADER, battle_with_hits())
    for path, tier in ((replay_file, 8), (hits_file, 5)):
        rep = read_header(path)
        tracks, hits = collect(rep, cfg)
        add_replay(direct, rep, tracks, CLASSES, cfg, hits)
        one = s.empty()
        add_replay(one, rep, tracks, CLASSES, cfg, hits)
        s.add(one, {"tier_min": tier - 1, "tier_max": tier})
    s.save(tmp_path / "m.npz")
    s = BattleStore.load("m", tmp_path / "m.npz")
    plain = s.total()
    for k in ("data", "arrive", "battles", "counts", "arrive_n", "hit_dist"):
        assert np.allclose(getattr(plain, k), getattr(direct, k), rtol=1e-5), k
    assert np.array_equal(plain.arrive_cells, direct.arrive.sum(axis=2))
    assert np.allclose(plain.raw_totals, direct.data.sum(axis=(-1, -2)), rtol=1e-4)

    a, b = (s.empty() for _ in range(2))
    for g, path in ((a, replay_file), (b, hits_file)):
        rep = read_header(path)
        tracks, hits = collect(rep, cfg)
        add_replay(g, rep, tracks, CLASSES, cfg, hits)
    t8 = s.for_tier(8)          # druga bitwa (IV–V) jest o 3 poziomy dalej: 10%
    assert np.allclose(t8.data, a.data + 0.1 * b.data, rtol=1e-4, atol=1e-4)
    assert t8.tier_info == {"tier": 8, "same": 1, "battles": 2}
    assert np.array_equal(t8.counts, direct.counts) and (t8.counts_eff <= t8.counts + 1e-9).all()
    # próg liczby pojazdów w komórce nie zależy od wag: dane nie znikają
    assert np.array_equal(np.isnan(arrival_seconds(t8, 0, [MT])), np.isnan(arrival_seconds(plain, 0, [MT])))
    far = s.for_tier(11)        # obie poza zakresem, ale bliższa waży więcej, a skala zostaje
    assert far.data.max() > 0 and far.tier_info["same"] == 0
    only = BattleStore("m", direct.bounds, 32)
    only.add(a, {"tier_min": 1, "tier_max": 2})
    assert np.allclose(only.for_tier(10).data, a.data)  # same dalekie bitwy = bez zmian


def test_vehicle_tier_weights(tmp_path, cfg):
    """Czołgi Twojej klasy ważą według własnego poziomu, reszta według poziomów bitwy."""
    from wotmap.battles import BattleStore
    s = BattleStore("m", [-500, -500, 500, 500], 32)
    rest, t6, t8 = s.empty(), s.empty(), s.empty()
    rest.battles[0] = 1
    for g, col in ((t6, 6), (t8, 8)):
        for team in (0, 1):
            for cls in (MT, HT):
                g.data[0, team, cls, 0, 5, col] = 10
                g.arrive[team, cls, 3, 5, col] = 1
                g.counts[team, cls] = g.arrive_n[team, cls] = 1
    s.add(rest, {"tier_min": 6, "tier_max": 8}, {6: t6, 8: t8})
    s.save(tmp_path / "m.npz")
    s = BattleStore.load("m", tmp_path / "m.npz")
    assert s.parts == [(0, 0), (0, 6), (0, 8)] and len(s) == 1
    g = s.for_tier(8, HT, 1)
    assert g.data[0, 0, HT, 0, 5, [6, 8]].tolist() == [2.5, 10]        # moja klasa i drużyna: VI = ćwierć
    assert g.arrive[0, HT, 3, 5, [6, 8]].tolist() == [0.25, 1]
    for team, cls in ((0, MT), (1, HT), (1, MT)):                       # reszta: cała bitwa w pełni
        assert g.data[0, team, cls, 0, 5, [6, 8]].tolist() == [10, 10]
        assert g.arrive[team, cls, 3, 5, [6, 8]].tolist() == [1, 1]
    assert g.counts[0, HT] == 2 and g.battles.tolist() == [1, 0]
    assert g.counts_eff[0, HT] == pytest.approx(1.25 ** 2 / (1 + 0.25 ** 2)) and g.counts_eff[1, HT] == 2
    assert g.tier_info == {"tier": 8, "same": 1, "battles": 1, "vehicles": 2, "vehicles_same": 1}
    # sama szóstka w danych: mapa nie słabnie, liczą się proporcje
    only = BattleStore("m", s.bounds, 32)
    only.add(rest, {"tier_min": 6, "tier_max": 6}, {6: t6})
    assert only.for_tier(8, HT, 1).data[0, 0, HT, 0, 5, 6] == 10


def test_battles_at_position():
    """Z ilu bitew wynika pozycja: postój albo trafienia, bez przejazdów, innych klas i innych faz."""
    from wotmap.battles import BattleStore
    s = BattleStore("m", [-500, -500, 500, 500], 32)
    #        rodzaj, drużyna, klasa, faza, wiersz, kolumna, wartość
    for cells in ([(0, 0, HT, 0, 5, 5, 60)], [(0, 0, HT, 0, 5, 6, 3), (0, 0, HT, 0, 4, 5, 3)],
                  [(3, 0, HT, 0, 6, 6, 300)], [(0, 0, HT, 0, 5, 5, 2)], [(0, 0, MT, 0, 5, 5, 60)],
                  [(0, 1, HT, 0, 5, 5, 60)], [(0, 0, HT, 2, 5, 5, 60)], [(0, 0, HT, 0, 5, 7, 60)]):
        g = s.empty()
        for *cell, v in cells:
            g.data[tuple(cell)] = v
        s.add(g, {"tier_min": 8, "tier_max": 8})
    assert s.battles_at(1, HT, [0], [(5, 5), (20, 20)]) == [3, 0]
    assert s.battles_at(1, HT, [0, 1, 2], [(5, 5)]) == [4]
    # pojazdy różnych poziomów z tej samej bitwy to nadal jedna bitwa
    a, b = s.empty(), s.empty()
    a.data[0, 0, HT, 0, 20, 20] = b.data[0, 0, HT, 0, 20, 20] = 30
    s.add(s.empty(), {"tier_min": 7, "tier_max": 8}, {7: a, 8: b})
    assert s.battles_at(1, HT, [0], [(20, 20)]) == [1]
    s.add(s.empty(), {})      # stary plik: jedna suma bez opisu bitew
    assert s.battles_at(1, HT, [0], [(5, 5)]) is None


def test_battles_format4_loads(tmp_path):
    """Plik sprzed podziału na poziomy: do przebudowy czołgi ważą jak ich bitwa."""
    from wotmap.battles import BattleStore
    s = BattleStore("m", [-500, -500, 500, 500], 32)
    for col, tier in ((6, 6), (8, 8)):
        g = s.empty()
        g.data[0, 0, HT, 0, 5, col], g.counts[0, HT] = 10, 1
        s.add(g, {"tier_min": tier, "tier_max": tier})
    s.save(tmp_path / "m.npz")
    with np.load(tmp_path / "m.npz") as f:
        np.savez_compressed(tmp_path / "old.npz", **{k: f[k] for k in f if k != "parts"})
    old = BattleStore.load("m", tmp_path / "old.npz")
    assert old.for_tier(8, HT, 1).data[0, 0, HT, 0, 5, [6, 8]].tolist() == [2.5, 10]


def test_battle_meta_and_view(tmp_path, cfg):
    from wotmap.battles import BattleStore
    from wotmap.server import App
    cfg.specs_file.write_text(json.dumps({"ussr:R04_T-34": {"level": 5}, "germany:G_Tiger": {"level": 7}}))
    results = [[{"common": {"winnerTeam": 1}}, {}, {}], {}]
    f = write_replay(tmp_path / "a.wotreplay", dict(HEADER, playerName="me", gameplayID="ctf"),
                     make_battle_packets(), results[0])
    build([f], cfg)
    m = BattleStore.load("m", cfg.heatmaps_dir / "19_monastery.npz").meta[0]
    assert (m["tier_min"], m["tier_max"], m["won"], m["source"], m["mode"]) == (5, 7, True, "own", "ctf")
    app = App(cfg)
    assert app.map_view("19_monastery", MT, 1, "all", 6)["tier_info"]["same"] == 1
    assert app.map_view("19_monastery", MT, 1, "all", 9)["tier_info"]["same"] == 0
    assert app.map_view("19_monastery", MT, 1, "all", 9, tier_weight=False)["tier_info"] is None
    view = app.map_view("19_monastery", MT, 1, "all", 9)
    json.dumps(view)
    picks = [s for s in view["tactical"]["symbols"] if str(s.get("label", "")).startswith("P")]
    assert picks and all(s["battles"] == 1 for s in picks)
    # build dzieli pojazdy na poziomy (T-34 = V); suma bez wag się nie zmienia
    info = app.map_view("19_monastery", MT, 1, "all", 5)["tier_info"]
    assert (info["vehicles"], info["vehicles_same"]) == (1, 1)
    assert app.map_view("19_monastery", MT, 1, "all", 6)["tier_info"]["vehicles_same"] == 0
    assert {t for _, t in app.store("19_monastery").parts} == {0, 5, 7}


# ---------- widok dowódcy (arta) ----------

def _command_grid():
    """Mapa 600×600 m, siatka 60: drużyna 1 jeździ po zachodniej stronie, wróg stoi na wschodzie."""
    g = MapGrid("19_monastery", [-300, -300, 300, 300], 60)
    g.data[0, 0, HT, 0, 10:50, 5:30] = 5
    targets = np.zeros((60, 60))
    targets[20, 50] = targets[40, 50] = 1.0
    return g, targets


def test_vehicle_role_from_tags():
    from wotmap.gamefiles import vehicle_role
    assert vehicle_role("AT-SPG role_ATSPG_sniper HD") == {"role": "sniper"}
    assert vehicle_role("lightTank role_LT_scout wheeledVehicle") == {"role": "scout", "wheeled": True}
    assert vehicle_role("SPG role_SPG") == {} and vehicle_role("lightTank") == {}


def test_command_groups():
    from wotmap.command import DEFAULT_GROUPS, allies_groups
    specs = {"a:td": {"class": TD, "role": "sniper"}, "a:td2": {"class": TD, "role": "assault"},
             "a:ebr": {"class": LT, "role": "scout", "wheeled": True}, "a:lt": {"class": LT, "role": "scout"},
             "a:spg": {"class": SPG}}
    groups = allies_groups(["a:td", "a:td", "a:td2", "a:ebr", "a:lt", "a:spg", "a:nieznany"], specs)
    assert {(g["cls"], g["role"]): len(g["vehicles"]) for g in groups} == {
        (LT, ""): 1, (LT, "wheeled"): 1, (TD, "sniper"): 2, (TD, "assault"): 1}
    assert len(allies_groups([], specs)) == len(DEFAULT_GROUPS)


def test_command_role_picks_site():
    """Dwa równie dobre miejsca TD: snajper dostaje otwarte, szturmowy to z murami po bokach."""
    from wotmap.command import command_plan
    g, targets = _command_grid()
    g.data[2, 0, TD, 0, 20, 15] = g.data[2, 0, TD, 0, 40, 15] = 100
    g.counts[0, TD] = 20
    t = _flat_terrain(size=700.0)
    xs, zs = (t.x0 + np.arange(t.h.shape[1]) * t.step, t.z0 + np.arange(t.h.shape[0]) * t.step)
    # mury 14–24 m na północ i południe od miejsca w wierszu 40 (z = -105)
    side = (np.abs(zs + 105) >= 14) & (np.abs(zs + 105) <= 24)
    t.obs = np.full_like(t.h, -np.inf); t.has_obstacles = True
    t.obs[np.ix_(side, (xs > -200) & (xs < -90))] = 10
    groups = [{"cls": TD, "role": r, "vehicles": []} for r in ("sniper", "assault")]
    rows = {r["role"]: r for r in command_plan(g, 1, t, targets, groups, {})}
    assert rows["sniper"]["cell"][0] < 30 and rows["sniper"]["site"] == "open"
    assert rows["assault"]["cell"][0] > 30 and rows["assault"]["site"] == "closed"


def test_command_support_and_spawn():
    from wotmap.command import command_plan
    g, targets = _command_grid()
    g.data[2, 0, HT, 0, 20, 15] = 100
    g.data[2, 0, HT, 0, 40, 25] = 50
    g.counts[0, HT] = 20
    g.arrive[0, HT, 0, 20, 15] = 3          # pierwsze 10 s bitwy: to spawn, a nie pozycja
    reach = np.zeros((60, 60)); reach[40, 50] = 1
    groups = [{"cls": HT, "role": "", "vehicles": []}]
    row, = command_plan(g, 1, None, targets, groups, {}, reach=reach)
    assert row["cell"] == (40, 25) and row["label"] == "D1" and row["site"] is None
    assert row["support"] == 50             # oba cele w 50–400 m, pocisk dolatuje do jednego
    row, = command_plan(g, 1, None, targets, groups, {})
    assert row["support"] is None           # miejsce arty nieznane


def test_command_scouting():
    """LT: stanowisko z widokiem na cele, które arta trafi; kołowy dostaje trasę po przejezdnych polach."""
    from wotmap.command import DANGER_M, command_plan, front, scouting
    g, targets = _command_grid()
    t = _flat_terrain(size=700.0)
    xs = t.x0 + np.arange(t.h.shape[1]) * t.step
    zs = t.z0 + np.arange(t.h.shape[0]) * t.step
    t.h[np.ix_(zs > 20, (xs >= 60) & (xs <= 80))] = 40      # grzbiet zasłania północny cel (wiersz 20)
    groups = [{"cls": LT, "role": r, "vehicles": []} for r in ("", "wheeled")]
    bases = {"1": [[-240, 0]], "2": [[240, 0]]}
    line = front(g, 1, bases)
    sc = scouting(g, 1, t, targets, line.half)
    spot, route = command_plan(g, 1, t, targets, groups, {}, sc, line=line, bases=bases)
    assert spot["kind"] == "spot" and spot["see"] >= 50 and spot["joint"] == spot["see"]
    assert math.dist(spot["xy"], (205, -105)) >= DANGER_M - 10
    assert route["kind"] == "route" and route["length"] > 0 and route["cell"] != spot["cell"]
    rows, cols = zip(*(g.cell(*p) for p in route["path"]))
    assert min(rows) >= 9 and max(rows) <= 50 and max(cols) <= 30
    # arta nie dosięga niczego: nie ma czego wskazywać
    assert command_plan(g, 1, t, targets, groups, {}, sc, line=line, reach=np.zeros((60, 60)), bases=bases) == []


def test_command_endpoint(tmp_path, replay_file, cfg):
    import threading
    import urllib.error
    import urllib.request
    from http.server import ThreadingHTTPServer
    from wotmap.server import App, make_handler
    build([replay_file], cfg, log=lambda *_: None)
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(App(cfg)))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{httpd.server_port}/api/command?"
    try:
        with urllib.request.urlopen(base + "name=19_monastery&team=1&x=0&z=0&allies=ussr:R04_T-34,%3Cb%3E") as r:
            got = json.load(r)
        assert {"rows", "missing"} == set(got)
        for bad in ("name=../x", "name=19_monastery&team=3", "name=19_monastery&x=nan&z=0"):
            with pytest.raises(urllib.error.HTTPError) as err:
                urllib.request.urlopen(base + bad)
            assert err.value.code == 400
    finally:
        httpd.shutdown(); httpd.server_close()


def test_command_spawn_in_two_places():
    """Drużyna startuje w dwóch grupach: trasa rusza z większej, a nie ze środka między nimi."""
    from wotmap.command import _spawn_cell
    g, _ = _command_grid()
    assert _spawn_cell(g, 1, [-295, 295]) == (0, 0)      # bez czasów dotarcia: baza
    g.arrive[0, HT, 0, 10, 10] = 8
    g.arrive[0, HT, 0, 50, 50] = 5
    assert _spawn_cell(g, 1, None) == (10, 10)


def test_command_own_half_only():
    """Lepsze miejsce na połowie wroga odpada, zostaje słabsze na własnej; późna faza się nie liczy."""
    from wotmap.command import command_plan, front
    g, targets = _command_grid()
    g.data[0, :, HT, 0, 28:32, :] = 5                 # przejazd przez całą mapę
    g.data[2, 0, HT, 0, 30, 45] = 100                 # u wroga
    g.data[2, 0, HT, 0, 30, 20] = 20                  # u siebie
    g.data[2, 0, HT, 2, 15, 10] = 500                 # u siebie, ale w końcówce
    g.counts[0, HT] = 20
    bases = {"1": [[-240, 0]], "2": [[240, 0]]}
    line = front(g, 1, bases)
    assert line.half[30, 20] and not line.half[30, 45]
    assert not front(g, 2, bases).half[30, 20]
    row, = command_plan(g, 1, None, targets, [{"cls": HT, "role": "", "vehicles": []}], {}, line=line)
    assert row["cell"] == (30, 20)
    assert front(g, 1, {}) is None
    g.data[0, :, HT, 0, 28:32, 48:52] = 0             # przerwa w przejazdach pod bazą wroga
    line = front(g, 1, bases)
    assert line.half[30, 20] and not line.half[30, 45]


def test_view_from_inside_building_uses_nearest_free_spot():
    """Środek komórki wypada w bryle budynku: liczymy z wolnego miejsca obok, a nie „na ślepo”."""
    from wotmap.terrain import BLOCKED_H, Terrain, arty_reach, viewshed
    n, step = 201, 3.0
    h = np.zeros((n, n), np.float32)
    obs = np.full((n, n), np.nan, np.float32)
    obs[92:109, 95:106] = 15.0               # budynek 48 × 30 m wokół (0, 0)
    t = Terrain(h, -300, -300, step, obs)
    bounds = [-300, -300, 300, 300]
    x, z = t.free_spot(0.0, 0.0)
    assert float(t.surface(x, z) - t.height(x, z)) <= BLOCKED_H and np.hypot(x, z) <= 30
    assert t.free_spot(100.0, 50.0) == (100.0, 50.0)
    vis = viewshed(t, bounds, 0, 0, 280, n=60)
    assert 0.3 < vis.mean() < 0.65           # widać teren przed ścianą, budynek nadal zasłania drugą stronę
    assert (arty_reach(t, bounds, 0, 0, 200, 20, n=60) == 1).any()
    obs[:] = 15.0                            # nie ma gdzie stanąć: punkt bez zmian
    assert Terrain(h, -300, -300, step, obs).free_spot(0.0, 0.0) == (0.0, 0.0)


def test_obstacles_on_denser_grid_do_not_grow():
    """Ściana na siatce 1 m kończy się tam, gdzie w danych, choć teren ma oczko 4 m."""
    from wotmap.terrain import Terrain
    obs = np.full((201, 201), np.nan, np.float32)
    obs[90:111, 100:111] = 12.0              # x od 0 do 10 m
    t = Terrain(np.zeros((51, 51), np.float32), -100, -100, 4.0, obs)
    assert t.obs_step == 1.0
    assert t.surface(np.array([-1.0, 0.0, 10.0, 11.0]), np.zeros(4)).tolist() == [0.0, 12.0, 12.0, 0.0]
