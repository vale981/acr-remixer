# SPDX-FileCopyrightText: 2026 hiro98 (vale981) and the ACR Remixer contributors
# SPDX-License-Identifier: GPL-3.0-or-later

"""Load test and camera tour in one go, without the menus: installs the
stage, lets LoadTrace open its level straight from the main menu (as
acr_loadtest.py does), then the StageTest mod flies the debug camera along
the route and acr_shots.py makes the contact sheet.

    py tools/acr_tour.py out/<stage> [--every 800] [--points FILE] [--only-points]

Prints LOADED/CRASHED/TIMEOUT like the load test, then the shots. Without a
rally session (no menus) the route's gameplay layers may stay off (start and
finish gates, tapes, spectators); terrain, trees and scenery are all there.
Use acr_autotest.py for a tour through the real menus.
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
import acr_loadtest as LT  # noqa: E402
from acr_harness import APP_ID, acr_running, kill  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("build")
    ap.add_argument("--every", type=float, default=800)
    ap.add_argument("--points", default=None, metavar="FILE", help="extra tour points (see acr_shots.py --points)")
    ap.add_argument("--only-points", action="store_true", help="tour just the --points")
    ap.add_argument("--timeout", type=float, default=300, help="seconds for the level to load")
    ap.add_argument("--settle", type=float, default=10, help="seconds after loading before the tour starts")
    ap.add_argument("--width", type=int, default=480, help="width of each saved shot (px)")
    ap.add_argument(
        "--quick",
        action="store_true",
        help="tour a real stage session (the game's quick start, see acr_launch.py; clear weather at noon) "
        "instead of the level opened on its own",
    )
    ap.add_argument("--time", type=float, default=12.0, help="--quick: start time, hours (default noon; 0: night)")
    a = ap.parse_args()
    py = sys.executable
    level = json.load(open(glob.glob(os.path.join(a.build, "*.stagegen.json"))[0], encoding="utf-8"))["name"]
    extra = (["--points", a.points] if a.points else []) + (["--only-points"] if a.only_points else [])
    shots_extra = ["--width", str(a.width)]

    kill()
    LT.close_crash_reporter()
    subprocess.run(
        [py, "-m", "stagegen.cli", "install", a.build], cwd=os.path.join(HERE, ".."), check=True, capture_output=True
    )
    subprocess.run(
        [py, os.path.join(HERE, "acr_shots.py"), "--build", a.build, "--every", str(a.every), "--prepare"] + extra,
        check=True,
    )
    if a.quick:  # into the driver's seat through the game's own quick start
        from acr_harness import drive_off
        from acr_launch import launch, variant_of

        LT.enable_mod(False)  # (it would open the level by itself)
        try:
            # the last Single Stage's weather and time otherwise (a pink-grey
            # haze in the first try); 0: EWeatherType's first, clear
            pad = launch(variant_of(a.build), weather=0, time_s=a.time * 3600)
            if pad is None:
                return 1
            drive_off(pad)
            # (a Single Stage has no debug camera: the tour views through its
            # own camera actor, as in a level opened on its own)
            r = subprocess.run(
                [py, os.path.join(HERE, "acr_shots.py"), "--build", a.build, "--every", str(a.every)]
                + ["--direct", "--timeout", "600"]
                + extra
                + shots_extra
            )
            return r.returncode
        finally:
            kill()
    LT.enable_mod(True)
    try:
        if os.path.exists(LT.TRACE):
            os.remove(LT.TRACE)
        open(LT.OPEN, "w").write(f"/Game/Levels/{level} {LT.WAIT}\n")
        t0 = time.time()
        os.startfile(f"steam://rungameid/{APP_ID}")
        state, started, gone = "TIMEOUT", False, None
        while time.time() - t0 < a.timeout:
            time.sleep(1)
            if acr_running():
                started, gone = True, None
            elif started:  # ACR restarts itself once at launch: gone for a while = crashed
                gone = gone or time.time()
                if time.time() - gone > 15:
                    state = "CRASHED"
                    break
            if f"/Levels/{level}/_Generated_/" in LT.trace():
                state = "LOADED"
                break
        print(f"{level}: {state} after {time.time() - t0:.0f} s", flush=True)
        if state != "LOADED":
            return 1
        time.sleep(a.settle)  # cells streaming in, the player controller up
        r = subprocess.run(
            [
                py,
                os.path.join(HERE, "acr_shots.py"),
                "--build",
                a.build,
                "--every",
                str(a.every),
                "--direct",
                "--timeout",
                "600",
            ]
            + extra
            + shots_extra
        )
        return r.returncode
    finally:
        kill()
        if os.path.exists(LT.OPEN):
            os.remove(LT.OPEN)
        LT.enable_mod(False)


if __name__ == "__main__":
    sys.exit(main())
