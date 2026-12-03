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


# Tuned on real RIVA images against doctor-marked nucleus centres (see docs/MODEL_CARD.md):
# multi-scale difference-of-Gaussians found 92% of marked nuclei (vs 45% for global thresholding).
DOG_SIGMAS = (5.0, 8.0, 12.0)  # px at RIVA scale (crop_size 160 at 40x)
DOG_K = 2.0                     # peak threshold: mean + K * std of the blob response
DOG_MIN_SEP = 21                # px between nucleus centres


def nucleus_score(rgb: np.ndarray) -> np.ndarray:
    """0-1 map that is high for nuclei: hematoxylin-rich AND dark (cyanophilic cytoplasm is light)."""
    gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY).astype(np.float32)
    score = hematoxylin(rgb).astype(np.float32) / 255.0 * (255.0 - gray)
    return score / (score.max() + 1e-6)


def _outline(score: np.ndarray, x: int, y: int, sigma: float) -> np.ndarray:
    """Nucleus outline: local Otsu in a window around the peak; circle fallback."""
    h, w = score.shape
    r = int(3 * sigma)
    x0, y0, x1, y1 = max(0, x - r), max(0, y - r), min(w, x + r + 1), min(h, y + r + 1)
    win = (score[y0:y1, x0:x1] * 255).astype(np.uint8)
    if win.size > 16 and win.max() > win.min():
        _, m = cv2.threshold(win, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
        n, labels = cv2.connectedComponents(m)
        lab = labels[y - y0, x - x0]
        if lab > 0:
            region = (labels == lab).astype(np.uint8)
            contours, _ = cv2.findContours(region, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
            if contours:
                c = max(contours, key=cv2.contourArea)
                if cv2.contourArea(c) <= (2.5 * sigma) ** 2 * np.pi:
                    return (c.reshape(-1, 2) + [x0, y0]).astype(np.int32)
    rad = max(3.0, 1.414 * sigma)
    ang = np.linspace(0, 2 * np.pi, 16, endpoint=False)
    return np.stack([x + rad * np.cos(ang), y + rad * np.sin(ang)], 1).astype(np.int32)


def detect_nuclei(rgb: np.ndarray, crop_size: int) -> list[Cell]:
    """Find nucleus centres with a multi-scale DoG blob detector on the nucleus score map, and
    return a fixed crop_size square around each (as in the RIVA training crops)."""
    scale = crop_size / 160.0
    score = nucleus_score(rgb)
    resp = np.full(score.shape, -np.inf, np.float32)
    best_sigma = np.zeros(score.shape, np.float32)
    for sg in (s * scale for s in DOG_SIGMAS):
        d = cv2.GaussianBlur(score, (0, 0), sg) - cv2.GaussianBlur(score, (0, 0), sg * 1.6)
        better = d > resp
        resp[better], best_sigma[better] = d[better], sg
    sep = max(5, int(round(DOG_MIN_SEP * scale)))
    thr = float(resp.mean() + DOG_K * resp.std())
    peaks = (resp == cv2.dilate(resp, np.ones((sep, sep), np.uint8))) & (resp > thr)
    ys, xs = np.nonzero(peaks)
    order = np.argsort(-resp[ys, xs])
    # Non-maximum suppression: a flat (very uniform) nucleus gives several equal peaks around its rim;
    # keep the strongest and drop others inside the same blob (2 sigma) or closer than `sep`.
    kept: list[tuple[int, int, float]] = []
    for i in order:
        x, y, sg = int(xs[i]), int(ys[i]), float(best_sigma[ys[i], xs[i]])
        if all((x - kx) ** 2 + (y - ky) ** 2 > max(sep, 2 * max(sg, ks)) ** 2 for kx, ky, ks in kept):
            kept.append((x, y, sg))
            if len(kept) >= MAX_NUCLEI:
                break
    half = crop_size // 2
    cells: list[Cell] = []
    for x, y, _ in kept:
        contour = _outline(score, x, y, float(best_sigma[y, x]))
        cells.append(Cell(bbox=tuple(int(v) for v in cv2.boundingRect(contour)), contour=contour,
                          area=float(cv2.contourArea(contour)), crop_box=(x - half, y - half, crop_size)))
    return cells or _whole_image(rgb)
