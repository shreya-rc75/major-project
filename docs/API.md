# API guide

Base URL: `http://localhost:8000/api` (in Docker: `http://localhost:8080/api`).
Interactive OpenAPI docs: `http://localhost:8000/docs` (disabled when `ENV=production`).

Errors always look like:
```json
{"error": {"code": "validation_error", "message": "Invalid request data",
           "details": [{"field": "full_name", "message": "Field required"}]}}
```
List endpoints return `{"items": [...], "total": 42, "page": 1, "size": 20}`.

## Endpoints

| Method | Path | Role | Purpose |
|---|---|---|---|
| POST | `/auth/login` | public | Email + password → tokens, or `{requires_2fa, temp_token}` |
| POST | `/auth/2fa/verify` | public | `temp_token` + 6-digit code → tokens |
| POST | `/auth/refresh` | cookie | Rotate refresh cookie, new access token |
| POST | `/auth/logout` | any | Revoke refresh session |
| GET | `/auth/me` | any | Current user |
| POST | `/auth/2fa/setup` · `/2fa/enable` · `/2fa/disable` | any | Manage TOTP |
| POST | `/auth/change-password` | any | Change own password |
| POST | `/auth/password-reset/request` · `/confirm` | public | Reset flow (link printed to server log) |
| POST | `/auth/register` | admin | Create a user |
| GET / PATCH | `/users`, `/users/{id}` | admin | List users; change role / activate |
| GET | `/dashboard/stats` | any | Counts by status and finding, recent analyses |
| POST / GET | `/patients` | write / any | Create; list with `q`, `page`, `size`, `sort`, `order` |
| GET / PATCH | `/patients/{id}` | any / write | Detail with specimens and analyses; update |
| POST | `/patients/{id}/specimens` | write | Add specimen |
| POST / GET | `/analyses` | write / any | Create (with specimen); list with `status`, `patient_id`, `q`, dates |
| GET / DELETE | `/analyses/{id}` | any / admin | Detail; soft delete |
| POST | `/analyses/{id}/upload` | write | Multipart `file` (JPEG/PNG/TIFF ≤ 20 MB) → quality report. Call once per image; up to 12 images (e.g. fields of one slide) per analysis |
| DELETE | `/analyses/{id}/images/{image_id}` | write | Remove one uploaded image before the analysis is run |
| POST | `/analyses/{id}/run` | write | Start background analysis (202); 503 if no model |
| GET | `/analyses/{id}/result` | any | Finding, confidence, probabilities, detections, model info, image URLs |
| GET | `/analyses/{id}/visualization` | any | Data for the 2D/3D viewer |
| POST | `/analyses/{id}/review` | clinician, admin | `confirmed` / `rejected` / `needs_follow_up`, optional correction |
| GET | `/analyses/{id}/audit` | any | Audit trail |
| GET | `/files/images/{id}`, `/files/analyses/{id}/{overlay,heatmap,preview}` | any | Protected images |
| POST / GET | `/reports/{analysis_id}`, `/reports` | write / any | Generate PDF; list |
| GET | `/reports/{id}/download` | any | PDF file |
| GET | `/risk/model` | any | Risk model metadata, validation metrics, input fields |
| POST | `/predict-risk` | any | Risk factors → current risk, 5/10-year projection, SHAP contributions (not stored) |
| POST | `/predict-progression` | any | `{stage, risk_probability?}` → stage distribution in 1, 3, 5, 10 years (not stored) |
| GET | `/analyses/{id}/visualization?image_id=` | any | 3D/2D viewer data; `image_id` picks one image of a multi-image analysis (default: the most severe). `/generate-3d/{id}` takes the same parameter |
| GET | `/analyses/{id}/progression` | any | Future stage for a completed analysis, using the patient's latest risk assessment (409 if not run / inconclusive) |
| POST / GET | `/patients/{id}/risk-assessments` | write / any | Store a risk assessment for a patient; history |
| POST | `/predict-stage` | any | Multipart image → Bethesda stage per cell and overall (not stored; needs a model) |
| GET | `/generate-3d/{analysis_id}` | any | 3D viewer data (same as `/analyses/{id}/visualization`) |
| GET | `/health`, `/ready` (no `/api` prefix) | public | Liveness; DB + model readiness |

"write" = admin, clinician or technician.

## curl walkthrough
```bash
API=http://localhost:8000/api
TOKEN=$(curl -s -X POST $API/auth/login -H 'Content-Type: application/json' \
  -d '{"email":"admin@example.com","password":"Admin12345"}' | python -c "import sys,json;print(json.load(sys.stdin)['access_token'])")
AUTH="Authorization: Bearer $TOKEN"

PID=$(curl -s -X POST $API/patients -H "$AUTH" -H 'Content-Type: application/json' \
  -d '{"full_name":"Demo Patient","hpv_status":"unknown"}' | python -c "import sys,json;print(json.load(sys.stdin)['id'])")
AID=$(curl -s -X POST $API/analyses -H "$AUTH" -H 'Content-Type: application/json' \
  -d "{\"patient_id\":$PID,\"specimen\":{\"collection_date\":\"2026-11-20\"}}" | python -c "import sys,json;print(json.load(sys.stdin)['id'])")

curl -s -X POST $API/analyses/$AID/upload -H "$AUTH" -F "file=@e2e/sample_slide.png"
curl -s -X POST $API/analyses/$AID/run -H "$AUTH"
# poll until the background analysis finishes
until curl -s $API/analyses/$AID -H "$AUTH" | grep -qE '"status":"(completed|failed)"'; do sleep 2; done
curl -s $API/analyses/$AID/result -H "$AUTH"
curl -s -X POST $API/analyses/$AID/review -H "$AUTH" -H 'Content-Type: application/json' \
  -d '{"decision":"confirmed","comments":"Agree"}'
REP=$(curl -s -X POST $API/reports/$AID -H "$AUTH" | python -c "import sys,json;print(json.load(sys.stdin)['id'])")
curl -s $API/reports/$REP/download -H "$AUTH" -o report.pdf
```

## Risk prediction example
```bash
curl -s -X POST $API/predict-risk -H "$AUTH" -H 'Content-Type: application/json' \
  -d '{"age":42,"pregnancies":3,"smokes":1,"smoking_years":8,"packs_per_year":4,"hormonal_contraceptives":1,"hormonal_contraceptive_years":10,"std_history":0,"hpv_history":1}'
```
Returns `probability`, `category` (low/moderate/high), `projections` (5 and 10 years), `contributions`
(SHAP per factor, sorted by size), `warnings` and model metrics.

### Multi-image analyses

All images of an analysis are run together. `GET /analyses/{id}/result` gives one combined finding over
the cells of every image, plus `fields`: one entry per image with its own `overall_label`,
`overall_stage`, `cells`, `abnormal_cells` and URLs for `original`, `overlay`, `heatmap` and `preview`
(`/api/files/analyses/{id}/fields/{image_id}/{kind}`). `key_image_id` is the image with the most severe
finding; the top-level `images` URLs and the default visualization point to it. Each detection carries
its `image_id`.
