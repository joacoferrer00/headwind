"""Download the CC0 source files into the work folder and check them. Standard library only."""

import hashlib
import urllib.request

from paths import WORK

BASE = "https://dl.polyhaven.org/file/ph-assets/"
WOOD = BASE + "Textures/jpg/2k/oak_veneer_01/oak_veneer_01_"
FILES = {
    "wood_diff.jpg": (WOOD + "diff_2k.jpg", "0ad13b8daf8dc00318a437f56e54c484"),
    "wood_nor.jpg": (WOOD + "nor_gl_2k.jpg", "a6b8dd99a4407aa5dd24d5eee25492d3"),
    "wood_arm.jpg": (WOOD + "arm_2k.jpg", "e7f6ef48ffdc1b41aeff9bc6cb170532"),
    "studio_1k.exr": (
        BASE + "HDRIs/exr/1k/brown_photostudio_02_1k.exr",
        "fb8ceb57f57abfb12175e6a1c326ac53",
    ),
    "studio_2k.exr": (
        BASE + "HDRIs/exr/2k/brown_photostudio_02_2k.exr",
        "9c5514879eb48ead00b1bcf0cf0549f6",
    ),
    "studio_4k.exr": (
        BASE + "HDRIs/exr/4k/brown_photostudio_02_4k.exr",
        "0412fe511abe7045939b46929801625a",
    ),
}


def main():
    for name, (url, md5) in FILES.items():
        path = WORK / name
        if not path.exists():
            print("fetching", url)
            request = urllib.request.Request(
                url, headers={"User-Agent": "asset-fetch/1.0"}
            )
            path.write_bytes(urllib.request.urlopen(request, timeout=120).read())
        if hashlib.md5(path.read_bytes()).hexdigest() != md5:
            path.unlink()
            raise SystemExit(f"checksum mismatch: {name}")


if __name__ == "__main__":
    main()
