"""Store the 1k studio panorama as a half-float DWAA EXR, a fraction of the size of the .hdr file."""

import bpy
import kit
from paths import ASSETS, WORK

kit.reset()
im = bpy.data.images.load(str(WORK / "studio_1k.exr"))
s = bpy.context.scene.render.image_settings
s.file_format, s.color_mode, s.color_depth, s.exr_codec, s.quality = (
    "OPEN_EXR",
    "RGB",
    "16",
    "DWAA",
    80,
)
im.save_render(str(ASSETS / "studio_window_1k.exr"))
