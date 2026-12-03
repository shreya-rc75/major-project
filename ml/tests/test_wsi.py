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


def test_multi_slide_zip_with_macos_junk(tmp_path):
    """Mirrors the team Drive file: ASCH_01.tif, ASCUS_01.tif + __MACOSX/._*.tif entries."""
    zpath = tmp_path / "ASCH_ASCUS.zip"
    with zipfile.ZipFile(zpath, "w") as z:
        for name in ("ASCH_01", "ASCUS_01"):
            make_slide(tmp_path / f"{name}.tif", size=2048)
            z.write(tmp_path / f"{name}.tif", f"{name}.tif")
            z.writestr(f"__MACOSX/._{name}.tif", b"\x00\x05\x16\x07 mac metadata")
    results = tile_wsi.tile_all(zpath, tmp_path / "tiles", tile=1024, max_tiles=3, workdir=tmp_path / "x")
    assert [r["slide"] for r in results] == ["ASCH_01.tif", "ASCUS_01.tif"]
    assert [r["diagnosis"] for r in results] == ["ASCH", "ASCUS"]
    names = sorted(p.name for p in (tmp_path / "tiles").glob("*.png"))
    assert names[0].startswith("ASCH_01_") and any(n.startswith("ASCUS_01_") for n in names)


def test_big_plain_tiff_is_read_lazily(tmp_path):
    """A non-pyramidal (stripped) TIFF that OpenSlide rejects is read tile-by-tile with tifffile + zarr."""
    tifffile = pytest.importorskip("tifffile")
    pytest.importorskip("zarr")
    img = np.full((3072, 3072, 3), 240, np.uint8)
    cv2.circle(img, (500, 500), 200, (90, 40, 120), -1)
    path = tmp_path / "ASCUS_09.tif"
    tifffile.imwrite(path, img, photometric="rgb", rowsperstrip=64)
    r = tile_wsi.Reader(path)
    assert r.kind in ("tifffile", "openslide")
    assert (r.width, r.height) == (3072, 3072)
    assert r.region(0, 0, 1024).shape == (1024, 1024, 3)
    assert max(r.thumbnail(512).shape[:2]) <= 1536


def test_slide_level_evaluation(tmp_path):
    torch = pytest.importorskip("torch")
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "backend"))
    import evaluate_slides

    from app.ai.arch import build_model
    from app.ai.engine import InferenceEngine

    torch.manual_seed(0)
    meta = {"name": "t", "arch": "mobilenet_v3_small", "version": "0", "input_size": 64, "temperature": 1.0,
            "classes": ["NILM", "ASCUS", "LSIL", "ASCH", "HSIL", "SCC"], "mean": [0.5] * 3, "std": [0.25] * 3,
            "uncertainty_threshold": 0.0, "crop_mode": "nucleus", "crop_size": 160}
    torch.save({"state_dict": build_model("mobilenet_v3_small", 6).state_dict(), "meta": meta}, tmp_path / "m.pt")
    tiles = tmp_path / "tiles"
    tiles.mkdir()
    for slide in ("ASCH_01", "ASCUS_01"):
        img = np.full((512, 512, 3), 235, np.uint8)
        for k in range(3):
            cv2.circle(img, (100 + 150 * k, 256), 50, (200, 150, 190), -1)
            cv2.circle(img, (100 + 150 * k, 256), 15, (70, 35, 115), -1)
        cv2.imwrite(str(tiles / f"{slide}_1.png"), img)
    res = evaluate_slides.evaluate(tiles, InferenceEngine(tmp_path / "m.pt"), tmp_path / "out")
    assert set(res["per_slide"]) == {"ASCH_01", "ASCUS_01"}
    assert res["per_slide"]["ASCH_01"]["cells"] == 3 and set(res["by_diagnosis"]) == {"ASCH", "ASCUS"}
    assert (tmp_path / "out" / "slide_stage_mix.png").exists()
