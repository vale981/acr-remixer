# ACR Remixer

[![Download](https://img.shields.io/badge/download-newest%20build-2ea44f?logo=github)](../../releases)
[![Latest release](https://img.shields.io/github/v/release/vale981/acr-remixer?label=release)](../../releases/latest)
[![Nightly build](https://github.com/vale981/acr-remixer/actions/workflows/nightly.yml/badge.svg)](../../actions/workflows/nightly.yml)
[![License: GPL v3+](https://img.shields.io/badge/license-GPL--3.0--or--later-blue)](LICENSE)
[![REUSE status](https://api.reuse.software/badge/github.com/vale981/acr-remixer)](https://api.reuse.software/info/github.com/vale981/acr-remixer)
![Windows](https://img.shields.io/badge/platform-Windows-0078D6?logo=windows)
![Assetto Corsa Rally](https://img.shields.io/badge/game-Assetto%20Corsa%20Rally%20(unofficial)-c0392b)
[![Contributions welcome](https://img.shields.io/badge/contributions-welcome-orange)](#contributing)

**New rally stages for Assetto Corsa Rally, generated from the game's own stages.**

ACR Remixer builds new stages for each of the game's ten base stages: a
generated road between the original start and finish, with matching
pacenotes, in the original surface, terrain and forest. The corners,
straights and hills are learnt from the real stages of the same rally. Every
seed gives a different road. Everything is built from the local game
install; nothing is downloaded.

![A generated Hafren South stage in the game](docs/demo/hafren-south-road.jpg)

> **Unofficial fan project.** Not affiliated with, endorsed by or supported by
> Kunos Simulazioni, Supernova Games Studios or the publisher of Assetto Corsa
> Rally. "Assetto Corsa" is a trademark of its owner. ACR Remixer contains no
> game files: stages are generated locally from an installed copy of the
> game. Offline use at one's own risk; game updates may break it.

> **Status: early, good enough for practice.** Generated stages load and
> drive on all ten locations. Their surroundings are simpler than the
> originals' (see [Known issues](#known-issues)).

<a id="contributing"></a>

> **Contributions welcome:** bug reports, ideas and pull requests, as an
> [issue](../../issues), a [pull request](../../pulls), or by mail to
> **acr-remix [at] protagon [dot] space**. For bugs, *Bug report → Export bug
> report* in the window writes one file with everything needed (the user
> name is hidden).

---

## Examples

Four generated stages, 4 km of generated road each (seed 7): the route map
the build writes (`layout.png`; blue: the original start and finish, red:
the generated road) and a view of the road in the game.

| Stage | Route and height profile | On the road |
|---|---|---|
| **Wales – Hafren South**<br>gravel through Welsh forest | <img src="docs/demo/hafren-south-map.png" width="380" alt="Wales – Hafren South: generated route map"> | <img src="docs/demo/hafren-south.jpg" width="420" alt="Wales – Hafren South: the generated road in the game"> |
| **Greece – Elatia**<br>loose gravel in Greek scrubland | <img src="docs/demo/elatia-map.png" width="380" alt="Greece – Elatia: generated route map"> | <img src="docs/demo/elatia.jpg" width="420" alt="Greece – Elatia: the generated road in the game"> |
| **Sweden – Vargåsen**<br>snow | <img src="docs/demo/vargasen-map.png" width="380" alt="Sweden – Vargåsen: generated route map"> | <img src="docs/demo/vargasen.jpg" width="420" alt="Sweden – Vargåsen: the generated road in the game"> |
| **Alsace – Saverne**<br>Alsace forest road | <img src="docs/demo/saverne-map.png" width="380" alt="Alsace – Saverne: generated route map"> | <img src="docs/demo/saverne.jpg" width="420" alt="Alsace – Saverne: the generated road in the game"> |

## Quick start

1. **Download** `acr-remixer.exe` from the topmost entry on the
   [Releases page](../../releases) (a version release or the newer
   *nightly*). It is a single file; nothing to install.
2. **Start it.** Windows may warn that the program is not signed:
   *More info* → *Run anyway*.
3. The game is **found through Steam**. Otherwise: ⚙ *Settings* → paste the game
   folder, e.g. `D:\SteamLibrary\steamapps\common\Assetto Corsa Rally`.
4. Pick a **stage**, a **length** and a **seed** (any number, or 🎲), then
   **Generate**. A generated stage takes several minutes to build.
5. The stage is installed right away (a running ACR is closed first);
   *Options* has *Start ACR afterwards*, the foliage switches and batches.
   The road's settings are under *Road*; ☀/🌙 switches the light and dark
   look.

Each stage appears **next to the originals**, under its rally, e.g.
*Free Practice* → **Wales** → **Hafren South · seed 1 · 4.5 km**. The
originals stay untouched; the window lists the installed stages, each with
*Uninstall*.

![The ACR Remixer window with a generated stage](docs/gui-map.png)

## Generated stages

The chosen stage supplies the start, the finish, the road surface (gravel,
tarmac or snow), the ground and the trees; the road in between is
generated, and the co-driver's pacenotes are made from it.

| Setting | Effect (command line) |
|---|---|
| **Length**, **Seed** | Length of the generated road; another seed, another road. |
| **Corners** | Shares of slow (1–2), medium (3–4) and fast (5–6) corners (`--corners slow:20,medium:50,fast:30`). |
| **Corners from the real stages** | On by default: corner shapes, straights, direction changes and height profiles drawn from the real stages of the same rally (`--road-model real`). Off: a simpler generator with its own *Straights* and *change direction* settings (`simple`). |
| **Roads like those of …** | Sliders per rally blend their roads by weight, e.g. Welsh roads with Monte Carlo's hairpins (`--road-model wales:0.7,montecarlo:0.3`). The look stays the chosen stage's. |
| **Hills, crests, jumps** | Hills scales the grades (0 flat, 2 twice as steep); crests and jumps per km are added on top (`--hills`, `--crests`, `--jumps`). |
| **Land around the road** | 0 a flat valley floor, 1 default, 2 twice as hilly (`--relief`). |
| **Forest** | 0 open land, 1 default, 1.5 dense (`--forest-density`). |
| **Road width** | 0 = the stage's own (`--road-width`). |
| **Pacenotes** | Optional: the road written in co-driver language, e.g. `L4 long into R2 tightens 100 crest R5 50 L3`, or the game's own words (`Left4 Long Dist100 Right2 OverCrest`). |

The build log lists what came out: corners per km and by severity,
hairpins, straights, crests and jumps, climb and descent, steepest grade.

The road and the ground around it are drawn as procedural mesh sections
(the method of [ACRMapGenerator](https://github.com/icq4ever/ACRMapGenerator)),
in the location's own road, shoulder and terrain materials, with wheel
ruts along the generated line. Trees beside the road keep their collision.

Generated stages get a **share code** with the location, length, seed and
generator settings; loading it builds the same stage:

```
G1:WalesS4HafrenSouth:3000:77:c=slow=30+medium=50+fast=20,s=25-200,a=0.6,h=1.2,m=montecarlo=0.6+sweden=0.4,w=0,v=0.15,r=1,t=1:F-L:5751:8M
```

(`G1` is the road generator's version: a version that draws roads
differently refuses older codes instead of building another road).

## Classic mode

In **Classic** mode (the switch under the stage), the stage's own road is cut into pieces
and joined in a new order (the original ACR Remixer). This mode is
needed for **mixed stages** (pieces of several stages, also across rallies)
and **practice sequences** (one hard piece several times in a row, e.g.
`0-1 7-11 7-11r 7-11 18-19`). Only Hafren South and Elatia are verified in
this mode.

Classic stages get a **share code** that rebuilds exactly the same stage,
also with later versions:

```
R2:WalesS4HafrenSouth:0-1352,2451-3255,3255-4300,4656-5592:FG-:5751:EU
```

(pieces in metres along the original route, `r` = backwards; mixed stages
get `R3:` codes that name every stage used).

![Mixing three rallies: Hafren South with pieces of Elatia and Saverne](docs/gui-mix.png)

## Good to know

- **It's a mod:** each stage adds a few files to
  `Assetto Corsa Rally\acr\Content\Paks\~mods`, plus one shared file with
  the menu entries. *Uninstall* removes them; original game files are never
  changed.
- **Online / leaderboards:** generated stages are meant for offline
  practice. The optional *Block ACR online* setting (⚙ *Settings*) adds a firewall rule
  while a generated stage is installed.
- **Foliage:** *Forest / Grass & rocks / Ground grass* can be unticked on
  slower PCs.

### Known issues

- The ground around generated roads is plainer than the originals': one
  even mix of the location's ground layers, no distant mountains.
- Side roads and junctions of the original stages are not carried over.
- In places a smooth, shiny strip lies between the road and its verge.

---

## For developers

The GUI (`gui/`, Rust + [egui](https://github.com/emilk/egui)) runs the
Python backend (`stagegen/`), embedded as a frozen exe in release builds.
Base-game files are Oodle-compressed; `oodle_shim/` provides an open-source
decompressor DLL (via [oozextract](https://crates.io/crates/oozextract), MIT).

```
pip install -r requirements.txt                 # numpy, scipy (+ matplotlib for PNG previews)
python -m stagegen.cli list                     # levels in the install
python -m stagegen.cli build --level WalesS4HafrenSouth --synthetic-middle 4000 --seed 7 --out out --install
python -m stagegen.cli build ... --road-model wales:0.7,montecarlo:0.3 --relief 1.5 --forest-density 1.2
python -m stagegen.cli build ... --pacenotes "L4 long into R2 tightens 100 crest R5"
python -m stagegen.cli build ... --cfg synthetic_road_verge=0           # any WPConfig option
python -m stagegen.cli build --level WalesS4HafrenSouth --length 4500 --seed 1 --out out    # classic mode
python -m stagegen.cli build --level WalesS4HafrenSouth --mix WalesS3HafrenNorth --length 9000 --seed 1 --out out
python -m stagegen.cli segments --level WalesS4HafrenSouth --json       # stock map and pieces (classic)
python -m stagegen.cli check out/<stage>                                # drive check (also at the end of a build)
python -m stagegen.cli installed                                        # installed stages
python -m stagegen.cli uninstall [--stage <name>]                       # one or all
python tools/acr_loadtest.py out/<stage> -n 3                           # does it load? (UE4SS + LoadTrace)
python tools/acr_tour.py out/<stage> --every 800                        # load + camera tour without the menus
```

Tests (CI runs only `-m "not game"`, so no game data reaches CI logs; tests
that read the install are marked `game`):

```
pip install -r requirements-dev.txt
python -m pytest tests
cargo test --manifest-path gui/Cargo.toml
```

Release build (as `.github/workflows/nightly.yml`; pushing a `v*` tag
publishes a release with `docs/release-notes/<tag>.md`):

```
cargo build --release --manifest-path oodle_shim/Cargo.toml
python -m PyInstaller packaging/backend.spec --distpath packaging/dist --workpath packaging/build
cargo build --release --manifest-path gui/Cargo.toml      # embeds packaging/dist/stagegen-backend.exe
```

Ideas looked into but not built yet, with what is known about each:
[docs/IDEAS.md](docs/IDEAS.md).

### How a generated stage is built

1. **Road model** (`build/roadmodel.py`): corners (curvature profiles by
   severity), straights and 300 m grade profiles from the real routes of the
   rally; sampled, mirrored and varied into a new road.
2. **Layout** (`build/synth.py`): the generated road between the stage's
   start and finish pieces; a cross-section strip (road, verge, ditch, bank)
   along it, blended into generated ground tiles.
3. **Level** (`build/wp.py`): road and ground as procedural mesh sections on
   the start trigger's component (`build/procmesh.py`); trees and plants
   planted along the road, their baked collision moved with them; route
   splines, start/finish, splits and pacenotes rebuilt.
4. **Collision** (`DA_*BakedData`) and an IoStore container
   (`pakchunk99-<Level>_Stagegen_9_P`) overriding only the rewritten
   packages.

Reverse-engineered formats (`stagegen/extract/`, `stagegen/build/`): IoStore
TOC v8, zen package headers, unversioned properties, dmphysics baked data,
DMSpline curves, pacenote tables, cooked static mesh LODs, (H)ISM foliage,
World Partition runtime hashes, UProceduralMeshComponent sections.

## Contributors

- [hiro98 (vale981)](https://github.com/vale981): author
- [iceone88](https://github.com/iceone88): zlib-compressed IoStore blocks,
  robust reading of the backend's output in the GUI
- [rcarballostra](https://github.com/rcarballostra): offline drive check of
  built stages (`stagegen.cli check`), stage tables that keep other mods'
  stages, Monte Carlo loading fixes
- The procedural mesh method follows
  [ACRMapGenerator](https://github.com/icq4ever/ACRMapGenerator) by icq4ever.

## License

[GNU GPL v3 or later](LICENSE): © 2026 hiro98 (vale981) and the ACR Remixer
contributors. Free software: it may be used, studied, changed and shared;
whoever distributes it, changed or not, passes on the same freedoms (keep
the copyright notices, mark changes, make the complete source available
under the GPL). Improvements are welcome back here as pull requests. No
warranty.

Versions up to and including v0.1.2 were released under the MIT license and
remain available under it. Contributions received under MIT (by iceone88)
keep their MIT notice; those files say `GPL-3.0-or-later AND MIT`, the MIT
text is in `LICENSES/MIT.txt`.

This covers ACR Remixer's own code only. It contains no game files. The
in-game screenshots in `docs/` show the game's content, which belongs to its
owners and is not under these licenses. Licenses are recorded following
[REUSE](https://reuse.software) (SPDX headers, `REUSE.toml`, `LICENSES/`).
Third-party parts keep their own licenses, e.g.
[oozextract](https://crates.io/crates/oozextract) (MIT),
[egui](https://github.com/emilk/egui) (MIT/Apache-2.0), numpy and scipy (BSD).
