from app.database import SessionLocal
from app.models import Analysis, AnalysisResult, AnalysisStatus, FindingLabel
from conftest import image_bytes


def _setup(client, h):
    pid = client.post("/api/patients", headers=h, json={"full_name": "Asha Rao"}).json()["id"]
    r = client.post("/api/analyses", headers=h,
                    json={"patient_id": pid, "specimen": {"collection_date": "2026-11-20", "collected_by": "Dr K"}})
    assert r.status_code == 201, r.text
    return pid, r.json()


def _upload(client, h, aid, data, name="slide.png", ctype="image/png"):
    return client.post(f"/api/analyses/{aid}/upload", headers=h, files={"file": (name, data, ctype)})


def test_create_analysis_with_specimen(client, headers):
    _, a = _setup(client, headers["technician"])
    assert a["status"] == "pending" and a["specimen"]["collected_by"] == "Dr K"


def test_upload_valid_image(client, headers):
    h = headers["technician"]
    _, a = _setup(client, h)
    r = _upload(client, h, a["id"], image_bytes("PNG"))
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["status"] == "uploaded" and body["image"]["width"] == 512 and len(body["image"]["sha256"]) == 64
    img = client.get(f"/api/files/images/{body['image']['id']}", headers=headers["viewer"])
    assert img.status_code == 200 and img.headers["content-type"] == "image/png"
    assert client.get(f"/api/files/images/{body['image']['id']}").status_code == 401


def test_jpeg_and_tiff_accepted(client, headers):
    h = headers["technician"]
    for fmt in ("JPEG", "TIFF"):
        _, a = _setup(client, h)
        assert _upload(client, h, a["id"], image_bytes(fmt), name=f"x.{fmt.lower()}").status_code == 201


def test_blurry_image_warns(client, headers):
    h = headers["technician"]
    _, a = _setup(client, h)
    body = _upload(client, h, a["id"], image_bytes(pattern=False)).json()
    assert body["image"]["quality"]["acceptable"] is False and any("blurry" in w for w in body["warnings"])


def test_fake_image_rejected(client, headers):
    h = headers["technician"]
    _, a = _setup(client, h)
    r = _upload(client, h, a["id"], b"MZ\x90\x00 this is an exe", name="virus.png")
    assert r.status_code == 415 and r.json()["error"]["code"] == "unsupported_media_type"


def test_unsupported_format_rejected(client, headers):
    h = headers["technician"]
    _, a = _setup(client, h)
    assert _upload(client, h, a["id"], image_bytes("GIF"), name="x.png").status_code == 415


def test_tiny_and_oversized_rejected(client, headers, monkeypatch):
    h = headers["technician"]
    _, a = _setup(client, h)
    assert _upload(client, h, a["id"], image_bytes(size=(100, 100))).status_code == 422
    from app.core.config import settings
    monkeypatch.setattr(settings, "MAX_UPLOAD_MB", 1)
    assert _upload(client, h, a["id"], image_bytes(size=(800, 800))).status_code == 413


def test_path_traversal_filename_is_ignored(client, headers):
    h = headers["technician"]
    _, a = _setup(client, h)
    r = _upload(client, h, a["id"], image_bytes(), name="../../../etc/passwd.png")
    assert r.status_code == 201
    with SessionLocal() as db:
        from app.models import Image
        stored = db.get(Image, r.json()["image"]["id"]).stored_path
    assert ".." not in stored and stored.startswith(f"{a['id']}/")


def test_run_without_image_and_without_model(client, headers):
    h = headers["technician"]
    _, a = _setup(client, h)
    assert client.post(f"/api/analyses/{a['id']}/run", headers=h).status_code == 409
    _upload(client, h, a["id"], image_bytes())
    r = client.post(f"/api/analyses/{a['id']}/run", headers=h)
    assert r.status_code == 503
    assert r.json()["error"]["message"] == "Model not available — train the model first (see ml/README)"


def test_result_not_available_before_completion(client, headers):
    _, a = _setup(client, headers["technician"])
    assert client.get(f"/api/analyses/{a['id']}/result", headers=headers["viewer"]).status_code == 409


def _complete(aid):
    """Simulate a finished model run (the inference pipeline arrives in a later milestone)."""
    with SessionLocal() as db:
        a = db.get(Analysis, aid)
        a.status = AnalysisStatus.COMPLETED
        db.add(AnalysisResult(analysis_id=aid, overall_label=FindingLabel.LOW_GRADE, overall_confidence=0.81,
                              class_probabilities={"normal": 0.1, "low_grade": 0.81, "high_grade": 0.09}))
        db.commit()


def test_review_permissions_and_flow(client, headers):
    _, a = _setup(client, headers["technician"])
    review = {"decision": "confirmed", "comments": "Agree"}
    assert client.post(f"/api/analyses/{a['id']}/review", headers=headers["clinician"], json=review).status_code == 409
    _complete(a["id"])
    res = client.get(f"/api/analyses/{a['id']}/result", headers=headers["viewer"]).json()
    assert "requires clinician review" in res["disclaimer"]
    for role in ("viewer", "technician"):
        assert client.post(f"/api/analyses/{a['id']}/review", headers=headers[role], json=review).status_code == 403
    r = client.post(f"/api/analyses/{a['id']}/review", headers=headers["clinician"], json=review)
    assert r.status_code == 201 and r.json()["reviewer_name"] == "Test Clinician"
    detail = client.get(f"/api/analyses/{a['id']}", headers=headers["viewer"]).json()
    assert detail["status"] == "reviewed" and detail["reviews"][0]["decision"] == "confirmed"
    actions = [e["action"] for e in client.get(f"/api/analyses/{a['id']}/audit", headers=headers["viewer"]).json()]
    assert actions[0] == "analysis_created" and "analysis_reviewed" in actions


def test_list_filter_and_dashboard(client, headers):
    h = headers["technician"]
    pid, a1 = _setup(client, h)
    _, a2 = _setup(client, h)
    _complete(a2["id"])
    lst = client.get("/api/analyses?status=completed", headers=h).json()
    assert lst["total"] == 1 and lst["items"][0]["overall_label"] == "low_grade"
    assert client.get("/api/analyses?q=asha", headers=h).json()["total"] == 2
    stats = client.get("/api/dashboard/stats", headers=headers["viewer"]).json()
    assert stats["total_patients"] == 2 and stats["total_analyses"] == 2
    assert stats["awaiting_review"] == 1 and stats["findings_by_label"] == {"low_grade": 1}
    patient = client.get(f"/api/patients/{pid}", headers=h).json()
    assert len(patient["analyses"]) == 1 and len(patient["specimens"]) == 1


def test_soft_delete_admin_only(client, headers):
    _, a = _setup(client, headers["technician"])
    assert client.delete(f"/api/analyses/{a['id']}", headers=headers["clinician"]).status_code == 403
    assert client.delete(f"/api/analyses/{a['id']}", headers=headers["admin"]).status_code == 204
    assert client.get(f"/api/analyses/{a['id']}", headers=headers["admin"]).status_code == 404


def test_admin_user_management(client, headers):
    r = client.post("/api/auth/register", headers=headers["admin"],
                    json={"email": "New@Example.com", "full_name": "New Tech", "password": "Passw0rd99",
                          "role": "technician"})
    assert r.status_code == 201 and r.json()["email"] == "new@example.com"
    assert client.post("/api/auth/register", headers=headers["clinician"],
                       json={"email": "x@example.com", "full_name": "X", "password": "Passw0rd99"}).status_code == 403
    uid = r.json()["id"]
    assert client.patch(f"/api/users/{uid}", headers=headers["admin"], json={"is_active": False}).status_code == 200
    assert client.post("/api/auth/login", json={"email": "new@example.com", "password": "Passw0rd99"}).status_code == 403
    assert client.get("/api/users", headers=headers["admin"]).json()["total"] == 5
