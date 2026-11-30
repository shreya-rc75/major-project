"""Classical cell segmentation for bright-field Pap-smear images (OpenCV).

Small images (single-cell crops such as the Herlev dataset) are treated as one cell.
Larger field-of-view images are segmented: Otsu threshold on the darkness of the stain,
morphological clean-up, then distance-transform watershed to split touching cells.
"""

from __future__ import annotations

from dataclasses import dataclass

import cv2
import numpy as np

SINGLE_CELL_MAX_SIDE = 512
MAX_CELLS = 150


@dataclass
class Cell:
    bbox: tuple[int, int, int, int]  # x, y, w, h in original pixels (what is drawn)
    contour: np.ndarray  # (N, 2) int32
    area: float
    # Exact square fed to the classifier (nucleus mode); None = derive from bbox
    crop_box: tuple[int, int, int] | None = None  # x0, y0, side


def _whole_image(rgb: np.ndarray) -> list[Cell]:
    h, w = rgb.shape[:2]
    gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
    _, mask = cv2.threshold(cv2.GaussianBlur(gray, (5, 5), 0), 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)
    contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    # Outline = largest dark region if it is substantial, otherwise the image border.
    if contours and cv2.contourArea(max(contours, key=cv2.contourArea)) > 0.05 * h * w:
        c = max(contours, key=cv2.contourArea).reshape(-1, 2)
    else:
        c = np.array([[0, 0], [w - 1, 0], [w - 1, h - 1], [0, h - 1]])
    return [Cell(bbox=(0, 0, w, h), contour=c.astype(np.int32), area=float(h * w))]


def segment_cells(rgb: np.ndarray) -> list[Cell]:
    h, w = rgb.shape[:2]
    if max(h, w) <= SINGLE_CELL_MAX_SIDE:
        return _whole_image(rgb)

    scale = min(1.0, 1600 / max(h, w))  # work on a bounded size for speed
    small = cv2.resize(rgb, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA) if scale < 1 else rgb
    gray = cv2.cvtColor(small, cv2.COLOR_RGB2GRAY)
    gray = cv2.GaussianBlur(gray, (5, 5), 0)
    _, mask = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5))
    mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, kernel, iterations=2)
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, kernel, iterations=2)

    dist = cv2.distanceTransform(mask, cv2.DIST_L2, 5)
    _, fg = cv2.threshold(dist, 0.35 * dist.max(), 255, 0)
    fg = fg.astype(np.uint8)
    bg = cv2.dilate(mask, kernel, iterations=3)
    unknown = cv2.subtract(bg, fg)
    n, markers = cv2.connectedComponents(fg)
    markers = markers + 1
    markers[unknown == 255] = 0
    markers = cv2.watershed(cv2.cvtColor(gray, cv2.COLOR_GRAY2BGR), markers)

    img_area = small.shape[0] * small.shape[1]
    cells: list[Cell] = []
    for label in range(2, n + 1):
        region = (markers == label).astype(np.uint8)
        contours, _ = cv2.findContours(region, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        if not contours:
            continue
        c = max(contours, key=cv2.contourArea)
        area = cv2.contourArea(c)
        if area < 0.0008 * img_area or area > 0.5 * img_area:
            continue
        c = (c.reshape(-1, 2) / scale).astype(np.int32)
        x, y, bw, bh = cv2.boundingRect(c)
        cells.append(Cell(bbox=(x, y, bw, bh), contour=c, area=area / scale**2))

    if not cells:
        return _whole_image(rgb)
    cells.sort(key=lambda c: -c.area)
    return cells[:MAX_CELLS]


# Ruifrok & Johnston stain vectors; the hematoxylin channel highlights nuclei in Pap stain too.
_STAINS = np.array([[0.65, 0.70, 0.29], [0.07, 0.99, 0.11], [0.27, 0.57, 0.78]])
_STAINS = _STAINS / np.linalg.norm(_STAINS, axis=1, keepdims=True)
_UNMIX = np.linalg.inv(_STAINS)
MAX_NUCLEI = 300


def hematoxylin(rgb: np.ndarray) -> np.ndarray:
    od = -np.log((rgb.astype(np.float32) + 1.0) / 256.0)
    h = od.reshape(-1, 3) @ _UNMIX[:, 0]
    h = h.reshape(rgb.shape[:2])
    lo, hi = np.percentile(h, 1), np.percentile(h, 99.5)
    return np.clip((h - lo) / (hi - lo + 1e-6) * 255, 0, 255).astype(np.uint8)


def detect_nuclei(rgb: np.ndarray, crop_size: int) -> list[Cell]:
    """Find nucleus centres and return a fixed crop_size square around each (as in RIVA training crops)."""
    h, w = rgb.shape[:2]
    # Nuclei are both hematoxylin-rich and dark; cyanophilic cytoplasm is hematoxylin-rich but light.
    gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY).astype(np.float32)
    score = hematoxylin(rgb).astype(np.float32) / 255.0 * (255.0 - gray)
    score = cv2.GaussianBlur(cv2.normalize(score, None, 0, 255, cv2.NORM_MINMAX).astype(np.uint8), (5, 5), 0)
    # Two-stage Otsu: first separates background from cells, second separates nuclei from cytoplasm.
    t1, _ = cv2.threshold(score, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    fg = score[score > t1]
    t2 = cv2.threshold(fg.reshape(-1, 1), 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)[0] if fg.size > 100 else t1
    mask = (score > max(t1, t2)).astype(np.uint8) * 255
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5))
    mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, kernel, iterations=1)
    min_area, max_area = (crop_size * 0.05) ** 2, (crop_size * 0.7) ** 2
    dist = cv2.distanceTransform(mask, cv2.DIST_L2, 5)
    # local maxima of the distance map = nucleus centres (splits touching nuclei)
    min_sep = max(5, crop_size // 10)
    peaks = (dist == cv2.dilate(dist, np.ones((min_sep, min_sep), np.uint8))) & (dist >= max(2.0, crop_size * 0.03))
    n, labels, stats, _ = cv2.connectedComponentsWithStats(mask)
    cells: list[Cell] = []
    used = set()
    ys, xs = np.nonzero(peaks)
    order = np.argsort(-dist[ys, xs])
    for i in order:
        y, x = int(ys[i]), int(xs[i])
        comp = int(labels[y, x])
        area = float(stats[comp, cv2.CC_STAT_AREA])
        if comp == 0 or comp in used or not (min_area <= area <= max_area):
            continue
        used.add(comp)
        region = (labels == comp).astype(np.uint8)
        contours, _ = cv2.findContours(region, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        c = max(contours, key=cv2.contourArea).reshape(-1, 2).astype(np.int32)
        m = cv2.moments(c)
        cx = m["m10"] / m["m00"] if m["m00"] else x
        cy = m["m01"] / m["m00"] if m["m00"] else y
        half = crop_size // 2
        cells.append(Cell(bbox=tuple(int(v) for v in cv2.boundingRect(c)), contour=c, area=area,
                          crop_box=(int(round(cx)) - half, int(round(cy)) - half, crop_size)))
        if len(cells) >= MAX_NUCLEI:
            break
    return cells or _whole_image(rgb)
