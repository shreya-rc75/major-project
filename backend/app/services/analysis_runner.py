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
            image = analysis.images[-1]
            with PILImage.open(resolve_stored(image.stored_path)) as img:
                rgb = np.array(img.convert("RGB"))

            out = engine.analyze(rgb)
            cells = out["cells"]

            # Replace any previous run's artefacts
            for d in list(analysis.detections):
                db.delete(d)
            if analysis.result:
                db.delete(analysis.result)
            db.flush()

            derived = f"{analysis.id}/derived"
            # Browser-friendly preview (TIFF can't be shown in browsers); also the 3D texture.
            preview = PILImage.fromarray(rgb)
            preview.thumbnail((2048, 2048))
            _save_png(np.array(preview), f"{derived}/preview.png")
            overlay = _save_png(render_overlay(rgb, cells), f"{derived}/overlay.png")
            heatmap = _save_png(render_heatmap(rgb, out["heatmap"]), f"{derived}/heatmap.png")
            vis_rel = f"{derived}/visualization.json"
            vis = visualization_payload(rgb, cells, f"{engine.name} v{engine.version}", settings.MICRONS_PER_PIXEL)
            (upload_root() / vis_rel).write_text(json.dumps(vis))

            for r in cells:
                x, y, w, h = r.cell.bbox
                db.add(Detection(analysis_id=analysis.id, label=FindingLabel(r.label), confidence=r.confidence,
                                 bbox_x=x, bbox_y=y, bbox_w=w, bbox_h=h, stage=r.stage,
                                 contour=r.cell.contour[:: max(1, len(r.cell.contour) // 200)].tolist()))
            db.add(AnalysisResult(
                analysis_id=analysis.id,
                overall_label=FindingLabel(out["overall_label"]),
                overall_confidence=out["overall_confidence"],
                class_probabilities=out["class_probabilities"],
                overall_stage=out.get("overall_stage"), stage_probabilities=out.get("stage_probabilities"),
                heatmap_path=heatmap, overlay_path=overlay, visualization_path=vis_rel,
            ))
            db.add(ModelRun(analysis_id=analysis.id, model_name=engine.name, model_version=engine.version,
                            model_sha256=engine.sha256, inference_ms=round(out["inference_ms"], 1),
                            started_at=datetime.now(timezone.utc)))
            analysis.status = AnalysisStatus.COMPLETED
            analysis.error_message = None
            db.add(AuditEvent(user_id=user_id, action="analysis_completed", entity_type="analysis",
                              entity_id=str(analysis.id),
                              details={"label": out["overall_label"], "stage": out.get("overall_stage"),
                                       "cells": len(cells),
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
