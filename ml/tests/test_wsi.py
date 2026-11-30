"""Whole-slide tiling: pyramidal TIFF via OpenSlide (or Pillow fallback), zip input, background skipping."""

import json
import sys
import zipfile
from pathlib import Path

import cv2
import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "wsi"))
import tile_wsi  # noqa: E402


def make_slide(path: Path, size=4096):
    """Mostly empty glass with one cellular region in the top-left quadrant."""
    img = np.full((size, size, 3), 240, np.uint8)
    rng = np.random.default_rng(0)
    for _ in range(120):
        c = (int(rng.integers(100, size // 2 - 100)), int(rng.integers(100, size // 2 - 100)))
        cv2.circle(img, c, 60, (200, 140, 190), -1)
        cv2.circle(img, c, 18, (80, 40, 120), -1)
    try:
        import tifffile
        with tifffile.TiffWriter(path) as tw:  # tiled + pyramid => readable by OpenSlide
            tw.write(img, tile=(256, 256), photometric="rgb", subifds=2)
            tw.write(img[::2, ::2], tile=(256, 256), photometric="rgb", subfiletype=1)
            tw.write(img[::4, ::4], tile=(256, 256), photometric="rgb", subfiletype=1)
    except ImportError:
        cv2.imwrite(str(path), cv2.cvtColor(img, cv2.COLOR_RGB2BGR))
    return path


def test_tiles_only_cellular_regions(tmp_path):
    slide = make_slide(tmp_path / "ASCH_ASCUS.tif")
    s = tile_wsi.tile_slide(slide, tmp_path / "tiles", tile=1024, max_tiles=10)
    assert s["width"] == 4096 and 1 <= len(s["saved"]) <= 4  # only the top-left 2x2 tiles have cells
    for t in s["saved"]:
        assert t["x"] < 2048 and t["y"] < 2048
        assert cv2.imread(str(tmp_path / "tiles" / t["file"])).shape == (1024, 1024, 3)
    assert s["saved"][0]["file"] == "ASCH_ASCUS_1.png"
    assert json.loads((tmp_path / "tiles" / "ASCH_ASCUS_tiles.json").read_text())["slide"] == "ASCH_ASCUS.tif"


def test_zip_input(tmp_path):
    slide = make_slide(tmp_path / "S1.tif", size=2048)
    zpath = tmp_path / "S1.zip"
    with zipfile.ZipFile(zpath, "w") as z:
        z.write(slide, "folder/S1.tif")
        z.writestr("folder/readme.txt", "x")
    s = tile_wsi.tile_slide(zpath, tmp_path / "tiles", tile=1024, max_tiles=5, workdir=tmp_path / "x")
    assert len(s["saved"]) >= 1


def test_zip_without_slide_fails_clearly(tmp_path):
    zpath = tmp_path / "bad.zip"
    with zipfile.ZipFile(zpath, "w") as z:
        z.writestr("notes.txt", "nothing")
    with pytest.raises(SystemExit, match="No slide file"):
        tile_wsi.tile_slide(zpath, tmp_path / "t", workdir=tmp_path / "x")
