"""Rebuild every runtime asset. See README.md.

usage: python blender/build_all.py [step ...] [-- render options]
steps, in order: fetch textures airliner ruler deskset env oak render poster
"""

import os
import shutil
import subprocess
import sys
from pathlib import Path

from paths import ASSETS, HERE, SHOTS

BLENDER = (
    os.environ.get("BLENDER")
    or shutil.which("blender")
    or str(Path.home() / "tools/blender/blender-5.3.1-windows-x64/blender.exe")
)
STEPS = [
    "fetch",
    "textures",
    "airliner",
    "ruler",
    "deskset",
    "env",
    "oak",
    "render",
    "poster",
]
NOISE = ("Fra:", "Read ", "Blender quit", "Info:", "Saved:")


def run(cmd):
    env = dict(os.environ, PYTHONPATH=str(HERE), PYTHONDONTWRITEBYTECODE="1")
    p = subprocess.Popen(
        [str(c) for c in cmd],
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        errors="replace",
    )
    for line in p.stdout:
        if (
            line.strip()
            and not line.startswith(NOISE)
            and "WARNING" not in line
            and "INFO" not in line
        ):
            print(line.rstrip(), flush=True)
    if p.wait():
        raise SystemExit(f"failed: {Path(str(cmd[0])).name}")


def blender(script, *args):
    run(
        [
            BLENDER,
            "-b",
            "--factory-startup",
            "--python-exit-code",
            "3",
            "--python-use-system-env",
            "--python",
            HERE / script,
            "--",
            *args,
        ]
    )


def font():
    return next(Path(BLENDER).resolve().parent.glob("*/datafiles/fonts/Inter.woff2"))


def poster():
    """The aircraft parked on the paper: a still for the text version, with no reading in it."""
    from PIL import Image

    blender("render.py", "poster", "--samples", "160")
    im = Image.open(SHOTS / "poster.png").convert("RGB")
    for quality in range(88, 40, -4):
        im.save(ASSETS / "poster.webp", quality=quality, method=6)
        if (ASSETS / "poster.webp").stat().st_size < 240_000:
            return


def oak():
    """The colour of the desk alone at half size, for the hero, which skips desk.glb."""
    from paths import WORK
    from PIL import Image

    im = Image.open(WORK / "wood_diff.webp").convert("RGB").resize((1024, 1024))
    im.save(ASSETS / "oak.webp", quality=68, method=6)


def main():
    args = sys.argv[1:]
    extra = args[args.index("--") + 1 :] if "--" in args else []
    steps = [a for a in (args[: args.index("--")] if "--" in args else args)] or STEPS
    for s in steps:
        print("==", s, flush=True)
        if s == "fetch":
            run([sys.executable, HERE / "fetch_sources.py"])
        elif s == "textures":
            run([sys.executable, HERE / "make_textures.py", font(), *extra])
        elif s in ("airliner", "ruler", "deskset", "env"):
            blender(f"build_{s}.py")
        elif s == "render":
            blender("render.py", *extra)
        elif s == "oak":
            oak()
        elif s == "poster":
            poster()
        else:
            raise SystemExit(f"unknown step {s}, expected one of {STEPS}")


if __name__ == "__main__":
    main()
