# SPDX-FileCopyrightText: 2026 hiro98 (vale981) and the ACR Remixer contributors
# SPDX-License-Identifier: GPL-3.0-or-later

"""Start ACR straight onto a stage (no menus): the StageTest UE4SS mod runs
the game's own quick start (main menu "QuickGoToTrack", a Single Stage) with
the requested track variant.

    py tools/acr_launch.py out/<stage>              # install the build, drive its forward variant
    py tools/acr_launch.py out/<stage> --reverse
    py tools/acr_launch.py --variant WelesS4HafrenSouthFullForward   # (the game's spelling)

Waits until the player sits in the car (the mod's ui.txt says IN_CAR) and
leaves the game running. Car, weather and options: the last Single Stage's.
"""

from __future__ import annotations

import argparse
import glob
import json
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)


def variant_of(build: str, reverse: bool = False) -> str:
    """The track variant row of a built stage (its forward or reverse)."""
    meta = json.load(open(glob.glob(os.path.join(build, "*.stagegen.json"))[0], encoding="utf-8"))
    return meta["name"] + ("FullReverse" if reverse else "FullForward")


def known_variants() -> set[str]:
    """Track variant rows the game knows: the base game's (DT_Tracks; note its
    spelling, e.g. WelesS4HafrenSouthFullForward) and the installed stages'."""
    sys.path.insert(0, os.path.join(HERE, ".."))
    from stagegen.build.tables import STAGE_META, T_TRACKS, Table
    from stagegen.extract.iostore import base_game_fs
    from stagegen.extract.real import DEFAULT_PAKS
    from stagegen.extract.zen import Package

    out = {str(n) for n in Table(Package(base_game_fs(DEFAULT_PAKS).read(T_TRACKS))).names}
    out = {n for n in out if n.endswith(("Forward", "Reverse"))}
    for f in glob.glob(os.path.join(DEFAULT_PAKS, "~mods", "*" + STAGE_META)):
        name = json.load(open(f, encoding="utf-8"))["name"]
        out |= {name + "FullForward", name + "FullReverse"}
    return out


def launch(variant: str, build: str | None = None, timeout: float = 300, weather=None, time_s=None):
    """Install `build` (if given), start the game onto `variant` and wait for
    the driver's seat. weather (EWeatherType number) and time_s (start time,
    seconds after midnight) replace the last Single Stage's. Returns the
    virtual pad (for driving off), or None if the car was never reached."""
    import vgamepad as vg

    import acr_shots as S
    from acr_harness import acr_running, focus, kill, tap

    kill()
    if build:
        subprocess.run(
            [sys.executable, "-m", "stagegen.cli", "install", build],
            cwd=os.path.join(HERE, ".."),
            check=True,
            capture_output=True,
        )
    mod = S.install_mod()
    ui = os.path.join(mod, "ui.txt")
    if os.path.exists(ui):
        os.remove(ui)
    with open(os.path.join(mod, "launch.txt"), "w") as f:
        f.write(f"stage={variant}\n")
        if weather is not None:
            f.write(f"weather={int(weather)}\n")
        if time_s is not None:
            f.write(f"time={float(time_s):.0f}\n")
    os.startfile("steam://rungameid/3917090")
    pad = vg.VX360Gamepad()  # connected early: a fresh pad is ignored for a moment
    t0 = time.time()
    print(f"launching {variant} ...", flush=True)
    last_a, state = 0.0, ""
    while time.time() - t0 < timeout:
        time.sleep(1)
        try:
            state = open(ui).read()
        except OSError:
            state = ""
        if "IN_CAR" in state:
            print(f"in the car after {time.time() - t0:.0f} s", flush=True)
            return pad
        # the quick start ends in the service park: its page waits for "start
        # stage" (A), as after the menus
        if "ServiceParkPage" in state and time.time() - last_a > 8:
            focus()
            tap(pad, vg.XUSB_BUTTON.XUSB_GAMEPAD_A)
            last_a = time.time()
            print("service park: start stage (A)", flush=True)
        if time.time() - t0 > 60 and not acr_running():
            print("the game is not running (crashed?)")
            return None
    print("timed out; screens: " + state)
    return None


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("build", nargs="?", help="a built stage folder (installed first)")
    ap.add_argument(
        "--variant", help="a track variant row instead (e.g. WelesS4HafrenSouthFullForward: the game's spelling)"
    )
    ap.add_argument("--reverse", action="store_true", help="the build's reverse variant")
    ap.add_argument("--timeout", type=float, default=300, help="seconds to reach the car")
    ap.add_argument("--weather", type=int, help="weather type (EWeatherType number; 0: clear)")
    ap.add_argument("--time", type=float, help="start time, hours (e.g. 12 for noon)")
    a = ap.parse_args()
    if not (a.build or a.variant):
        ap.error("a build or --variant")
    variant = a.variant or variant_of(a.build, a.reverse)
    if a.variant:
        # an unknown row crashed the game while loading (the base game spells
        # Wales "Weles" in its rows: WalesS4HafrenSouthFullForward isn't one)
        known = known_variants()
        if variant not in known:
            import difflib

            near = difflib.get_close_matches(variant, sorted(known), n=3, cutoff=0.6)
            ap.error(f"no track variant {variant}" + (f"; did you mean {', '.join(near)}?" if near else ""))
    t_s = None if a.time is None else a.time * 3600
    return 0 if launch(variant, a.build, a.timeout, a.weather, t_s) is not None else 1


if __name__ == "__main__":
    sys.exit(main())
