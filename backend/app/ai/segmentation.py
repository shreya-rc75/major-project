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
    bbox: tuple[int, int, int, int]  # x, y, w, h in original pixels
    contour: np.ndarray  # (N, 2) int32
    area: float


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
