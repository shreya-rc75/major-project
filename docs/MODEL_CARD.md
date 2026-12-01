# Model cards: CerviNexa

CerviNexa: an integrated cervical cancer stage detection and future risk prediction system.

This file covers three models: the **Bethesda lesion-stage** classifier (RIVA), the original
**grade** classifier (Herlev), and the **risk / future-risk** model (UCI risk factors).

# 1. Image models (cell classifiers)

> Fill in the **Results** section from `ml/reports/metrics.json` and `baseline_metrics.json` after
> training. Do not report numbers that were not produced by `ml/train.py` on the held-out test set.

## Model details
| | |
|---|---|
| Name / version | `efficientnet_b0-v1.0.0` (name and version are stored in the checkpoint and shown in the UI and PDF) |
| Architecture | EfficientNet-B0, ImageNet-pretrained, new 3-class head (ResNet-50 and MobileNetV3-Small configurable) |
| Input | 224×224 RGB single-cell crop, ImageNet normalisation |
| Output | Temperature-scaled probabilities for `normal`, `low_grade`, `high_grade` |
| Training code | `ml/train.py` with `ml/configs/train.yaml` (seed 42) |
| Integrity | SHA-256 of the checkpoint is recorded in `ml/models/<name>.json`; the backend refuses a model whose hash does not match `MODEL_SHA256` |
| Developers | CerviNexa B.Tech project team, New Horizon College of Engineering |

## Intended use
- **Primary use:** research and education; demonstrating an AI-assisted review workflow.
- **Users:** students, researchers, and clinicians evaluating the prototype.
- **Out of scope:** diagnosis, treatment decisions, screening programmes, any use without expert review,
  liquid-based cytology or whole-slide images (not represented in training data), cancer staging.

## System behaviour
1. **Segmentation:** images up to 512 px on the longest side are treated as one cell; larger fields are
   segmented with Otsu thresholding, morphology and distance-transform watershed (OpenCV).
2. **Per-cell classification:** each padded square crop is classified; probabilities are divided by the
   learned temperature before softmax.
3. **Uncertainty:** a cell whose top probability is below `uncertainty_threshold` (0.6) is `inconclusive`.
4. **Image-level finding (severity first):** `high_grade` if any confident high-grade cell, else
   `low_grade` if any confident low-grade cell, else `normal` only if *every* cell is confidently
   normal, otherwise `inconclusive`. This deliberately prefers sending images for review over
   missing an abnormal cell.
5. **Explainability:** Grad-CAM on the last convolutional block, pasted back into image coordinates.

## Training data
Herlev Pap-smear database (2005): 917 single-cell images, 7 expert classes mapped to 3 grades (see
`ml/data/README.md`). Splits 70/15/15, stratified and grouped, with a leakage assertion. The class
balance is roughly 26 % normal and 74 % abnormal, which is not representative of screening populations.

## Evaluation
Metrics are computed once on the held-out test split by `ml/train.py`:
accuracy, macro and weighted F1, per-class precision / recall (sensitivity) / specificity / F1,
one-vs-rest ROC-AUC and PR-AUC, Cohen's κ and quadratic-weighted κ, expected calibration error (before
and after temperature scaling), confusion matrix, and the screening view **abnormal vs normal**:
sensitivity, specificity, false negatives and false positives.

### Results (fill in after training)
| Metric | Classical baseline | EfficientNet-B0 |
|---|---|---|
| Accuracy | | |
| Macro F1 | | |
| Macro ROC-AUC | | |
| Cohen's κ | | |
| Abnormal sensitivity | | |
| Abnormal specificity | | |
| False negatives (abnormal → normal) | | |
| ECE (after calibration) | | |

Attach `ml/reports/test_confusion_matrix.png`, `test_roc.png`, `test_reliability.png` and discuss the
images in `ml/reports/failure_cases/`.

## Ethical considerations and limitations
- **False negatives are the most harmful error** in screening; report them explicitly, not just accuracy.
- Small, single-centre dataset; no patient-level identifiers, so cells from one patient may fall in
  both train and test sets; this may inflate results.
- Domain shift: stains, microscopes, cameras and preparation methods differ between labs.
- Inter-observer variability: the ground truth is itself a human judgement; no inter-rater agreement
  data is available for Herlev.
- Bias analysis by patient demographics is impossible: the dataset has no demographic metadata.
  This must be stated as a limitation.
- Before any clinical use: ethics approval, informed consent for data use, external multi-site
  validation, prospective evaluation and regulatory review would all be required.

## Recommendations
Always show confidence and the inconclusive state; keep a human in the loop; monitor the share of
inconclusive results and of clinician rejections after any model update; retrain and re-evaluate with
the same splits and seed before replacing a model, and record the new version and checksum.


## Bundled cell-stage model (installed by default)

`ml/models/model.pt` ships with the repo so analyses work straight after `git pull`. It was trained on CPU
with `ml/demo/train_cell_model.py` (full report: `ml/reports/cell_model_metrics.json`).

| | |
|---|---|
| Name / version | `cervinexa-cell-stage` v1.1.0, ResNet-18 trained from scratch, 22 MB (fp16) |
| Classes | NILM, LSIL, HSIL (three of the six Bethesda stages; the dashboard shows the full scale) |
| Training data | SIPaKMeD (Plissiti et al., ICIP 2018): 4,049 expert-labelled single Pap cells, plus 115 real RIVA nucleus crops |
| Label mapping | Superficial-intermediate, parabasal, metaplastic → NILM; koilocytotic → LSIL; dyskeratotic → HSIL; RIVA ASC-H/HSIL/carcinoma → HSIL |
| Input | 160 px window around each detected nucleus, resized to 128 px; temperature-scaled (T from validation) |
| Training windows | Centred cell crops **plus the off-centre windows the app's nucleus detector actually cuts** from multi-cell images (v1.1); v1.0 saw only centred crops and flagged ~35% of cells in normal images as abnormal |
| Test set (SIPaKMeD's own held-out split, 500 cells) | accuracy **89.6%**, macro-F1 0.883, abnormal-vs-normal sensitivity **96.5%**, specificity 87.0%, calibration error (ECE) 0.019 |
| Per class (sensitivity / precision) | NILM 0.87 / 0.97 · LSIL 0.89 / 0.77 · HSIL 0.98 / 0.84 |
| Whole-image check (held-out cells, 6 images each) | all-normal images: 12.9% of cells called abnormal (v1.0: ~35%); images with 83% abnormal cells: 74.3% called abnormal |
| Image verdict | With 5+ cells, an image is abnormal only if ≥12% of cells (and ≥3) are abnormal at ≥80% confidence; high grade needs ≥3 high-grade cells. On 3 normal images → all normal; on all 9 doctor-labelled abnormal RIVA images → all abnormal (6 high grade, 3 low grade). Thresholds were set on these few images, so they need wider validation |

Limitations: the dyskeratotic → HSIL mapping is an approximation (dyskeratosis occurs in both low- and
high-grade lesions); SIPaKMeD cells are tight single-cell crops, while the app classifies windows around
nuclei in whole images, so accuracy on real slides is expected to be lower than the test figure; ASC-US,
ASC-H and SCC are not separate outputs. The six-stage RIVA model below replaces it once trained.

## Future stage prediction

Answers "where is this lesion likely to be in 1, 3, 5 and 10 years if it is not treated?".
Code: `backend/app/ai/progression.py`; fitting script: `ml/progression/fit_progression.py`
(output `backend/app/ai/progression_model.json`).

| | |
|---|---|
| Method | 4-state yearly Markov model: NILM → LSIL → HSIL → SCC, with regression back to lower stages; SCC does not regress |
| Calibration | Fitted exactly to the untreated outcomes in Östör AG, *Natural history of cervical intraepithelial neoplasia: a critical review*, Int J Gynecol Pathol 1993;12:186-192 (CIN1: 57% regress, ~31% persist, ~11% high grade, 1% invasive; CIN2/3 averaged), treated as 5-year outcomes |
| Fitted yearly rates | LSIL: 17.9% regress, 4.5% → HSIL, 0.08% → SCC. HSIL: 7.0% → NILM, 3.0% → LSIL, 2.3% → SCC. NILM: 2%/0.2% new LSIL/HSIL |
| Start state | Image result: NILM, LSIL, HSIL, SCC as detected; ASC-US starts as 60% NILM / 32% LSIL / 8% HSIL and ASC-H as 35% / 25% / 40% (typical CIN2+ yield of these categories) |
| Risk adjustment | Worsening transitions × (patient risk ÷ 6.4% base rate of the risk model), clamped to 0.5-3× |
| Example | HSIL, average risk: 9% cancer at 5 years, 14% at 10 years. LSIL, average risk: 12% HSIL-or-worse at 5 years |

Limitations: the outcome data are decades old, come from mixed CIN cohorts with varying follow-up, and
predate HPV genotyping; the model is not validated on longitudinal patient data; the risk multiplier
borrows the risk-factor model's scale. It describes untreated natural history to support follow-up
decisions; it is not a prognosis for a treated patient.

## Bethesda lesion-stage model (RIVA)

| | |
|---|---|
| Name / version | `efficientnet_b0-v2.0.0` (config `ml/configs/riva_stage.yaml`) |
| Classes | NILM (incl. inflammatory and endocervical cells), ASC-US, LSIL, ASC-H, HSIL, SCC |
| Input | 160×160 px crop centred on a nucleus (40×), resized to 224×224 |
| Training data | RIVA (Pérez Bianchi et al., *Scientific Data* 2025): 959 images, 115 patients, 26,158 annotations of 15,949 cells by up to four cytopathologists |
| Label consensus | Annotations within 12 px are merged into one cell; label = majority vote, ties go to the more severe category; mean annotator agreement is reported |
| Splits | Grouped by slide (= patient): no patient's cells appear in more than one split |
| Imbalance | ASC-US (356) and ASC-H (416) are rare; class-weighted loss is used and per-class sensitivity must be reported |
| Inference | Nuclei found by a multi-scale difference-of-Gaussians blob detector on a hematoxylin × darkness map, with non-maximum suppression; a 160 px crop around each is classified |
| Detector check on real data | On 5 real RIVA images (9 patches published in the RIVA GitHub repo, not part of the released set) with 115 doctor-marked nuclei: **92% of marked nuclei found within 25 px** (the first, threshold-based detector found only 45%). The parameters were tuned on these same images, so treat 92% as optimistic; doctors mark a selection of cells, so extra detections are expected |
| Annotation format check | The parser was verified against RIVA's real CSV annotations (percent coordinates, 4 annotators, labels incl. `CA` = carcinoma and "Sin lesion"), giving 89.5% mean annotator agreement after merging |

Report from `ml/reports_riva/metrics.json`: per-class sensitivity and specificity, quadratic-weighted κ (the
classes are ordered), abnormal-vs-NILM false negatives, calibration. Limitations: one hospital, one scanner,
conventional smears only; ASC-US/ASC-H are diagnostically ambiguous categories with low inter-observer
agreement; results on whole-slide tiles from other labs are untested.

# 2. Risk and future-risk model

| | |
|---|---|
| Name / version | `nextcervical-risk-additive-gbm` v1.0.0 (`backend/app/ai/risk_model.json`) |
| Data | UCI "Cervical cancer (Risk Factors)", 858 patients from Hospital Universitario de Caracas, 55 positive biopsies (6.4%) |
| Target | Positive biopsy |
| Inputs | Age, sexual partners, age at first intercourse, pregnancies, smoking (ever, years, packs/year), hormonal contraceptives (+years), IUD (+years), STI history (+count), previous HPV, previous CIN |
| Excluded on purpose | Hinselmann, Schiller, cytology (screening test results: they would leak the outcome), overall diagnosis columns, STI time columns (92% missing) |
| Model | Additive gradient boosting (one-split trees), so log-odds = base + Σ effect(factor). Each effect is exactly that factor's SHAP value |
| Constraints | Risk cannot fall with more smoking, contraceptive years, STIs, partners, pregnancies or earlier first intercourse; age and IUD are unconstrained |
| Missing inputs | Population median used; the result lists which inputs were assumed |
| Future risk | The same patient re-scored at +5 and +10 years, with age and current exposures (smoking, contraceptives, IUD) accumulated. A **model-based "if nothing changes" projection**, not a longitudinal prediction: the data are cross-sectional |

### Validation (5×5 repeated stratified CV, out-of-fold, bootstrap 95% CI)
| Model | ROC-AUC | PR-AUC | Brier |
|---|---|---|---|
| Logistic regression | 0.585 (0.48–0.68) | 0.118 | 0.0604 |
| Gradient boosting depth 3 | 0.668 (0.60–0.73) | 0.126 | 0.0601 |
| **Deployed additive, monotonic** | **0.623 (0.55–0.69)** | 0.097 | 0.0601 |

Operating points (deployed): threshold 5% ("moderate") gives sensitivity 0.71, specificity 0.48, 53% of patients
flagged; threshold 15% ("high") gives sensitivity 0.07, specificity 0.96. Calibration by quintile: predicted 3.0–12.7%
vs observed 2.3–11.1%. Plots: `ml/risk/reports/`.

### Limitations
- **Weak predictor**: risk factors alone separate positive from negative biopsies only modestly.
- **HPV is not learned**: only 18 patients have a recorded HPV diagnosis, so the model gives it no weight, even
  though HPV causes almost all cervical cancers. The app shows an explicit warning for HPV-positive patients.
- Single centre (Venezuela), self-reported answers with many "prefer not to say" values, 2017 data.
- The age effect (bump around 20–22, step up after 45) reflects this sample; HPV prevalence does peak in the
  early twenties, but the shape is uncertain.
- Never use it to skip or delay screening; it is a conversation and triage aid only.
