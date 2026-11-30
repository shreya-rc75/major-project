"""Cut whole-slide images (SVS/NDPI/MRXS/TIFF, a folder of them, or a .zip containing them) into
1024x1024 tiles at full (40x) resolution, keeping only tiles that contain cells.

The tiles are ordinary PNG images that can be uploaded in NextCervical's
"New analysis" workflow (or imported in bulk with backend/scripts/import_images.py).

Usage:
    pip install openslide-bin openslide-python tifffile zarr
    python ml/wsi/tile_wsi.py --slide ASCH_ASCUS.zip --out ml/data/tiles --max-tiles 20

A zip with several slides (e.g. ASCH_01.tif ... ASCUS_06.tif) produces tiles for every slide, named
<slide>_<n>.png. macOS "__MACOSX/._*" entries are ignored. Very large plain TIFFs are read lazily
(tile by tile) with tifffile + zarr, so they never have to fit in memory.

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


def _is_slide(name: str) -> bool:
    p = Path(name)
    return (p.suffix.lower() in SLIDE_EXTS and not p.name.startswith("._")
            and "__MACOSX" not in p.parts and not p.name.startswith("."))


def extract_from_zip(path: Path, workdir: Path) -> list[Path]:
    """Extract every slide in the zip (skipping macOS metadata) and return their paths."""
    with zipfile.ZipFile(path) as z:
        members = [m for m in z.namelist() if _is_slide(m)]
        if not members:
            raise SystemExit(f"No slide file ({', '.join(sorted(SLIDE_EXTS))}) inside {path.name}: "
                             f"{z.namelist()[:10]}")
        workdir.mkdir(parents=True, exist_ok=True)
        for m in z.namelist():  # .mrxs needs companion folders, so extract all non-macOS entries
            if "__MACOSX" not in Path(m).parts and not Path(m).name.startswith("._"):
                z.extract(m, workdir)
        return [workdir / m for m in sorted(members)]


def find_slides(path: Path, workdir: Path) -> list[Path]:
    if path.is_dir():
        return sorted(p for p in path.rglob("*") if p.is_file() and _is_slide(str(p.relative_to(path))))
    if path.suffix.lower() == ".zip":
        return extract_from_zip(path, workdir)
    return [path]


class Reader:
    """OpenSlide for pyramidal formats; tifffile+zarr (lazy) for big plain TIFFs; Pillow for small images."""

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
            return
        except Exception:
            pass
        if path.suffix.lower() in (".tif", ".tiff"):
            try:
                import tifffile
                import zarr

                tif = tifffile.TiffFile(path)
                page = tif.series[0].levels[0]
                self.array = zarr.open(page.aszarr(), mode="r")
                if self.array.ndim == 3 and self.array.shape[0] in (3, 4) and self.array.shape[-1] not in (3, 4):
                    raise ValueError("planar TIFF")  # channels-first: let Pillow handle it
                self.height, self.width = self.array.shape[:2]
                self.levels = [zarr.open(lv.aszarr(), mode="r") for lv in tif.series[0].levels]
                res = page.keyframe.tags.get("XResolution")
                unit = page.keyframe.tags.get("ResolutionUnit")
                if res and unit and unit.value == 3:  # pixels per centimetre
                    num, den = res.value
                    self.mpp = 1e4 * den / num if num else None
                self.kind = "tifffile"
                return
            except Exception:
                pass
        Image.MAX_IMAGE_PIXELS = None
        self.image = Image.open(path).convert("RGB")
        self.width, self.height = self.image.size
        self.kind = "pillow"

    @staticmethod
    def _rgb(arr: np.ndarray) -> np.ndarray:
        arr = np.asarray(arr)
        if arr.ndim == 2:
            arr = np.stack([arr] * 3, axis=-1)
        if arr.dtype != np.uint8:
            arr = (arr / max(1, arr.max()) * 255).astype(np.uint8)
        return np.ascontiguousarray(arr[..., :3])

    def thumbnail(self, max_side: int = 2048) -> np.ndarray:
        if self.kind == "openslide":
            return np.array(self.slide.get_thumbnail((max_side, max_side)).convert("RGB"))
        if self.kind == "tifffile":
            # smallest pyramid level that is still >= max_side, else stride-sample level 0
            level = min((lv for lv in self.levels if max(lv.shape[:2]) >= max_side),
                        key=lambda lv: lv.shape[0], default=self.levels[0])
            step = max(1, int(max(level.shape[:2]) / max_side))
            return self._rgb(level[::step, ::step])
        im = self.image.copy()
        im.thumbnail((max_side, max_side))
        return np.array(im)

    def region(self, x: int, y: int, size: int) -> np.ndarray:
        if self.kind == "openslide":
            return np.array(self.slide.read_region((x, y), 0, (size, size)).convert("RGB"))
        if self.kind == "tifffile":
            return self._rgb(self.array[y:y + size, x:x + size])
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
    """Tile one slide file. (For zips/folders with several slides use tile_all.)"""
    if slide.suffix.lower() == ".zip" or slide.is_dir():
        results = tile_all(slide, out, tile, max_tiles, min_tissue, workdir)
        return results[0] if len(results) == 1 else {"slides": results,
                                                     "saved": [t for r in results for t in r["saved"]]}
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
    n_tissue = len(candidates)

    # Big slides can have thousands of tissue tiles: score a seeded random sample of at most 400
    if len(candidates) > 400:
        rng = np.random.default_rng(0)
        candidates = [candidates[i] for i in sorted(rng.choice(len(candidates), 400, replace=False))]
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
    summary = {"slide": slide.name, "diagnosis": slide_diagnosis(stem), "reader": reader.kind, "width": reader.width,
               "height": reader.height, "microns_per_pixel": reader.mpp, "tissue_tiles": n_tissue, "saved": saved}
    (out / f"{stem}_tiles.json").write_text(json.dumps(summary, indent=2))
    return summary


def slide_diagnosis(stem: str) -> str | None:
    """Whole-slide diagnosis from names like ASCH_01 / ASCUS_03 / HSIL-LSIL_2."""
    head = stem.split("_")[0].upper()
    return head if any(c.isalpha() for c in head) else None


def tile_all(path: Path, out: Path, tile: int = 1024, max_tiles: int = 40, min_tissue: float = 0.3,
             workdir: Path | None = None) -> list[dict]:
    slides = find_slides(path, workdir or out.parent / "_wsi_extract")
    results = []
    for s in slides:
        print(f"Tiling {s.name} ...", flush=True)
        r = tile_slide(s, out, tile, max_tiles, min_tissue)
        print(f"  {r['width']}x{r['height']} px ({r['reader']}), {r['tissue_tiles']} tissue tiles, kept {len(r['saved'])}")
        results.append(r)
    return results


def main(argv=None) -> dict:
    ap = argparse.ArgumentParser()
    ap.add_argument("--slide", required=True, help=".svs/.ndpi/.tif, a folder of slides, or a .zip of slides")
    ap.add_argument("--out", default="ml/data/tiles")
    ap.add_argument("--tile", type=int, default=1024)
    ap.add_argument("--max-tiles", type=int, default=40)
    ap.add_argument("--min-tissue", type=float, default=0.3)
    args = ap.parse_args(argv)
    results = tile_all(Path(args.slide), Path(args.out), args.tile, args.max_tiles, args.min_tissue)
    total = sum(len(r["saved"]) for r in results)
    print(f"\nSaved {total} tiles from {len(results)} slide(s) to {args.out}")
    mpps = {round(r["microns_per_pixel"], 4) for r in results if r["microns_per_pixel"]}
    if mpps:
        print(f"Microns per pixel: {sorted(mpps)}. Set MICRONS_PER_PIXEL in backend/.env for a correct scale bar.")
    return {"slides": results}


if __name__ == "__main__":
    main()
