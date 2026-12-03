"""Slide-level check of the trained stage model on whole-slide scans with a known diagnosis.

The team-Drive scans (ASCH_01..04, ASCUS_01..06) have no cell labels, only a slide diagnosis in the
file name. After tiling them (tile_wsi.py), this script runs the model on every tile and summarises,
per slide, the share of cells in each Bethesda stage. A useful model should find relatively more
high-grade cells (ASC-H/HSIL/SCC) on ASC-H slides than on ASC-US slides.

Usage (repo root, after training):
    python ml/wsi/evaluate_slides.py --tiles ml/data/tiles --model ml/models/efficientnet_b0-v2.0.0.pt

Caveats to state in a report: 10 slides is a very small sample; slide labels are weak (a slide
diagnosis does not mean every cell is abnormal); the scans may come from patients whose patches
are also in RIVA, so this is not a fully independent test.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
from PIL import Image  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
from app.ai_constants import STAGE_SCALE  # noqa: E402

HIGH = {"ASCH", "HSIL", "SCC"}
ABNORMAL = {"ASCUS", "LSIL", "ASCH", "HSIL", "SCC"}
TILE_RE = re.compile(r"^(?P<slide>.+)_(?P<n>\d+)$")


def summarise(cell_stages: list[str]) -> dict:
    counts = Counter(cell_stages)
    n = max(1, len(cell_stages))
    return {
        "cells": len(cell_stages),
        "stage_counts": {s: counts.get(s, 0) for s in STAGE_SCALE},
        "abnormal_fraction": round(sum(counts[s] for s in ABNORMAL) / n, 4),
        "high_grade_fraction": round(sum(counts[s] for s in HIGH) / n, 4),
    }


def evaluate(tiles: Path, engine, out: Path) -> dict:
    groups = defaultdict(list)
    for p in sorted(tiles.glob("*.png")):
        m = TILE_RE.match(p.stem)
        if m:
            groups[m.group("slide")].append(p)
    if not groups:
        raise SystemExit(f"No <slide>_<n>.png tiles in {tiles}. Run tile_wsi.py first.")

    per_slide = {}
    for slide, paths in groups.items():
        stages = []
        for p in paths:
            with Image.open(p) as im:
                res = engine.analyze(np.array(im.convert("RGB")))
            # only confidently classified cells count
            stages += [c.stage or c.label for c in res["cells"] if c.label != "inconclusive"]
        diagnosis = slide.split("_")[0].upper()
        per_slide[slide] = {"diagnosis": diagnosis, "tiles": len(paths), **summarise(stages)}
        print(f"{slide:12s} {diagnosis:6s} tiles={len(paths):3d} cells={per_slide[slide]['cells']:5d} "
              f"abnormal={per_slide[slide]['abnormal_fraction']:.1%} high-grade={per_slide[slide]['high_grade_fraction']:.1%}")

    by_dx = defaultdict(list)
    for s in per_slide.values():
        by_dx[s["diagnosis"]].append(s["high_grade_fraction"])
    group_summary = {dx: {"slides": len(v), "mean_high_grade_fraction": round(float(np.mean(v)), 4)}
                     for dx, v in by_dx.items()}
    result = {"per_slide": per_slide, "by_diagnosis": group_summary,
              "model": f"{engine.name} v{engine.version}",
              "note": "Weak slide-level labels, 10 slides, possibly overlapping with RIVA patients: exploratory only."}
    out.mkdir(parents=True, exist_ok=True)
    (out / "slide_evaluation.json").write_text(json.dumps(result, indent=2))

    names = sorted(per_slide, key=lambda k: (per_slide[k]["diagnosis"], k))
    fig, ax = plt.subplots(figsize=(max(6, len(names) * 0.7), 4))
    bottom = np.zeros(len(names))
    colors = {"NILM": "#009E73", "ASCUS": "#B8A600", "LSIL": "#E69F00", "ASCH": "#E07000", "HSIL": "#C8102E",
              "SCC": "#7A0F3E"}
    for stage in STAGE_SCALE:
        frac = np.array([per_slide[n]["stage_counts"][stage] / max(1, per_slide[n]["cells"]) for n in names])
        ax.bar(names, frac, bottom=bottom, label=stage, color=colors[stage])
        bottom += frac
    ax.set_ylabel("Share of confidently classified cells")
    ax.set_title("Predicted Bethesda stage mix per whole slide")
    ax.legend(fontsize=7, ncol=6, loc="upper center", bbox_to_anchor=(0.5, -0.18))
    plt.xticks(rotation=45, ha="right")
    fig.tight_layout()
    fig.savefig(out / "slide_stage_mix.png", dpi=150)
    plt.close(fig)
    print("\nMean high-grade share by slide diagnosis:", {k: v["mean_high_grade_fraction"] for k, v in group_summary.items()})
    return result


def main(argv=None) -> dict:
    ap = argparse.ArgumentParser()
    ap.add_argument("--tiles", default="ml/data/tiles")
    ap.add_argument("--model", required=True)
    ap.add_argument("--out", default="ml/reports_riva")
    args = ap.parse_args(argv)
    from app.ai.engine import InferenceEngine

    return evaluate(Path(args.tiles), InferenceEngine(args.model), Path(args.out))


if __name__ == "__main__":
    main()
