# ML pipelines

| Pipeline | Notebook / command |
|---|---|
| Bethesda lesion stage (RIVA) | `ml/colab_riva_stage.ipynb` or `ml/riva/prepare_riva.py` → `prepare_data.py` → `train.py` with `configs/riva_stage.yaml` |
| Grade (Herlev) | `ml/colab_train.ipynb` with `configs/train.yaml` (below) |
| Risk + future risk | `python ml/risk/train_risk.py` (dataset included, runs on a laptop in ~1 min) |
| Whole-slide tiling | `python ml/wsi/tile_wsi.py --slide <file.svs or .zip>` |

## Grade classifier (Herlev)

Classifies single Pap-smear cells as `normal`, `low_grade` or `high_grade` with a calibrated
confidence. The backend uses the saved checkpoint for per-cell classification and Grad-CAM heatmaps.

## Quick start (Google Colab, recommended: free GPU)

Open `ml/colab_train.ipynb` in Colab (**Runtime → Change runtime type → T4 GPU**) and run the cells
top to bottom. It installs dependencies, takes the dataset zip you upload, trains, evaluates, and
gives you the model file to download.

## Local commands (run from the repository root)

```bash
pip install -r ml/requirements.txt
python ml/prepare_data.py --config ml/configs/train.yaml   # scan + leakage-safe splits
python ml/baseline.py     --config ml/configs/train.yaml   # classical baseline for comparison
python ml/train.py        --config ml/configs/train.yaml   # train + calibrate + test evaluation
python -m pytest ml/tests                                  # pipeline tests (synthetic data)
```

`train.py` prints the `MODEL_PATH` and `MODEL_SHA256` lines to paste into `backend/.env`.

## What each step does

| Step | Details |
|---|---|
| Splits | 70/15/15, stratified by class, **grouped by source image** (`StratifiedGroupKFold`) so crops of one image never sit in two splits; leakage is asserted. Seeded and written to `ml/data/splits/*.csv` with a SHA-256 of the file list. |
| Model | ImageNet-pretrained EfficientNet-B0 (configurable: ResNet-50, MobileNetV3-Small), new 3-class head |
| Training | AdamW, cosine LR, class-weighted cross-entropy (handles imbalance), label smoothing, flips/rotation/colour jitter/blur, mixed precision, early stopping on validation macro-F1 |
| Calibration | Temperature scaling fitted on the validation set; ECE reported before and after |
| Evaluation | Held-out test set, used once: accuracy, per-class precision / recall (sensitivity) / specificity / F1, ROC-AUC, PR-AUC, Cohen's κ, quadratic κ, confusion matrix, abnormal-vs-normal sensitivity, specificity, false negatives |
| Baseline | Hand-crafted colour, nucleus-area, shape and sharpness features + logistic regression |
| Outputs | `ml/models/<arch>-v<version>.pt` (+ `.json` metadata with SHA-256), `ml/reports/metrics.json`, `baseline_metrics.json`, `training_history.csv`, confusion matrix / ROC / reliability plots, `failure_cases/` (20 most confident mistakes) |

## Reading the results honestly
- **Don't report accuracy alone.** For screening, the key numbers are **abnormal sensitivity** (missed
  abnormal cells = false negatives) and **specificity** (false alarms). Both are in `metrics.json`.
- Compare against `baseline_metrics.json`; the deep model should clearly beat it.
- Look at `failure_cases/` and discuss them in your report.
- Results on Herlev do not demonstrate clinical performance (see `data/README.md` limitations and `docs/MODEL_CARD.md`).

## Using the model in the app
Copy `ml/models/<name>.pt` into `ml/models/` on the machine running the backend (it is git-ignored),
then in `backend/.env`:

```
MODEL_PATH=../ml/models/efficientnet_b0-v1.0.0.pt
MODEL_SHA256=<sha256 printed by train.py>
```
Restart the backend; `GET /ready` should show `"model": "loaded"`.
