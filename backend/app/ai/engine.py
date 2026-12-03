"""Inference engine: segment → classify each cell (calibrated) → aggregate → Grad-CAM → overlays.

Aggregation rule (documented in docs/MODEL_CARD.md):
- Each cell gets temperature-scaled probabilities. If its top probability is below the
  uncertainty threshold, that cell is "inconclusive".
- Image finding = the most severe grade found with confidence (high_grade > low_grade).
- "normal" only if every cell is confidently normal; otherwise "inconclusive".
This errs towards flagging for review, the safer failure mode in screening.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np
import torch

from app.ai.arch import build_model, gradcam_layer
from app.ai.segmentation import Cell, detect_nuclei, segment_cells
from app.ai_constants import STAGE_SCALE, STAGE_TO_GRADE

SEVERITY = ["high_grade", "low_grade"]  # most severe first
LABEL_COLORS_RGB = {  # colour-blind-safe (Okabe-Ito)
    "normal": (0, 158, 115),
    "low_grade": (230, 159, 0),
    "high_grade": (213, 94, 0),
    "inconclusive": (153, 153, 153),
}
BATCH = 32


@dataclass
class CellResult:
    cell: Cell
    label: str  # grade: normal / low_grade / high_grade / inconclusive
    confidence: float
    probabilities: dict  # grade probabilities
    stage: str | None = None  # Bethesda stage (stage models only)
    stage_probabilities: dict | None = None


class InferenceEngine:
    def __init__(self, checkpoint_path: str | Path, sha256: str | None = None):
        ckpt = torch.load(checkpoint_path, map_location="cpu", weights_only=False)
        if "meta" not in ckpt or "state_dict" not in ckpt:
            raise ValueError("Checkpoint missing 'meta'/'state_dict'. Train with ml/train.py.")
        self.meta = ckpt["meta"]
        self.classes: list[str] = self.meta["classes"]
        self.size = int(self.meta["input_size"])
        self.mean = np.array(self.meta["mean"], dtype=np.float32)
        self.std = np.array(self.meta["std"], dtype=np.float32)
        self.temperature = float(self.meta.get("temperature", 1.0))
        self.threshold = float(self.meta.get("uncertainty_threshold", 0.6))
        self.sha256 = sha256
        self.device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
        self.model = build_model(self.meta["arch"], len(self.classes))
        self.model.load_state_dict(ckpt["state_dict"])
        self.model.to(self.device).eval()
        self._target = gradcam_layer(self.model, self.meta["arch"])
        self.crop_mode = self.meta.get("crop_mode", "cell")
        self.crop_size = int(self.meta.get("crop_size") or 160)
        self.is_stage_model = set(self.classes) <= set(STAGE_SCALE) and "NILM" in self.classes

    @property
    def name(self) -> str:
        return self.meta.get("name", self.meta["arch"])

    @property
    def version(self) -> str:
        return str(self.meta.get("version", "unknown"))

    # ---------- preprocessing ----------
    def _crop(self, rgb: np.ndarray, cell: Cell) -> tuple[np.ndarray, tuple[int, int, int, int]]:
        """Square crop around the cell with 15% padding, edge-replicated at borders."""
        h, w = rgb.shape[:2]
        if cell.crop_box is not None:
            x0, y0, side = cell.crop_box
        else:
            x, y, bw, bh = cell.bbox
            side = int(max(bw, bh) * 1.15) + 2
            cx, cy = x + bw / 2, y + bh / 2
            x0, y0 = int(round(cx - side / 2)), int(round(cy - side / 2))
        pad = max(0, -x0, -y0, x0 + side - w, y0 + side - h)
        src = cv2.copyMakeBorder(rgb, pad, pad, pad, pad, cv2.BORDER_REPLICATE) if pad else rgb
        crop = src[y0 + pad:y0 + pad + side, x0 + pad:x0 + pad + side]
        return crop, (x0, y0, side, side)

    def _to_tensor(self, crops: list[np.ndarray]) -> torch.Tensor:
        arr = np.stack([cv2.resize(c, (self.size, self.size), interpolation=cv2.INTER_AREA) for c in crops])
        arr = (arr.astype(np.float32) / 255.0 - self.mean) / self.std
        return torch.from_numpy(arr).permute(0, 3, 1, 2).contiguous().to(self.device)

    # ---------- model ----------
    def _classify_with_cam(self, x: torch.Tensor) -> tuple[np.ndarray, np.ndarray]:
        """Calibrated probabilities and Grad-CAM maps (for each crop's predicted class)."""
        acts: dict = {}

        def fwd_hook(_, __, out):
            acts["a"] = out
            out.register_hook(lambda g: acts.__setitem__("g", g))

        handle = self._target.register_forward_hook(fwd_hook)
        try:
            with torch.enable_grad():
                x = x.clone().requires_grad_(False)
                logits = self.model(x)
                pred = logits.argmax(1)
                self.model.zero_grad(set_to_none=True)
                logits.gather(1, pred[:, None]).sum().backward()
        finally:
            handle.remove()
        a, g = acts["a"].detach(), acts["g"].detach()
        cams = torch.relu((g.mean(dim=(2, 3), keepdim=True) * a).sum(1))  # (B, h, w)
        cams = cams / cams.flatten(1).max(1).values.clamp_min(1e-8)[:, None, None]
        probs = torch.softmax(logits.detach() / self.temperature, 1)
        return probs.cpu().numpy(), cams.cpu().numpy()

    # ---------- public ----------
    def analyze(self, rgb: np.ndarray) -> dict:
        t0 = time.perf_counter()
        h, w = rgb.shape[:2]
        cells = detect_nuclei(rgb, self.crop_size) if self.crop_mode == "nucleus" else segment_cells(rgb)
        heatmap = np.zeros((h, w), dtype=np.float32)
        results: list[CellResult] = []

        for start in range(0, len(cells), BATCH):
            batch = cells[start:start + BATCH]
            crops, boxes = zip(*(self._crop(rgb, c) for c in batch), strict=False)
            probs, cams = self._classify_with_cam(self._to_tensor(list(crops)))
            for cell, p, cam, (x0, y0, side, _) in zip(batch, probs, cams, boxes, strict=False):
                results.append(self._cell_result(cell, p))
                # paste the crop's CAM into the full-size heatmap
                cam_full = cv2.resize(cam, (side, side), interpolation=cv2.INTER_LINEAR)
                xa, ya, xb, yb = max(x0, 0), max(y0, 0), min(x0 + side, w), min(y0 + side, h)
                if xb > xa and yb > ya:
                    region = cam_full[ya - y0:yb - y0, xa - x0:xb - x0]
                    heatmap[ya:yb, xa:xb] = np.maximum(heatmap[ya:yb, xa:xb], region)

        summary = self.summarize(results)
        return {"cells": results, **summary, "heatmap": heatmap, "inference_ms": (time.perf_counter() - t0) * 1000}

    def summarize(self, results: list[CellResult]) -> dict:
        """Image-level (or multi-image) verdict from cell results."""
        overall_label, overall_conf = self._aggregate(results)
        if not results:
            return {"overall_label": overall_label, "overall_confidence": overall_conf, "class_probabilities": {},
                    "overall_stage": None, "stage_probabilities": None}
        grade_names = list(results[0].probabilities)
        mean_probs = {c: float(np.mean([r.probabilities[c] for r in results])) for c in grade_names}
        overall_stage, stage_probs = None, None
        if self.is_stage_model:
            stage_probs = {c: float(np.mean([r.stage_probabilities[c] for r in results])) for c in self.classes}
            if overall_label != "inconclusive":
                matching = [r.stage for r in results if r.label == overall_label]
                overall_stage = max(matching, key=STAGE_SCALE.index) if matching else None
        return {
            "overall_label": overall_label,
            "overall_confidence": overall_conf,
            "class_probabilities": mean_probs,
            "overall_stage": overall_stage,
            "stage_probabilities": stage_probs,
        }

    def _cell_result(self, cell: Cell, p: np.ndarray) -> CellResult:
        if not self.is_stage_model:
            top = int(p.argmax())
            conf = float(p[top])
            label = self.classes[top] if conf >= self.threshold else "inconclusive"
            return CellResult(cell, label, conf, {c: float(v) for c, v in zip(self.classes, p, strict=False)})
        stage_probs = {c: float(v) for c, v in zip(self.classes, p, strict=False)}
        grade_probs = {"normal": 0.0, "low_grade": 0.0, "high_grade": 0.0}
        for stage, v in stage_probs.items():
            grade_probs[STAGE_TO_GRADE[stage]] += v
        grade = max(grade_probs, key=grade_probs.get)
        conf = grade_probs[grade]
        # Stage = most likely stage within the chosen grade
        stage = max((s for s in self.classes if STAGE_TO_GRADE[s] == grade), key=stage_probs.get)
        label = grade if conf >= self.threshold else "inconclusive"
        return CellResult(cell, label, conf, grade_probs, stage=stage, stage_probabilities=stage_probs)

    # Whole-image decision for images with many cells. A lone false-positive cell must not turn a normal
    # smear into "high grade", but a real lesion usually shows a cluster of confidently abnormal cells.
    MIN_CELLS_FOR_SHARE_RULE = 5
    CONFIDENT = 0.8           # a cell counts towards an abnormal finding only at >= 80% confidence
    MIN_ABNORMAL_SHARE = 0.12  # ... and the image needs >= 12% such cells (and at least 3)
    MIN_ABNORMAL_CELLS = 3
    MIN_HIGH_GRADE_CELLS = 3   # high grade needs >= 3 cells labelled high grade

    def _aggregate(self, results: list[CellResult]) -> tuple[str, float]:
        if len(results) >= self.MIN_CELLS_FOR_SHARE_RULE:
            return self._aggregate_field(results)
        for grade in SEVERITY:
            confident = [r.confidence for r in results if r.label == grade]
            if confident:
                return grade, max(confident)
        if results and all(r.label == "normal" for r in results):
            return "normal", float(np.mean([r.confidence for r in results]))
        uncertain = [r.confidence for r in results if r.label == "inconclusive"]
        return "inconclusive", float(max(uncertain)) if uncertain else 0.0

    def _aggregate_field(self, results: list[CellResult]) -> tuple[str, float]:
        n = len(results)
        abnormal = [r for r in results if r.label in ("low_grade", "high_grade") and r.confidence >= self.CONFIDENT]
        if len(abnormal) >= max(self.MIN_ABNORMAL_CELLS, self.MIN_ABNORMAL_SHARE * n):
            high = [r.confidence for r in results if r.label == "high_grade"]
            if len(high) >= self.MIN_HIGH_GRADE_CELLS:
                return "high_grade", float(np.mean(sorted(high)[-self.MIN_HIGH_GRADE_CELLS:]))
            return "low_grade", float(np.mean([r.confidence for r in abnormal]))
        normal = [r.confidence for r in results if r.label == "normal"]
        if len(normal) >= n / 2:
            return "normal", float(np.mean(normal))
        uncertain = [r.confidence for r in results if r.label == "inconclusive"]
        return "inconclusive", float(max(uncertain)) if uncertain else 0.0


# ---------- rendering helpers ----------
def render_overlay(rgb: np.ndarray, results: list[CellResult]) -> np.ndarray:
    out = rgb.copy()
    thickness = max(2, int(max(rgb.shape[:2]) / 400))
    for i, r in enumerate(results, 1):
        color = LABEL_COLORS_RGB[r.label]
        cv2.drawContours(out, [r.cell.contour.reshape(-1, 1, 2)], -1, color, thickness)
        x, y, bw, bh = r.cell.bbox
        if len(results) > 1:
            cv2.rectangle(out, (x, y), (x + bw, y + bh), color, max(1, thickness // 2))
            cv2.putText(out, str(i), (x + 3, y + 18), cv2.FONT_HERSHEY_SIMPLEX, 0.6, color, 2)
    return out


def render_heatmap(rgb: np.ndarray, heatmap: np.ndarray, max_alpha: float = 0.6) -> np.ndarray:
    """Blend a JET colour map over the image, weighted by attention so low-attention areas stay clear."""
    colored = cv2.applyColorMap((heatmap * 255).astype(np.uint8), cv2.COLORMAP_JET)
    colored = cv2.cvtColor(colored, cv2.COLOR_BGR2RGB).astype(np.float32)
    alpha = (np.clip(heatmap, 0, 1) * max_alpha)[..., None]
    return (rgb.astype(np.float32) * (1 - alpha) + colored * alpha).astype(np.uint8)


def visualization_payload(rgb: np.ndarray, results: list[CellResult], model_version: str,
                          microns_per_pixel: float | None, grid: int = 128) -> dict:
    """Data for the pseudo-3D viewer: darkness grid (stain density) + simplified cell contours."""
    h, w = rgb.shape[:2]
    gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
    gray = cv2.GaussianBlur(gray, (0, 0), sigmaX=max(1.0, max(h, w) / 300))
    rows = grid if h >= w else max(16, round(grid * h / w))
    cols = grid if w >= h else max(16, round(grid * w / h))
    small = cv2.resize(gray, (cols, rows), interpolation=cv2.INTER_AREA).astype(np.float32)
    lo, hi = float(small.min()), float(small.max())
    elevation = 1.0 - (small - lo) / (hi - lo if hi > lo else 1.0)  # darker (nuclei) = higher
    cells = []
    for i, r in enumerate(results, 1):
        eps = 0.01 * cv2.arcLength(r.cell.contour.reshape(-1, 1, 2), True)
        poly = cv2.approxPolyDP(r.cell.contour.reshape(-1, 1, 2), eps, True).reshape(-1, 2)
        cells.append({
            "id": i,
            "label": r.label,
            "stage": r.stage,
            "stage_probabilities": {k: round(v, 4) for k, v in r.stage_probabilities.items()} if r.stage_probabilities else None,
            "confidence": round(r.confidence, 4),
            "probabilities": {k: round(v, 4) for k, v in r.probabilities.items()},
            "bbox": [int(v) for v in r.cell.bbox],
            "contour": poly.astype(int).tolist(),
        })
    return {
        "image": {"width": w, "height": h, "microns_per_pixel": microns_per_pixel},
        "intensity_grid": {"rows": rows, "cols": cols,
                           "values": np.round(elevation, 3).tolist()},
        "cells": cells,
        "model_version": model_version,
        "note": "Pseudo-3D rendering derived from 2D stain intensity; not a measured 3D reconstruction.",
    }
