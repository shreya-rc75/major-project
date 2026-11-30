"""Cut a whole-slide image (SVS/NDPI/MRXS/TIFF, or a .zip containing one) into
1024x1024 tiles at full (40x) resolution, keeping only tiles that contain cells.

The tiles are ordinary PNG images that can be uploaded in NextCervical's
"New analysis" workflow (or imported in bulk with backend/scripts/import_images.py).

Usage:
    pip install openslide-bin openslide-python
    python ml/wsi/tile_wsi.py --slide ASCH_ASCUS.zip --out ml/data/tiles --max-tiles 40

Background detection uses the slide thumbnail (Otsu on saturation), so empty glass is skipped.
Tiles are ranked by how much nuclear (dark, hematoxylin-rich) material they contain.
"""

from __future__ import annotations

import argparse
import json
import zipfile
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

SLIDE_EXTS = {".svs", ".ndpi", ".mrxs", ".scn", ".tif", ".tiff", ".vms", ".bif", ".svslide"}


def extract_from_zip(path: Path, workdir: Path) -> Path:
    with zipfile.ZipFile(path) as z:
        members = [m for m in z.namelist() if Path(m).suffix.lower() in SLIDE_EXTS]
        if not members:
            raise SystemExit(f"No slide file ({', '.join(sorted(SLIDE_EXTS))}) inside {path.name}: "
                             f"{z.namelist()[:10]}")
        # .mrxs needs its companion folder: extract everything
        z.extractall(workdir)
        members.sort(key=lambda m: -z.getinfo(m).file_size)
        return workdir / members[0]


class Reader:
    """OpenSlide when available (pyramidal formats), Pillow for plain large images."""

    def __init__(self, path: Path):
        self.path = path
        self.mpp = None
        try:
            import openslide

            self.slide = openslide.OpenSlide(str(path))
            self.width, self.height = self.slide.dimensions
            mpp = self.slide.properties.get(openslide.PROPERTY_NAME_MPP_X)
            self.mpp = float(mpp) if mpp else None
            self.kind = "openslide"
        except Exception:
            Image.MAX_IMAGE_PIXELS = None
            self.image = Image.open(path).convert("RGB")
            self.width, self.height = self.image.size
            self.kind = "pillow"

    def thumbnail(self, max_side: int = 2048) -> np.ndarray:
        if self.kind == "openslide":
            return np.array(self.slide.get_thumbnail((max_side, max_side)).convert("RGB"))
        im = self.image.copy()
        im.thumbnail((max_side, max_side))
        return np.array(im)

    def region(self, x: int, y: int, size: int) -> np.ndarray:
        if self.kind == "openslide":
            return np.array(self.slide.read_region((x, y), 0, (size, size)).convert("RGB"))
        return np.array(self.image.crop((x, y, x + size, y + size)))


def tissue_mask(thumb: np.ndarray) -> np.ndarray:
    sat = cv2.cvtColor(thumb, cv2.COLOR_RGB2HSV)[..., 1]
    _, mask = cv2.threshold(cv2.GaussianBlur(sat, (5, 5), 0), 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    return cv2.morphologyEx(mask, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))


def cellularity(tile: np.ndarray) -> float:
    """Fraction of dark, purple-ish pixels (nuclei): a cheap 'interesting tile' score."""
    hsv = cv2.cvtColor(tile, cv2.COLOR_RGB2HSV)
    dark = (hsv[..., 2] < 150) & (hsv[..., 1] > 40)
    return float(dark.mean())


def tile_slide(slide: Path, out: Path, tile: int = 1024, max_tiles: int = 40, min_tissue: float = 0.3,
               workdir: Path | None = None) -> dict:
    if slide.suffix.lower() == ".zip":
        slide = extract_from_zip(slide, workdir or out.parent / "_wsi_extract")
    reader = Reader(slide)
    thumb = reader.thumbnail()
    mask = tissue_mask(thumb)
    sx, sy = thumb.shape[1] / reader.width, thumb.shape[0] / reader.height

    candidates = []
    for y in range(0, reader.height - tile + 1, tile):
        for x in range(0, reader.width - tile + 1, tile):
            m = mask[int(y * sy):max(int((y + tile) * sy), int(y * sy) + 1),
                     int(x * sx):max(int((x + tile) * sx), int(x * sx) + 1)]
            if m.size and (m > 0).mean() >= min_tissue:
                candidates.append((x, y))

    scored = []
    for x, y in candidates:
        region = reader.region(x, y, tile)
        scored.append((cellularity(region), x, y, region))
        # keep memory bounded: only hold the best 3*max_tiles regions
        if len(scored) > 3 * max_tiles:
            scored.sort(key=lambda t: -t[0])
            scored = scored[:max_tiles]
    scored.sort(key=lambda t: -t[0])

    out.mkdir(parents=True, exist_ok=True)
    stem = slide.stem
    saved = []
    for rank, (score, x, y, region) in enumerate(scored[:max_tiles], 1):
        name = f"{stem}_{rank}.png"  # <slide>_<n>.png -> import_images.py groups tiles by slide
        Image.fromarray(region).save(out / name)
        saved.append({"file": name, "x": x, "y": y, "cellularity": round(score, 4)})
    summary = {"slide": slide.name, "reader": reader.kind, "width": reader.width, "height": reader.height,
               "microns_per_pixel": reader.mpp, "tissue_tiles": len(candidates), "saved": saved}
    (out / f"{stem}_tiles.json").write_text(json.dumps(summary, indent=2))
    return summary


def main(argv=None) -> dict:
    ap = argparse.ArgumentParser()
    ap.add_argument("--slide", required=True, help=".svs/.ndpi/.tif or a .zip containing one")
    ap.add_argument("--out", default="ml/data/tiles")
    ap.add_argument("--tile", type=int, default=1024)
    ap.add_argument("--max-tiles", type=int, default=40)
    ap.add_argument("--min-tissue", type=float, default=0.3)
    args = ap.parse_args(argv)
    s = tile_slide(Path(args.slide), Path(args.out), args.tile, args.max_tiles, args.min_tissue)
    print(json.dumps({k: v for k, v in s.items() if k != "saved"}, indent=2))
    print(f"Saved {len(s['saved'])} tiles to {args.out}")
    if s["microns_per_pixel"]:
        print(f"Set MICRONS_PER_PIXEL={s['microns_per_pixel']:.4f} in backend/.env for a correct scale bar.")
    return s


if __name__ == "__main__":
    main()
