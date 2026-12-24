# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

World of Tanks position heatmaps per vehicle class, built from replays and shown in a browser next to the game, with live battle detection. Python ≥3.11 backend (stdlib HTTP server, numpy), vanilla JS frontend with no build step. `README.md` (Polish) documents every feature and its known limitations.

Code comments, docstrings, CLI/log output, UI text, README and commit messages are in Polish; keep it that way.

## Commands

```bash
python3 -m venv --system-site-packages .venv && .venv/bin/pip install -e '.[dev]'

.venv/bin/python -m pytest -q                                   # all tests (<1 s, no game needed)
.venv/bin/python -m pytest -q tests/test_all.py::test_header    # single test

.venv/bin/python -m wotmap serve                    # server in foreground, http://127.0.0.1:8765
.venv/bin/python -m wotmap inspect X.wotreplay      # packet types and position count in a replay
.venv/bin/python -m wotmap {locate,extract,build,import}
./wot.sh [start|stop|restart|status|logs|update [--force]]      # end-user launcher: refreshes data, runs server in background
```

No linter is configured. `./wot.sh update` also runs `git pull` when there are no local changes to tracked files.

**`scripts/make_demo.py` overwrites real data**: it writes to the configured `data_dir`, replaces `vehicle_classes.json` and does a full `build`, which deletes the heatmaps of all other maps. Don't run it on a checkout with real data in `data/`; `./wot.sh update --force` regenerates everything.

## Hard constraint: game rules

The README's "Zgodność z zasadami gry" section limits what the program may do. It only reads files the game writes itself: no process memory, no client modification, no in-game overlay. From a battle in progress (`temp.wotreplay`) it may use only the map, own team and vehicle, both teams' rosters, and the **player's own** position. `LiveTail` in `replay.py` deliberately discards other vehicles' positions; never add live tracking of others.

Files extracted from the game (`data/`) belong to Wargaming and must not enter the repo.

## Architecture

Two inputs feed `data/`, and the server reads from there:

1. **Game files → `extract`** (`gamefiles.py`, using `packed_xml.py` for BigWorld binary XML): `vehicle_{classes,ids,specs}.json` and `maps/<map>/{meta.json,minimap.png,terrain.npz}`. Heights and building tops are stored as int16 decimetres.
2. **Replays → `build`** (`replay.py` parses, `heatmap.py` aggregates): `heatmaps/<map>.npz`, one `MapGrid` per map. The axes of its arrays are documented in the `heatmap.py` module docstring. Files are read in parallel once there are 12 or more.

For a request, `App.map_view` in `server.py` combines `compose.compose` (class-dependent layers defined in `layer_specs`) with `compose.tactical` (symbols, phase lines, start plan), which uses `terrain.py` for line of sight, artillery trajectories and hull-down spots. `/api/los` and `/api/reach` run terrain analysis from an arbitrary point.

The server runs two daemon threads:
- `LiveWatcher` (`live.py`) polls `game.log` and `replays/temp.wotreplay` every second. During a battle the temp file is a raw packet stream with no JSON header or encryption, so `LiveTail` reads it incrementally. Team comes from the spawn position compared with the bases in `meta.json`.
- `AutoUpdater` (`autoupdate.py`) is woken at battle end, archives the new replay and appends it to the heatmaps.

**Reload signalling:** every build writes `data/.last_build`. `AutoUpdater` watches it, clears the `grid`/`map_view` caches and bumps `data_version`, and the page then reloads its view. This is how a terminal `import` reaches a running server without a restart. Classes, ids, specs and terrain are *not* refreshed this way, so after `extract` the server must be restarted.

**Frontend** (`wotmap/web/`): plain scripts sharing globals, loaded in the order `tactical.js`, `matrix.js`, `app.js`. `app.js` holds the `st` state, API calls and drawing. The server only serves top-level asset names matching `[a-z]+\.(js|css)`.

## Invariants

- **Bump versions when stored data changes**: `heatmap.FORMAT` for the heatmap layout (triggers a full rebuild), `gamefiles.EXTRACT_VERSION` for extracted data (triggers a new extract). `wot.sh` checks both.
- The order of `classes.CLASSES` is the index into heatmap arrays; changing it requires a rebuild. The frontend and parts of `server.py` hardcode SPG as `4`.
- `build(append=True)` does not deduplicate. Uniqueness comes from naming replay copies `<md5[:16]>.wotreplay`, implemented separately in `wot.sh`, `autoupdate.py` and `importer.py`; keep them consistent.
- `data/.build.lock` (flock, inside `build`) serializes builds across processes, and heatmap files are replaced atomically because the server may be reading them.
- Teams are 1/2 in replays, the API and `meta.json`, but 0/1 as array indices. Row 0 is north. Coordinates are `(x, z)` in metres, with `y` as height.
- Enemies appear in replays only when spotted. Arrival times therefore count only the recorder's own team, and enemy arrival times come from replays recorded from the opposite spawn.
- Every key in `config.toml` must be a field of `Config`; unknown keys raise an error.

## Replay format

The JSON header is stable, but packet types and offsets change with game patches (currently verified on client 2.4.2.2). If a build finds no positions, run `inspect` and adjust `position_packet` / `position_offset` (and `damage_method` for hits) in `config.toml`. Note that `LiveTail` uses the constants in `replay.py`, not the config.

Tests use synthetic replays and packed XML from `tests/fakes.py`. They check the parser against the format as described here, not against the real client; a format change has to be verified with `inspect` on a real replay.
