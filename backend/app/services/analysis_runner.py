"""Runs a model analysis in the background and stores every artefact."""

from __future__ import annotations

import json
import logging
from datetime import datetime, timezone

import numpy as np
from PIL import Image as PILImage

from app.core.config import settings
from app.database import SessionLocal
from app.models import (
    Analysis,
    AnalysisResult,
    AnalysisStatus,
    AuditEvent,
    Detection,
    FindingLabel,
    ModelRun,
)
from app.services import model_service
from app.services.storage import resolve_stored, upload_root

logger = logging.getLogger(__name__)


def _save_png(arr: np.ndarray, relative: str) -> str:
    path = upload_root() / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    PILImage.fromarray(arr).save(path, format="PNG", optimize=True)
    return relative


def run_analysis(analysis_id: int, user_id: int | None = None) -> None:
    from app.ai.engine import render_heatmap, render_overlay, visualization_payload

    with SessionLocal() as db:
        analysis = db.get(Analysis, analysis_id)
        if analysis is None:
            return
        try:
            engine = model_service.get_engine()
            images = sorted(analysis.images, key=lambda i: i.id)

            # Replace any previous run's artefacts
            for d in list(analysis.detections):
                db.delete(d)
            if analysis.result:
                db.delete(analysis.result)
            db.flush()

            all_cells, fields, inference_ms = [], [], 0.0
            for image in images:
                with PILImage.open(resolve_stored(image.stored_path)) as img:
                    rgb = np.array(img.convert("RGB"))
                out = engine.analyze(rgb)
                cells = out["cells"]
                inference_ms += out["inference_ms"]
                all_cells += cells

                derived = f"{analysis.id}/derived/{image.id}"
                # Browser-friendly preview (TIFF can't be shown in browsers); also the 3D texture.
                preview = PILImage.fromarray(rgb)
                preview.thumbnail((2048, 2048))
                _save_png(np.array(preview), f"{derived}/preview.png")
                overlay = _save_png(render_overlay(rgb, cells), f"{derived}/overlay.png")
                heatmap = _save_png(render_heatmap(rgb, out["heatmap"]), f"{derived}/heatmap.png")
                vis_rel = f"{derived}/visualization.json"
                vis = visualization_payload(rgb, cells, f"{engine.name} v{engine.version}", settings.MICRONS_PER_PIXEL)
                (upload_root() / vis_rel).write_text(json.dumps(vis))

                abnormal = sum(r.label in ("low_grade", "high_grade") for r in cells)
                fields.append({
                    "image_id": image.id, "filename": image.original_filename,
                    "overall_label": out["overall_label"], "overall_confidence": out["overall_confidence"],
                    "overall_stage": out.get("overall_stage"),
                    "cells": len(cells), "abnormal_cells": abnormal,
                    "high_grade_cells": sum(r.label == "high_grade" for r in cells),
                    "overlay_path": overlay, "heatmap_path": heatmap, "visualization_path": vis_rel,
                })
                for r in cells:
                    x, y, w, h = r.cell.bbox
                    db.add(Detection(analysis_id=analysis.id, image_id=image.id, label=FindingLabel(r.label),
                                     confidence=r.confidence, bbox_x=x, bbox_y=y, bbox_w=w, bbox_h=h, stage=r.stage,
                                     contour=r.cell.contour[:: max(1, len(r.cell.contour) // 200)].tolist()))

            # One diagnosis across every image (fields of the same slide); the image with the most
            # severe finding is shown first and feeds the overlay, heatmap and 3D view by default.
            summary = engine.summarize(all_cells)
            key = max(fields, key=lambda f: (f["high_grade_cells"], f["abnormal_cells"] / max(f["cells"], 1)))
            db.add(AnalysisResult(
                analysis_id=analysis.id,
                overall_label=FindingLabel(summary["overall_label"]),
                overall_confidence=summary["overall_confidence"],
                class_probabilities=summary["class_probabilities"],
                overall_stage=summary.get("overall_stage"), stage_probabilities=summary.get("stage_probabilities"),
                heatmap_path=key["heatmap_path"], overlay_path=key["overlay_path"],
                visualization_path=key["visualization_path"], fields=fields,
            ))
            out = {**summary, "inference_ms": inference_ms}
            cells = all_cells
            db.add(ModelRun(analysis_id=analysis.id, model_name=engine.name, model_version=engine.version,
                            model_sha256=engine.sha256, inference_ms=round(out["inference_ms"], 1),
                            started_at=datetime.now(timezone.utc)))
            analysis.status = AnalysisStatus.COMPLETED
            analysis.error_message = None
            db.add(AuditEvent(user_id=user_id, action="analysis_completed", entity_type="analysis",
                              entity_id=str(analysis.id),
                              details={"label": out["overall_label"], "stage": out.get("overall_stage"),
                                       "cells": len(cells), "images": len(images),
                                       "model": f"{engine.name} v{engine.version}"}))
            db.commit()
        except Exception as exc:  # store the failure so the UI can show it
            logger.exception("Analysis %s failed", analysis_id)
            db.rollback()
            analysis = db.get(Analysis, analysis_id)
            analysis.status = AnalysisStatus.FAILED
            message = getattr(exc, "message", None) or str(exc) or exc.__class__.__name__
            analysis.error_message = message[:1000]
            db.add(AuditEvent(user_id=user_id, action="analysis_failed", entity_type="analysis",
                              entity_id=str(analysis_id), details={"error": message[:500]}))
            db.commit()
