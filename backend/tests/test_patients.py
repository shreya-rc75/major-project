def _create(client, h, **kw):
    data = {"full_name": "Asha Rao", "date_of_birth": "1985-04-12", "hpv_status": "unknown", **kw}
    return client.post("/api/patients", headers=h, json=data)


def test_create_and_get_patient(client, headers):
    r = _create(client, headers["clinician"])
    assert r.status_code == 201
    p = r.json()
    assert p["patient_code"].startswith("PT-")
    detail = client.get(f"/api/patients/{p['id']}", headers=headers["viewer"]).json()
    assert detail["full_name"] == "Asha Rao" and detail["analyses"] == []


def test_viewer_cannot_create_patient(client, headers):
    assert _create(client, headers["viewer"]).status_code == 403


def test_unauthenticated_rejected(client):
    assert client.get("/api/patients").status_code == 401


def test_duplicate_code_conflict(client, headers):
    assert _create(client, headers["clinician"], patient_code="X-1").status_code == 201
    assert _create(client, headers["clinician"], patient_code="X-1").status_code == 409


def test_future_dob_rejected(client, headers):
    r = _create(client, headers["clinician"], date_of_birth="2999-01-01")
    assert r.status_code == 422 and r.json()["error"]["details"][0]["field"] == "date_of_birth"


def test_list_search_pagination_sort(client, headers):
    h = headers["clinician"]
    for name in ["Zara", "Meena", "Anita", "Meera"]:
        _create(client, h, full_name=name)
    page = client.get("/api/patients?size=2&page=1&sort=full_name&order=asc", headers=h).json()
    assert page["total"] == 4 and [p["full_name"] for p in page["items"]] == ["Anita", "Meena"]
    found = client.get("/api/patients?q=mee", headers=h).json()
    assert found["total"] == 2


def test_patch_patient(client, headers):
    pid = _create(client, headers["clinician"]).json()["id"]
    r = client.patch(f"/api/patients/{pid}", headers=headers["technician"], json={"hpv_status": "positive"})
    assert r.status_code == 200 and r.json()["hpv_status"] == "positive" and r.json()["full_name"] == "Asha Rao"
    assert client.patch("/api/patients/9999", headers=headers["admin"], json={}).status_code == 404
