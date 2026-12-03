"""Bulk import of dataset images as demo patients, through the real API."""

import importlib.util
from pathlib import Path

from conftest import PASSWORD, image_bytes, make_user
from fastapi.testclient import TestClient

from app.main import app
from app.models import Role

spec = importlib.util.spec_from_file_location("import_images", Path(__file__).parents[1] / "scripts/import_images.py")
imp = importlib.util.module_from_spec(spec)
spec.loader.exec_module(imp)


def test_slide_grouping():
    assert imp.slide_of("HSIL_12_3") == "HSIL_12"
    assert imp.slide_of("HSIL-LSIL_4_10") == "HSIL-LSIL_4"
    assert imp.slide_of("ASCH_ASCUS_7") == "ASCH_ASCUS"  # whole-slide tile


def test_import_creates_patients_and_analyses(tmp_path):
    for name in ["HSIL_1_1.png", "HSIL_1_2.png", "LSIL_2_1.png"]:
        (tmp_path / name).write_bytes(image_bytes())
    user = make_user(Role.ADMIN, "imp@example.com")
    with TestClient(app, base_url="http://testserver/api") as c:
        out = imp.main(["--images", str(tmp_path), "--email", user.email, "--password", PASSWORD,
                        "--per-patient", "2"], client=c)
        assert [o["status"] for o in out] == ["uploaded"] * 3
        assert {o["patient"] for o in out} == {"DEMO-HSIL-1", "DEMO-LSIL-2"}
        # re-running reuses the same patients
        imp.main(["--images", str(tmp_path), "--email", user.email, "--password", PASSWORD], client=c)
        token = c.post("/auth/login", json={"email": user.email, "password": PASSWORD}).json()["access_token"]
        patients = c.get("/patients", headers={"Authorization": f"Bearer {token}"}).json()
        assert patients["total"] == 2
