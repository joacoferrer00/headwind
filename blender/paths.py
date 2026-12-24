"""Folders and scene constants shared by every script. Standard library only."""

import os
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
ASSETS = REPO / "src" / "headwind" / "site" / "approach" / "assets"
SHOTS = REPO / ".plans" / "next-level" / "approach-shots" / "blender"
# Downloads, uncompressed textures and .blend files. Safe to delete.
WORK = Path(
    os.environ.get(
        "HEADWIND_BLENDER_WORK", Path(tempfile.gettempdir()) / "headwind-blender"
    )
)
for folder in (ASSETS, WORK):
    folder.mkdir(parents=True, exist_ok=True)

MM = 0.001  # the scene is in metres, sizes below are in millimetres

# Ruler
FACE = 36.0  # width of one face
RULER_HEIGHT = 300.0
ZERO_AT = 30.0  # height of the 0 tick above the foot
PER_MINUTE = 20.0  # millimetres of ruler per minute
MINUTES = 12
STRIP = 11.8  # width of each graduated strip

# Aircraft: real metres divided by 350
AIRCRAFT_SCALE = 1 / 350

# Paper: A2 sheet, origin at the point where the ruler stands
PAPER_X = (-330.0, 264.0)
PAPER_Y = (-230.0, 190.0)
LAP_RADIUS = 78.0
