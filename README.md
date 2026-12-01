# CerviNexa

**An integrated cervical cancer stage detection and future risk prediction system.**

CerviNexa is a web application that helps clinicians detect abnormal cervical cells more precisely.
A cytology team manages patients, uploads Pap-smear microscopy images (or tiles cut from whole-slide
scans) and gets an **AI-assisted second look**:

- **Lesion stage prediction**: each nucleus is found and classified on the Bethesda scale
  NILM → ASC-US → LSIL → ASC-H → HSIL → SCC (model trained on the RIVA dataset), with Grad-CAM heatmaps.
- **Risk and future-risk prediction**: an explainable model estimates a patient's current risk from clinical
  risk factors, projects it 5 and 10 years ahead, and shows which factors drive it (SHAP values).
- **3D visualization of abnormal cells**: a pseudo-3D view coloured by stage, with "abnormal cells only"
  and "focus selected cell" modes, synchronised with the 2D view and cell table.

Findings appear on the image, in 3D and in a PDF report, and **every finding must be reviewed by a clinician**.

> **Medical disclaimer.** CerviNexa is a final-year B.Tech research and education project. It is
> **not** a medical device, has **not** been clinically validated, and must not be used to diagnose or
> treat patients. AI output is labelled "AI-assisted finding — requires clinician review" everywhere.
> "Lesion stage" means the **Bethesda cytology category** of cells, not cancer **stage** (FIGO staging is a
> clinical process that cannot be determined from a Pap-smear image). The risk score is a statistical
> estimate from a small public dataset and does not replace HPV testing or guidelines.

## Contents
[Intended users](#intended-users-and-limitations) · [Architecture](#architecture) · [Quick start](#quick-start-local-development) ·
[Docker](#docker) · [Configuration](#environment-variables) · [Models](#machine-learning-models) ·
[3D view](#3d-visualization) · [API](#api) · [Tests](#tests) · [Security](#security-and-privacy) · [Limitations](#known-limitations)

## Intended users and limitations

| Role | What they do in CerviNexa |
|---|---|
| Technician | Registers patients and specimens, uploads images, runs analyses |
| Clinician (cytopathologist) | Reviews AI findings: confirm, reject, correct, or flag for follow-up |
| Administrator | Everything above, plus user accounts and deleting analyses |
| Viewer | Read-only access (e.g. a supervisor or examiner) |

Clinical limitations: trained on public research datasets (Herlev; optionally SIPaKMeD) from single
laboratories, small and enriched for abnormal cells; no external clinical validation; no
regulatory approval; performance on other labs' staining, scanners or liquid-based cytology is unknown.
Use the AI output only as a prompt for expert review.

## Architecture

```mermaid
flowchart LR
  U[Browser<br/>React + three.js] -- HTTPS /api --> N[nginx<br/>static files + reverse proxy]
  N --> B[FastAPI backend]
  B --> DB[(PostgreSQL / SQLite<br/>users, patients, analyses,<br/>results, reviews, audit log)]
  B --> FS[(Private upload storage<br/>images, overlays, heatmaps,<br/>3D data, PDF reports)]
  B --> M[Inference engine<br/>OpenCV segmentation +<br/>PyTorch classifier + Grad-CAM]
  T[ml/ training pipeline<br/>Colab GPU] -- versioned .pt + SHA-256 --> M
```

**Clinical workflow:** sign in (password + optional TOTP 2FA) → find or register patient →
specimen details → upload image (type, size and quality checks) → run analysis (background job) →
AI findings with confidence and uncertainty → 2D/3D visualization → clinician review →
PDF report → audit history.

| Folder | Contents |
|---|---|
| `src/` | React 19 frontend (Vite), pages in `src/pages`, 3D viewer in `src/components/Visualizations` |
| `backend/` | FastAPI app (`app/`), Alembic migrations, tests |
| `ml/` | Dataset preparation, training, evaluation, Colab notebook, dataset card |
| `docs/` | Model card, API guide |
| `deploy/` | nginx config used by the frontend container |
| `e2e/` | Browser end-to-end workflow test |

## Fastest way to see it: run everything on Google Colab

[**CerviNexa_Colab_Demo.ipynb**](https://colab.research.google.com/github/shreya-rc75/major-project/blob/foundation/config-migrations-auth/CerviNexa_Colab_Demo.ipynb)
(open → *Runtime → Change runtime type → T4 GPU* → *Runtime → Run all*). It downloads the team's 10
whole-slide scans (ASC-H ×4, ASC-US ×6) from Drive, cuts them into images, optionally trains the stage model on
RIVA (~40 min), starts the website, imports every slide as a demo patient, runs the AI, and prints a public link.
The link works while the Colab tab stays open.

## Quick start (local development)

Prerequisites: **Python 3.11–3.13**, **Node.js 20+**, Git.

### 1. Backend
```bash
cd backend
python -m venv venv
venv\Scripts\activate              # macOS/Linux: source venv/bin/activate
pip install -r requirements-dev.txt
pip install -r requirements-ml.txt --extra-index-url https://download.pytorch.org/whl/cpu   # to run the AI model
copy .env.example .env             # macOS/Linux: cp .env.example .env
```
Edit `backend/.env`: set `JWT_SECRET` (run `python -c "import secrets; print(secrets.token_hex(32))"`)
and `ADMIN_PASSWORD` (8+ characters, letters and digits). Then:
```bash
alembic upgrade head               # create the database tables
python -m app.seed                 # create the first admin account
uvicorn app.main:app --reload      # API on http://localhost:8000 (docs at /docs)
```

### 2. Frontend (second terminal, repository root)
```bash
npm install
npm run dev                        # http://localhost:5173 (proxies /api to the backend)
```
Sign in with `ADMIN_EMAIL` / `ADMIN_PASSWORD`, then add users under **Users**.

### 3. Model
A trained cell-stage model ships with the repo at `ml/models/model.pt` (NILM / LSIL / HSIL; 90% accuracy,
96.5% abnormal-cell sensitivity on a held-out test set; see [docs/MODEL_CARD.md](docs/MODEL_CARD.md)). The
default `MODEL_PATH` points to it, so restart the backend after `git pull` and `GET /ready` reports
`"model": "loaded"`. To retrain it: `python ml/demo/train_cell_model.py --sipakmed <SIPaKMeD folder>`.
The full six-stage RIVA model is trained on Google Colab with `ml/colab_riva_stage.ipynb`.

## Docker

```bash
cp .env.docker.example .env        # set POSTGRES_PASSWORD, JWT_SECRET, ADMIN_PASSWORD, MODEL_FILE
docker compose up --build
docker compose exec backend python -m app.seed
```
Open http://localhost:8080. Services: `db` (PostgreSQL 16), `backend` (runs `alembic upgrade head`
on start, health-checked), `frontend` (nginx serving the build and proxying `/api`). Uploaded files
and the database persist in Docker volumes; `ml/models` is mounted read-only.
`ENV=production` sets secure cookies: browsers accept them on `localhost`, but for access from other
machines put the stack behind HTTPS (e.g. Caddy or a cloud load balancer).

## Environment variables

Backend (`backend/.env`, documented in [`backend/.env.example`](backend/.env.example)):

| Variable | Default | Purpose |
|---|---|---|
| `JWT_SECRET` | **required** | Token signing secret (≥32 chars); the app refuses to start without it |
| `DATABASE_URL` | `sqlite:///./nextcervical_dev.db` | SQLAlchemy URL; PostgreSQL in Docker |
| `ENV` | `development` | `production` disables `/docs`, enables secure cookies and HSTS |
| `ACCESS_TOKEN_MINUTES` / `REFRESH_TOKEN_DAYS` | 15 / 7 | Session lifetimes |
| `LOGIN_RATE_LIMIT` | `5/minute` | Login / 2FA / reset attempts per IP |
| `CORS_ORIGINS` | localhost:5173 | Comma-separated allowed origins |
| `UPLOAD_DIR` | `./var/uploads` | Private storage, never served statically |
| `MAX_UPLOAD_MB` | 20 | Upload size limit |
| `MODEL_PATH` / `MODEL_SHA256` | `../ml/models/model.pt` / empty | Trained checkpoint and its expected checksum |
| `MICRONS_PER_PIXEL` | empty | Enables the scale bar (Herlev: 0.201) |
| `ADMIN_EMAIL` / `ADMIN_PASSWORD` | — | First admin, used by `python -m app.seed` |

Frontend: `VITE_API_URL` (optional, if the API is on another origin), `VITE_BACKEND_URL` (dev-proxy target).

## Machine-learning models

| Model | Data | Output | Where |
|---|---|---|---|
| Lesion stage (cell classifier) | RIVA: 959 conventional Pap-smear images, 115 patients, 15,949 expert-labelled cells (Bethesda) | NILM / ASC-US / LSIL / ASC-H / HSIL / SCC per cell + Grad-CAM | `ml/colab_riva_stage.ipynb`, `ml/riva/`, `ml/configs/riva_stage.yaml` |
| Grade (cell classifier, original) | Herlev: 917 single cells | normal / low-grade / high-grade | `ml/colab_train.ipynb`, `ml/configs/train.yaml` |
| Risk + future risk | UCI Cervical cancer (Risk Factors): 858 patients, 55 positive biopsies | probability of positive biopsy now, in 5 and 10 years, SHAP explanation | `ml/risk/train_risk.py` → `backend/app/ai/risk_model.json` (included) |
| Future stage | Published natural-history outcomes of untreated CIN (Östör 1993) | stage distribution (NILM / LSIL / HSIL / SCC) in 1, 3, 5 and 10 years from the detected stage, adjusted for risk factors | `ml/progression/fit_progression.py` → `backend/app/ai/progression_model.json` (included) |

The backend uses whichever image model `MODEL_PATH` points to; a RIVA stage model adds the Bethesda
stage everywhere (results, cell table, 3D colours, dashboard, PDF). The risk model ships with the repo.

### Risk model results (honest summary)
5×5 repeated stratified cross-validation (out-of-fold), bootstrap 95% CI:

| Model | ROC-AUC | PR-AUC (baseline 0.064) |
|---|---|---|
| Logistic regression | 0.585 (0.48–0.68) | 0.118 |
| Gradient boosting, depth 3 | 0.668 (0.60–0.73) | 0.126 |
| **Deployed:** additive boosted stumps with monotonic constraints | **0.623 (0.55–0.69)** | 0.097 |

Risk factors alone predict biopsy outcome only modestly. The deployed model trades a little AUC for exact
SHAP explanations and medically sensible behaviour (more exposure never lowers risk, so projections make
sense). Screening-test columns (Hinselmann, Schiller, cytology) are excluded because they would leak the
answer. At the "moderate" threshold (5%) it flags 53% of patients with sensitivity 0.71 and specificity
0.48. It is a triage aid, not a diagnostic test. Details: [docs/MODEL_CARD.md](docs/MODEL_CARD.md).

### Image model details

- **Task:** classify cells by Bethesda stage (RIVA model) or grade (Herlev model). Stages roll up to grades
  (NILM → normal; ASC-US, LSIL → low-grade; ASC-H, HSIL, SCC → high-grade). Cells whose calibrated
  confidence is below the threshold are `inconclusive`.
- **Finding cells:** the RIVA model finds nuclei (stain unmixing + two-stage thresholding + distance-map
  peaks) and classifies a fixed 160 px crop around each, exactly as its training crops were made.
- **Pipeline:** OpenCV segmentation (single-cell crops, or Otsu + watershed on multi-cell fields) →
  EfficientNet-B0 transfer learning → temperature-scaling calibration → severity-first aggregation →
  Grad-CAM attention map.
- **Data:** Herlev (917 cells, 7 classes mapped to 3 grades); see [ml/data/README.md](ml/data/README.md).
- **Evaluation:** accuracy, per-class precision, recall (sensitivity), specificity and F1, ROC-AUC,
  PR-AUC, Cohen's κ, calibration error, abnormal-vs-normal false negatives and false positives,
  confusion matrix, comparison with a classical baseline, and failure-case review.
- Details, intended use and caveats: [docs/MODEL_CARD.md](docs/MODEL_CARD.md).

Reproduce: `python ml/prepare_data.py && python ml/baseline.py && python ml/train.py` (all take
`--config ml/configs/train.yaml`; seeded, with leakage-checked splits).

### Using the RIVA dataset and whole-slide scans
1. Train the stage model on Colab: `ml/colab_riva_stage.ipynb` downloads RIVA from Zenodo
   (DOI 10.5281/zenodo.17288879), checks the annotation format, makes single-cell crops (annotators merged
   by majority vote), splits **by slide/patient**, trains, evaluates and gives you the `.pt` file.
2. Whole-slide scans: the team Drive's `ASCH_ASCUS.zip` holds 10 TIFF scans (`ASCH_01–04`, `ASCUS_01–06`,
   ~250 MB each, slide-level diagnosis in the file name, no cell labels).
   `python ml/wsi/tile_wsi.py --slide ASCH_ASCUS.zip --out ml/data/tiles` cuts every slide into 1024×1024 tiles
   that contain cells (macOS `__MACOSX` entries are ignored; huge plain TIFFs are read lazily).
   After training, `python ml/wsi/evaluate_slides.py --tiles ml/data/tiles --model <model.pt>` compares the
   predicted stage mix of ASC-H vs ASC-US slides (an exploratory slide-level check).
3. Load images as demo patients (backend running):
   `python backend/scripts/import_images.py --images ml/data/tiles --email admin@example.com --password <pw> --run`.
   Each slide becomes an anonymised `DEMO-…` patient and each image an analysis.

## 3D visualization

The **3D** tab renders a *pseudo-3D* surface: the image is converted into a 128×128 stain-density grid
(darker = higher, so nuclei rise), displayed as a textured three.js mesh, with each detected cell
extruded and coloured by finding (colour-blind-safe palette). Controls: rotate, zoom, pan, reset,
show/hide normal vs abnormal cells, opacity, mesh density, elevation, plus keyboard controls (arrows,
+/−, R). Selecting a cell in the table, 2D or 3D highlights it everywhere. A screen-reader table lists
every cell. With a stage model, cells are coloured by Bethesda stage (green NILM → deep red SCC);
**Abnormal cells only** hides normal cells, and **Focus selected cell** flies the camera to the cell picked in
the table, 2D or 3D view and shows its stage probabilities. **This is not a measured 3D reconstruction**: no depth data exists in 2D microscopy, and the
interface says so.

## API

Team-plan endpoints: `POST /api/predict-stage` (image → stage, nothing stored), `POST /api/predict-risk`
(risk factors → current/future risk + SHAP), `GET /api/generate-3d/{analysis_id}` (3D data). Patient
workflow endpoints store results with audit history.

Interactive docs at http://localhost:8000/docs (development). Overview and curl examples:
[docs/API.md](docs/API.md). All errors share one format:
`{"error": {"code": "...", "message": "...", "details": ...}}`.

## Tests

```bash
cd backend && python -m pytest --cov=app        # API, auth, upload, stage, risk, report, import tests
python -m pytest ml/tests                       # ML pipelines: Herlev, RIVA parsing, whole-slide tiling
npm test                                        # frontend unit/component tests
npm run lint && npm run build
python e2e/workflow.py                          # full browser workflow (see e2e/README.md)
```
CI (`.github/workflows/ci.yml`) runs lint, all test suites, migrations on SQLite and PostgreSQL,
dependency vulnerability audits, and a Docker build and health check on every push.

## Security and privacy

- Passwords hashed with bcrypt; short-lived JWT access tokens kept in memory; rotating refresh tokens
  in an httpOnly SameSite cookie with reuse detection; optional TOTP two-factor authentication;
  15-minute idle logout; rate-limited login.
- Role-based access control on every endpoint; audit log of logins, uploads, views, reviews,
  reports and deletions.
- Uploads: file type detected from content (not extension), size and pixel limits, random file names
  (no path traversal), stored outside any public folder, served only to signed-in users.
- Security headers (CSP, X-Frame-Options, nosniff, Referrer-Policy, HSTS in production); no secrets in
  the repository; CORS allow-list.
- See [SECURITY.md](SECURITY.md) for reporting and deployment hardening.

**Privacy.** Use only de-identified or synthetic data. Patient details are stored in the database
**unencrypted at the field level**; encrypt the disk/volume, restrict access, and follow your
institution's data-protection rules (in India, the Digital Personal Data Protection Act, 2023) and
ethics-committee approval before using any real patient data. Uploaded images and reports remain on
the server's private storage until deleted by an administrator.

## Known limitations
- Model quality is bounded by small public datasets; no external or prospective validation.
- Segmentation is classical (OpenCV) and can merge overlapping cells or split large ones in crowded smears.
- The 3D view is a visualization aid derived from 2D intensity, not depth.
- No email service: password-reset links are written to the backend log.
- No field-level encryption, HL7/FHIR integration, object storage or task queue (background analysis
  runs in-process). These are listed as future work.

## Future work
External clinical validation; whole-slide image support; deep-learning segmentation (e.g. U-Net or
Cellpose); HL7/FHIR export; object storage and a Celery/Redis job queue; field-level encryption;
ethics-approved prospective study.

## Contributing and licence
See [CONTRIBUTING.md](CONTRIBUTING.md). Licence: to be chosen by the project team before publication
(MIT is common for academic projects). Dataset licences are separate: see `ml/data/README.md`.

## References
1. P. Pérez Bianchi et al., "RIVA: An Image Dataset of Conventional Pap Smear Cytology with Multiple Independent Annotations", *Scientific Data* 12, 1991 (2025). doi:10.1038/s41597-025-06280-2.
1. K. Fernandes, J. S. Cardoso, J. Fernandes, "Transfer Learning with Partial Observability Applied to Cervical Cancer Screening", IbPRIA 2017 (UCI Cervical cancer Risk Factors dataset).
1. S. M. Lundberg, S.-I. Lee, "A Unified Approach to Interpreting Model Predictions" (SHAP), NeurIPS 2017.
1. J. Jantzen, J. Norup, G. Dounias, B. Bjerregaard, "Pap-smear Benchmark Data for Pattern Classification", NiSIS 2005.
2. M. E. Plissiti et al., "SIPaKMeD: A new dataset for feature and image based classification of normal and pathological cervical cells in Pap smear images", IEEE ICIP 2018.
3. M. Tan, Q. Le, "EfficientNet: Rethinking Model Scaling for Convolutional Neural Networks", ICML 2019.
4. C. Guo, G. Pleiss, Y. Sun, K. Weinberger, "On Calibration of Modern Neural Networks", ICML 2017.
5. R. R. Selvaraju et al., "Grad-CAM: Visual Explanations from Deep Networks via Gradient-based Localization", ICCV 2017.
6. R. Nayar, D. C. Wilbur (eds.), *The Bethesda System for Reporting Cervical Cytology*, 3rd ed., Springer, 2015.
