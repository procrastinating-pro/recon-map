# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

World of Tanks position heatmaps per vehicle class, built from replays and shown in a browser next to the game, with live battle detection. Python ≥3.11 backend (stdlib HTTP server, numpy), vanilla JS frontend with no build step. `README.md` (Polish) documents every feature and its known limitations. The Python package is `wotmap`; the released product is called `recon-map`.

Code comments, docstrings, CLI/log output, UI text, README and commit messages are in Polish; keep it that way.

## Current state (2026-12-26)

Update this section when something here changes; check `git log` and the releases page if it looks old.

- **Where we stopped (2026-12-26):** everything is pushed to `main` (last code change: the per-shell matchup tables) and nothing is half-done. Next steps, none approved yet:
  1. Release 0.4.1 (one-screen layout, obstacle fix, matrix changes). Asked, the owner has not said yes: bump `pyproject.toml`, write `dist/opis-0.4.1/nowosci-0.4.1.md`, push, wait for green CI, then push tag `v0.4.1`.
  2. Clear obstacles along driven paths (see the obstacle fix below). Offered as separate work.
  3. Installer copies without the version in the file name, so README links can download directly. Offered.
  4. The new building data is already extracted locally (`data/.extract_version` is 5). The owner still has to check in a real battle: the commander view, the one-screen layout and the field of view in cities.
- **Released:** 0.4.0 (`.deb` and Windows installer), which adds the commander view below. 0.3.2 added the number of battles behind each of P1–P3 (`BattleStore.battles_at`, a true count without weights). 0.3.1 brought a clearer artillery "shell does not reach" overlay (grey, striped, outlined; enemy-artillery cover drawn as an outline only). 0.3.0 brought the command-post look, weighting of the player's class by each vehicle's own tier (`FORMAT` 5), vehicle name and tier in the battle banner.
- **Commander view (0.4.0)** for artillery (`command.py`, `web/command.js`, `/api/command`): spots D1, D2… for allies grouped by class and role, for the first clash only (phase `early`, own half of the map; the owner asked for this explicitly). Built at the owner's request as an exception to the decision below. Checked in headless Firefox with simulated battles; the owner has not confirmed it in a real one.
- **Unreleased (after 0.4.0):** one-screen layout (`web/layout.js`). Fits 1920×1080 and 2560×1440 at 100% scaling; smaller windows shrink the side panels, below about 1250 px the page scrolls.
- **Unreleased matchup matrix changes:** one table per shell slot, stacked, your n-th shell and the enemy's n-th (no shell selector; the owner asked for separate tables), side panels hidden in the matrix view (owner's request), and the vehicle list skips same-named game variants (`_IGR`, `_StoryMode…`, `_NewOnBoarding`) in favour of the normal tank.
- **Unreleased obstacle fix** (`EXTRACT_VERSION` 5): 1 m obstacle grid, no hanging or hollow models, `Terrain.free_spot` moves an origin out of a building. Check for changes here: share of real hits (shooter and victim positions from replays) with a clear line of sight, 57% → 60% over 9939 hits, Berlin 27 → 39%, Ensk 20 → 33%. Dense cities are still too closed; clearing obstacles where tanks have driven raised Ensk to about 52% and Berlin to 48% in an experiment, but needs the driven paths stored by `build`.
- **Measured on 114 battles, so do not build features that assume otherwise:** small groups (1–2 tanks) do not clearly die earlier than larger ones; terrain alone does not predict damage dealt minus taken on unseen maps; spots good in other battles on the same map help only weakly. Artillery often dies about a minute after one of its 3 nearest allies. Sniper TDs hit from farther and stand in less cover than assault TDs. Wheeled LTs spot as many enemies as tracked ones but get less assisted damage.
- **Decision: no new map features for now, collect data first.** The local data has about 150 replays on 43 maps (only a handful per map); maps become useful from about 30 battles each. Importing other players' replays is the fastest way there.
- **Waiting for more data:** a won/lost filter or extra weight for wins. `won` is already stored per battle but unused, so this is a new weight function, not a format change.
- **Open:**
  - The 0.3.2 and 0.4.0 release pages have only the auto-generated changelog link (0.3.0 and 0.3.1 have their Polish notes). The texts are in `dist/opis-<version>/nowosci-<version>.md` (`dist/` is git-ignored, local only). The owner pastes release notes by hand: `gh` is not installed and they do not want to log in with it.
  - The new look and the artillery overlay have been checked in headless Firefox with simulated battles. In real battles the owner has confirmed only the banner, not the clock or the readability of the overlay.
  - The README now asks for sponsorship (GitHub Sponsors, `procrastinating-pro`) and also shows Wargaming's minimaps. Nobody has checked Wargaming's rules for fan projects that take donations; the fallback is screenshots of the demo map.
- **Offered, not requested:** a dashed frame for positions backed by one battle, and ranking repeated positions above one-off ones. Most P1–P3 currently come from a single battle.
- **Idea, not agreed yet:** keep release notes in a file in the repo and have `installers.yml` use it instead of `--generate-notes`.
- **After a game patch:** check that new battles still get added (see "Replay format").

## Commands

```bash
python3 -m venv --system-site-packages .venv && .venv/bin/pip install -e '.[dev]'

.venv/bin/python -m pytest -q                                   # all tests (a few seconds, no game needed)
.venv/bin/python -m pytest -q tests/test_all.py::test_header    # single test

.venv/bin/python -m wotmap serve                    # server in foreground, http://127.0.0.1:8765
.venv/bin/python -m wotmap inspect X.wotreplay      # packet types and position count in a replay
.venv/bin/python -m wotmap {locate,extract,build,import}
./wot.sh [start|stop|restart|status|logs|update [--force]|import <paths>]  # end-user launcher: `start` refreshes data and runs the server in background; see below for start vs restart
./wot.sh autostart [on|off|status]                  # systemd user service that follows the game process (Linux only)
```

`start` and `restart` are not interchangeable. `start` refreshes data, but leaves an already running server alone (still on the old Python code) unless the data changed. `restart` loads new Python code, but does not refresh data. So use `restart` after a Python or `config.toml` change and `start` after an `EXTRACT_VERSION`/`FORMAT` bump; changes in `wotmap/web/` only need a page reload.

`config.toml` is git-ignored and optional; `config.example.toml` is the tracked template, so document new user-facing keys there.

No linter is configured. GitHub Actions runs the tests on Ubuntu and Windows with Python 3.11–3.13, on every push to `main` and on pull requests (`.github/workflows/tests.yml`). `./wot.sh update` also runs `git pull` when there are no local changes to tracked files.

`scripts/make_demo.py` generates a random demo map in `data-demo/` (separate from the real `data/`), for viewing the UI without the game. Serve it with `.venv/bin/python -m wotmap --config data-demo/config.toml serve` (port 8766).

## Packaging

- `packaging/build_deb.sh` and `packaging/build_windows.sh` (NSIS plus embedded Python; builds on Linux) write to `dist/`. Pushing a `v<version>` tag that matches `pyproject.toml` runs `.github/workflows/installers.yml`, which builds, smoke-tests on both systems and publishes a release.
- Installed copies run `wotmap start` (`launcher.py`), the cross-platform counterpart of `wot.sh start`; keep the refresh logic of the two in step. They currently differ in one way: with new replays `wot.sh` does a full rebuild, while `launcher.refresh` appends only the new battles (through `AutoUpdater.check`).
- `config.BASE_DIR` is the checkout when `pyproject.toml` sits next to the package, otherwise a per-user directory. Never write next to the code.
- The code must run on Windows: pass `encoding="utf-8"` for text files, use `oscompat` for locking and replacing files, and open game files with `oscompat.open_shared` so the game can still delete `temp.wotreplay`.
- Both build scripts copy only `wotmap/*.py` and `wotmap/web/`. A new subpackage or data file elsewhere has to be added to both.
- Dependencies are listed in three places: `pyproject.toml`, `packaging/requirements-windows.txt` and `Depends` in `build_deb.sh`.

## Hard constraint: game rules

The README's "Zgodność z zasadami gry" section limits what the program may do. It only reads files the game writes itself: no process memory, no client modification, no in-game overlay. From a battle in progress (`temp.wotreplay`) it may use only the map, own team and vehicle, both teams' rosters, and the **player's own** position. `LiveTail` in `replay.py` deliberately discards other vehicles' positions; never add live tracking of others.

Files extracted from the game (`data/`) belong to Wargaming and must not enter the repo. The only exception is the README screenshots in `docs/img/`, which show minimaps and were added at the owner's request; use invented rosters in new ones, never real nicknames.

## Architecture

Two inputs feed `data/`, and the server reads from there:

1. **Game files → `extract`** (`gamefiles.py`, using `packed_xml.py` for BigWorld binary XML): `vehicle_{classes,ids,specs}.json` (specs include the `role` and `wheeled` tags) and `maps/<map>/{meta.json,minimap.png,terrain.npz}`. Heights and building tops are stored as int16 decimetres. Building tops (`obj_dm`) use a denser grid (about 1 m) than the ground.
2. **Replays → `build`** (`replay.py` parses, `heatmap.py` aggregates): `heatmaps/<map>.npz`, one `BattleStore` (`battles.py`) per map. It keeps each battle's sparse contribution, split into parts by vehicle tier (`parts`, tier 0 = unknown), plus metadata (tiers, result, version, source), and `total(weights, own)` sums them into a `MapGrid` on request. `for_tier` weights battles by their tier range, but vehicles of the player's class on the player's team by their own tier (replacing the battle weight, not multiplying it). A new filter should be a new weight function, not a format change. Array axes are documented in the `heatmap.py` module docstring. Only standard-mode battles are used (`heatmap.other_mode`). Files are read in parallel once there are 12 or more. `build` also writes `map_names.json` (display names, taken from replays) and `vehicle_seen.json` (vehicle frequency, for the matchup matrix).

For a request, `App.map_view` in `server.py` combines `compose.compose` (class-dependent layers defined in `layer_specs`) with `compose.tactical` (symbols, phase lines, start plan), which uses `terrain.py` for line of sight, artillery trajectories and hull-down spots. `App.command` (`/api/command`, `command.py`) builds the artillery commander view on top of the SPG `map_view`; the expensive line-of-sight part is cached separately in `App.scouting`, because it does not depend on where the artillery stands. It takes allies only as vehicle tags from the loading-screen roster, never their positions. `/api/los` and `/api/reach` run terrain analysis from an arbitrary point. `map_view` is an `lru_cache` keyed by its arguments, so anything a view depends on must be an argument (a new query parameter goes through `do_GET` → `map_view` → `grid`) or must clear the cache when it changes.

The server runs two daemon threads:
- `LiveWatcher` (`live.py`) polls `game.log` and `replays/temp.wotreplay` every second. During a battle the temp file is a raw packet stream with no JSON header or encryption, so `LiveTail` reads it incrementally. Team comes from the spawn position compared with the bases in `meta.json`.
- `AutoUpdater` (`autoupdate.py`) is woken at battle end, archives the new replay and appends it to the heatmaps.

**Reload signalling:** every build writes `data/.last_build`. `AutoUpdater` watches it, clears the `store`/`grid`/`map_view`/`scouting`/`command` caches and bumps `data_version`, and the page then reloads its view. This is how a terminal `import` reaches a running server without a restart. `extract` likewise writes `data/.extract_version` last, which makes the server reload classes, ids, specs and terrain.

**Frontend** (`wotmap/web/`): plain scripts sharing globals, loaded in the order `tactical.js`, `matrix.js`, `command.js`, `app.js`, `layout.js`. `layout.js` keeps everything on one screen (shrinks side panels via CSS `zoom`, moves the roster, switches map/matrix); its media query must match the one in `style.css`. `app.js` holds the `st` state, API calls and drawing. The server only serves top-level asset names matching `[a-z]+\.(js|css)`.

## Invariants

- **Bump versions when stored data changes**: `heatmap.FORMAT` for the heatmap layout (triggers a full rebuild), `gamefiles.EXTRACT_VERSION` for extracted data (triggers a new extract). `wot.sh` and `launcher.refresh` check both.
- `grid`, `phase_*`, `stationary_*` and `dead_weight` from `config.toml` are baked into the heatmaps at build time, and changing them does not trigger a rebuild; run `wotmap build`. `damage_share` is applied per request, but the server reads the config only at startup.
- The order of `classes.CLASSES` is the index into heatmap arrays; changing it requires a rebuild. The frontend and parts of `server.py` hardcode SPG as `4`.
- In a weighted `MapGrid`, `data` and `arrive` are scaled, while `counts`, `arrive_n` and `battles` stay true counts. Use `arrive_cells`, `raw_totals` and `counts_eff` for thresholds and displayed totals.
- `data/replays_archive/` and `data/replays_import/` (plus any `replays_dirs` from `config.toml`) are the source every full rebuild reads, and often the only copy (the game may keep just the last battle). Never delete them; heatmaps and extracted files can be regenerated. A full build also removes heatmaps of maps that no longer have any replay.
- `build(append=True)` does not deduplicate. Uniqueness comes from naming replay copies `<md5[:16]>.wotreplay`, implemented separately in `wot.sh`, `autoupdate.py` and `importer.py`; keep them consistent.
- `data/.build.lock` (flock, inside `build`) serializes builds across processes, and heatmap files are replaced atomically because the server may be reading them.
- Teams are 1/2 in replays, the API and `meta.json`, but 0/1 as array indices. Row 0 is north. Coordinates are `(x, z)` in metres, with `y` as height.
- Enemies appear in replays only when spotted. Arrival times therefore count only the recorder's own team, and enemy arrival times come from replays recorded from the opposite spawn.
- Every key in `config.toml` must be a field of `Config`; unknown keys raise an error.

## Replay format

The JSON header is stable, but packet types and offsets change with game patches (currently verified on client 2.4.2.2). If a build finds no positions, run `inspect` and adjust `position_packet` / `position_offset` (and `damage_method` for hits) in `config.toml`. Live detection (`LiveTail`) uses the same two position settings.

Tests use synthetic replays and packed XML from `tests/fakes.py`. They check the parser against the format as described here, not against the real client; a format change has to be verified with `inspect` on a real replay.
