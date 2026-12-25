"""Rebuild every runtime asset. See README.md.

usage: python blender/build_all.py [step ...] [-- render options]
steps, in order: fetch textures airliner ruler deskset oak sheet light probe
small plate render poster
"""

import io
import json
import os
import shutil
import struct
import subprocess
import sys
from pathlib import Path

from paths import ASSETS, HERE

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
    "oak",
    "sheet",
    "light",
    "probe",
    "small",
    "plate",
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


def oak():
    """The colour of the desk alone at half size, for the hero, which skips desk.glb."""
    from paths import WORK
    from PIL import Image

    im = Image.open(WORK / "wood_diff.webp").convert("RGB").resize((1024, 1024))
    im.save(ASSETS / "oak.webp", quality=68, method=6)


def sheet():
    """paper.glb once more with its two textures at half size, for the hero."""
    from paths import ASSETS
    from PIL import Image

    raw = (ASSETS / "paper.glb").read_bytes()
    size = struct.unpack_from("<I", raw, 12)[0]
    doc, body = json.loads(raw[20 : 20 + size]), raw[28 + size :]
    parts = []
    for view in doc["bufferViews"]:
        # a compressed view keeps its bytes in the extension, the plain fields are a fallback
        at = view.get("extensions", {}).get("EXT_meshopt_compression", view)
        start = at.get("byteOffset", 0)
        parts.append([at, body[start : start + at["byteLength"]]])
    for image in doc["images"]:
        part = parts[image["bufferView"]]
        full, small = Image.open(io.BytesIO(part[1])).convert("RGB"), io.BytesIO()
        full.resize((full.width // 2, full.height // 2), Image.LANCZOS).save(
            small, "WEBP", quality=90, method=6, use_sharp_yuv=True
        )
        part[1] = small.getvalue()
    out = b""
    for at, data in parts:
        at["byteOffset"], at["byteLength"] = len(out), len(data)
        out += data + bytes(-len(data) % 4)
    doc["buffers"][0]["byteLength"] = len(out)
    head = json.dumps(doc, separators=(",", ":")).encode()
    head += b" " * (-len(head) % 4)
    (ASSETS / "paper_small.glb").write_bytes(
        struct.pack("<4sII", b"glTF", 2, 28 + len(head) + len(out))
        + struct.pack("<I4s", len(head), b"JSON")
        + head
        + struct.pack("<I4s", len(out), b"BIN\0")
        + out
    )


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
        elif s in ("airliner", "ruler", "deskset"):
            blender(f"build_{s}.py")
        elif s in ("light", "probe", "small", "plate"):
            blender("bake.py", s, *extra)
        elif s == "render":
            blender("render.py", *extra)
        elif s == "oak":
            oak()
        elif s == "sheet":
            sheet()
        elif s == "poster":
            blender("render.py", "poster", "--samples", "160")
        else:
            raise SystemExit(f"unknown step {s}, expected one of {STEPS}")


if __name__ == "__main__":
    main()
