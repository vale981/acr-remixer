# SPDX-FileCopyrightText: 2026 hiro98 (vale981) and the ACR Remixer contributors
# SPDX-License-Identifier: GPL-3.0-or-later

"""Start ACR straight onto a stage (no menus): the StageTest UE4SS mod runs
the game's own quick start (main menu "QuickGoToTrack", a Single Stage) with
the requested track variant.

    py tools/acr_launch.py out/<stage>              # install the build, drive its forward variant
    py tools/acr_launch.py out/<stage> --reverse
    py tools/acr_launch.py --variant WalesS4HafrenSouthFullForward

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


def main() -> int:
    import acr_shots as S
    from acr_harness import acr_running, kill

    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("build", nargs="?", help="a built stage folder (installed first)")
    ap.add_argument("--variant", help="a track variant row instead (e.g. WalesS4HafrenSouthFullForward)")
    ap.add_argument("--reverse", action="store_true", help="the build's reverse variant")
    ap.add_argument("--timeout", type=float, default=300, help="seconds to reach the car")
    a = ap.parse_args()
    if not (a.build or a.variant):
        ap.error("a build or --variant")

    variant = a.variant
    if a.build:
        meta = json.load(open(glob.glob(os.path.join(a.build, "*.stagegen.json"))[0], encoding="utf-8"))
        variant = variant or meta["name"] + ("FullReverse" if a.reverse else "FullForward")
    kill()
    if a.build:
        subprocess.run(
            [sys.executable, "-m", "stagegen.cli", "install", a.build],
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
    os.startfile("steam://rungameid/3917090")
    t0 = time.time()
    print(f"launching {variant} ...", flush=True)
    pad, last_a = None, 0.0
    while time.time() - t0 < a.timeout:
        time.sleep(1)
        try:
            state = open(ui).read()
        except OSError:
            state = ""
        if "IN_CAR" in state:
            print(f"in the car after {time.time() - t0:.0f} s", flush=True)
            return 0
        # the quick start ends in the service park: its page waits for "start
        # stage" (A), as after the menus
        if "ServiceParkPage" in state and time.time() - last_a > 8:
            if pad is None:
                import vgamepad as vg

                from acr_harness import focus

                pad = vg.VX360Gamepad()
                time.sleep(3)  # a freshly connected pad is ignored briefly
            focus()
            pad.press_button(button=vg.XUSB_BUTTON.XUSB_GAMEPAD_A)
            pad.update()
            time.sleep(0.25)
            pad.release_button(button=vg.XUSB_BUTTON.XUSB_GAMEPAD_A)
            pad.update()
            last_a = time.time()
            print("service park: start stage (A)", flush=True)
        if time.time() - t0 > 60 and not acr_running():
            print("the game is not running (crashed?)")
            return 1
    print("timed out; screens: " + state)
    return 1


if __name__ == "__main__":
    sys.exit(main())
