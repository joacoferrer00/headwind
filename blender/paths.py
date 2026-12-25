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

# The set as the page lays it out (SET.props in js/encoding.js): x, y and the turn in degrees.
# Blender y is minus the z of the page. The shadows of these things are baked, so a change
# here needs the same change there, and `python blender/build_all.py light probe poster`.
LIVE = {
    "InkBottle": (165.0, 115.0, 16.0),
    "Pencil": (158.0, -188.0, -17.0),
    "Sharpener": (50.0, 118.0, -28.0),
}
LIVE_CRUMBS = (12.0, -150.0)
DESK_DEPTH = 3.2  # js/stage.js stretches the desk towards the reader by this factor
OAK_TILE = (
    0.62  # metres of desk that one repeat of the oak covers, as in js/surfaces.js
)

# Light of the stills and of everything baked from them. Directions are in Blender axes.
SUN = (-0.72, 0.31, 0.56)  # towards the sun, the window of the panorama once turned
SUN_STRENGTH = 6.0
SUN_COLOUR = (1.0, 0.90, 0.78)
SUN_TARGET = (
    0.023,
    0.023,
    0.016,
)  # where the sun of js/stage.js aims, centre of its window pattern
WORLD_STRENGTH = 0.55
WORLD_TURN = 180.0  # degrees
EXPOSURE = 0.15  # stops
