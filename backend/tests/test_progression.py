"""Future stage prediction: calibration to published outcomes, risk adjustment, API and report."""

import numpy as np
import pytest

from app.ai import progression


def test_matrix_reproduces_published_five_year_outcomes():
    p5 = np.linalg.matrix_power(progression.annual_matrix(), 5)
    # Östör 1993 (untreated CIN1): ~57% regress, ~31% persist, ~11% reach high grade, ~1% invasive
    assert p5[1] == pytest.approx([0.57, 0.31, 0.11, 0.01], abs=0.005)
    assert p5[2] == pytest.approx([0.30, 0.08, 0.53, 0.09], abs=0.005)
    for m in (0.5, 1.0, 3.0):
        q = progression.annual_matrix(m)
        assert np.allclose(q.sum(1), 1) and (q >= 0).all()
        assert q[3].tolist() == [0, 0, 0, 1]  # cancer does not regress


def test_projection_shape_and_monotonic_cancer_risk():
    out = progression.project("HSIL")
    assert [h["years"] for h in out["horizons"]] == [1, 3, 5, 10]
    cancer = [h["cancer"] for h in out["horizons"]]
    assert cancer == sorted(cancer) and cancer[0] > 0
    for h in out["horizons"]:
        assert sum(h["probabilities"].values()) == pytest.approx(1, abs=1e-3)
        assert h["hsil_or_worse"] == pytest.approx(h["probabilities"]["HSIL"] + h["probabilities"]["SCC"], abs=1e-4)
    assert progression.project("NILM")["horizons"][2]["most_likely"] == "NILM"


def test_risk_factors_change_the_future_stage():
    low = progression.project("LSIL", risk_probability=0.02)
    avg = progression.project("LSIL")
    high = progression.project("LSIL", risk_probability=0.4)
    five = [r["horizons"][2]["hsil_or_worse"] for r in (low, avg, high)]
    assert five[0] < five[1] < five[2]
    assert low["risk_multiplier"] == 0.5 and high["risk_multiplier"] == 3.0  # clamped
    assert "slow" in low["risk_effect"] and "speed up" in high["risk_effect"]


def test_bethesda_categories_start_as_mixtures():
    asch = progression.start_distribution("ASCH")
    assert asch["HSIL"] > progression.start_distribution("ASCUS")["HSIL"] > 0
    assert sum(asch.values()) == pytest.approx(1)
    assert progression.start_distribution(None, "high_grade")["HSIL"] == 1
    with pytest.raises(ValueError):
        progression.start_distribution(None, "inconclusive")


def test_predict_progression_api(client, headers):
    r = client.post("/api/predict-progression", headers=headers["viewer"], json={"stage": "ASCH", "risk_probability": 0.2})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["start_stage"] == "ASCH" and len(body["horizons"]) == 4
    assert client.post("/api/predict-progression", headers=headers["viewer"], json={"stage": "CIN9"}).status_code == 422
    assert client.post("/api/predict-progression", json={"stage": "LSIL"}).status_code == 401
