"""Risk model: exactness of the exported model, SHAP additivity, projections, API."""

import json
import math
import sys
from pathlib import Path

import pytest

from app.ai import risk

ROOT = Path(__file__).resolve().parents[2]
BASE = {"age": 30, "sexual_partners": 2, "first_intercourse_age": 17, "pregnancies": 2, "smokes": 0,
        "smoking_years": 0, "packs_per_year": 0, "hormonal_contraceptives": 1, "hormonal_contraceptive_years": 2,
        "iud": 0, "iud_years": 0, "std_history": 0, "std_count": 0, "hpv_history": 0, "cin_history": 0}


def test_shap_values_add_up_to_prediction():
    s = risk.score(BASE)
    model = risk.load_model()
    z = model["base_log_odds"] + sum(c["effect"] for c in s["contributions"])
    assert math.isclose(1 / (1 + math.exp(-z)), s["probability"], rel_tol=1e-3)
    assert len(s["contributions"]) == 15


def test_known_risk_factors_raise_risk():
    low = risk.score(BASE)["probability"]
    assert risk.score({**BASE, "std_history": 1, "std_count": 1})["probability"] > low
    assert risk.score({**BASE, "hormonal_contraceptive_years": 14})["probability"] > low


def test_projection_ages_patient_and_accrues_exposure():
    future = risk.project({**BASE, "smokes": 1, "smoking_years": 3}, 10)
    assert future["age"] == 40 and future["hormonal_contraceptive_years"] == 12 and future["smoking_years"] == 13
    assert future["iud_years"] == 0  # not using an IUD, so no accrual
    out = risk.assess(BASE)
    assert [p["years"] for p in out["projections"]] == [5, 10]


def test_missing_values_use_population_default_and_warn():
    out = risk.assess({"age": 35})
    assert 0 < out["probability"] < 1
    assert any("Not provided" in w for w in out["warnings"])


def test_hpv_warning_is_explicit():
    out = risk.assess({**BASE, "hpv_history": 1})
    assert any("HPV" in w and "guidelines" in w for w in out["warnings"])


def test_categories_follow_thresholds():
    t = risk.load_model()["thresholds"]
    assert risk.category(t["moderate"] - 1e-6) == "low"
    assert risk.category(t["moderate"]) == "moderate"
    assert risk.category(t["high"]) == "high"


@pytest.mark.skipif(not (ROOT / "ml/risk/data/risk_factors_cervical_cancer.csv").exists(), reason="dataset absent")
def test_runtime_model_matches_training_pipeline_on_real_data():
    pytest.importorskip("sklearn")  # training deps are installed in the ML CI job, not the backend one
    pytest.importorskip("matplotlib")
    pd = pytest.importorskip("pandas")
    sys.path.insert(0, str(ROOT / "ml/risk"))
    import train_risk

    X, _ = train_risk.load(train_risk.DATA)
    model = risk.load_model()
    shapes = {f["name"]: f for f in model["features"]}
    for row in X.head(50).to_dict("records"):
        clean = {k: (None if pd.isna(v) else v) for k, v in row.items()}
        expected = train_risk.predict_raw_from_shapes(row, shapes, model["base_log_odds"])
        assert math.isclose(risk.score(clean)["log_odds"], expected, rel_tol=1e-9)


def test_api_flow(client, headers):
    h = headers["clinician"]
    pid = client.post("/api/patients", headers=h, json={"full_name": "Asha"}).json()["id"]
    info = client.get("/api/risk/model", headers=headers["viewer"]).json()
    assert len(info["features"]) == 15 and "roc_auc" in info["metrics"]
    r = client.post(f"/api/patients/{pid}/risk-assessments", headers=h, json=BASE)
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["category"] in ("low", "moderate", "high") and body["result"]["projections"][1]["years"] == 10
    assert client.post(f"/api/patients/{pid}/risk-assessments", headers=headers["viewer"], json=BASE).status_code == 403
    assert len(client.get(f"/api/patients/{pid}/risk-assessments", headers=headers["viewer"]).json()) == 1
    stateless = client.post("/api/predict-risk", headers=headers["viewer"], json=BASE).json()
    assert stateless["probability"] == body["probability"]


def test_dashboard_lists_current_and_future_risk_per_patient(client, headers):
    h = headers["clinician"]
    low = client.post("/api/patients", headers=h, json={"full_name": "Low Risk"}).json()["id"]
    high = client.post("/api/patients", headers=h, json={"full_name": "High Risk"}).json()["id"]
    client.post(f"/api/patients/{low}/risk-assessments", headers=h, json={**BASE, "age": 25})
    client.post(f"/api/patients/{high}/risk-assessments", headers=h, json={**BASE, "age": 30})  # superseded
    client.post(f"/api/patients/{high}/risk-assessments", headers=h,
                json={**BASE, "hpv_history": 1, "cin_history": 1, "std_history": 1, "std_count": 2})
    rows = client.get("/api/dashboard/stats", headers=headers["viewer"]).json()["patient_risks"]
    assert [r["patient_id"] for r in rows] == [high, low]  # one row per patient, highest risk first
    top = rows[0]
    assert top["patient_name"] == "High Risk" and top["category"] in ("low", "moderate", "high")
    assert top["risk_5y"] >= top["probability"] - 1e-9 and top["risk_10y"] >= top["risk_5y"] - 1e-9


def test_validation(client, headers):
    h = headers["clinician"]
    bad = client.post("/api/predict-risk", headers=h, json={**BASE, "first_intercourse_age": 40})
    assert bad.status_code == 422
    assert client.post("/api/predict-risk", headers=h, json={"smokes": 1}).status_code == 422  # age required
    assert client.post("/api/predict-risk", headers=h, json={**BASE, "smokes": 3}).status_code == 422


def test_model_file_is_plain_json():
    data = json.loads(risk.MODEL_FILE.read_text())
    assert data["model_type"].startswith("additive")
