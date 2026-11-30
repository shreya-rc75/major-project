"""Bulk-import microscope images (RIVA patches or whole-slide tiles) as demo patients,
through the running NextCervical API, so every normal check (validation, audit log) applies.

Images are grouped by slide: "HSIL_12_3.png" and "ASCH_ASCUS_7.png" belong to slides "HSIL_12"
and "ASCH_ASCUS". Each slide becomes one (anonymised) patient; each image becomes one analysis.

Usage (backend running, from backend/ with the venv active):
    python scripts/import_images.py --images ../ml/data/raw/riva --email admin@example.com --password Admin12345 \
        --max-patients 10 --per-patient 2 --run
"""

from __future__ import annotations

import argparse
import re
import sys
from collections import defaultdict
from pathlib import Path

import httpx

EXTS = {".png", ".jpg", ".jpeg", ".tif", ".tiff"}
DIAGNOSES = {"ASCH": "ASC-H", "ASCUS": "ASC-US", "LSIL": "LSIL", "HSIL": "HSIL", "SCC": "SCC", "NILM": "NILM",
             "HSIL-LSIL": "HSIL + LSIL"}
SLIDE_RE = re.compile(r"^(?P<slide>.+?_\d+)_\d+$|^(?P<wsi>.+)_\d+$")


def slide_of(stem: str) -> str:
    m = SLIDE_RE.match(stem)
    if not m:
        return stem
    return m.group("slide") or m.group("wsi")


def group_images(folder: Path) -> dict[str, list[Path]]:
    groups = defaultdict(list)
    for p in sorted(folder.rglob("*")):
        if p.suffix.lower() in EXTS and "-d" not in p.stem[-2:]:
            groups[slide_of(p.stem)].append(p)
    return dict(groups)


def main(argv=None, client: httpx.Client | None = None) -> list[dict]:
    ap = argparse.ArgumentParser()
    ap.add_argument("--images", required=True)
    ap.add_argument("--api", default="http://127.0.0.1:8000/api")
    ap.add_argument("--email", required=True)
    ap.add_argument("--password", required=True)
    ap.add_argument("--max-patients", type=int, default=10)
    ap.add_argument("--per-patient", type=int, default=1)
    ap.add_argument("--run", action="store_true", help="also run the AI analysis (needs a model)")
    args = ap.parse_args(argv)

    http = client or httpx.Client(base_url=args.api, timeout=120)
    login = http.post("/auth/login", json={"email": args.email, "password": args.password})
    if login.status_code != 200 or "access_token" not in login.json():
        sys.exit(f"Login failed ({login.status_code}): {login.text[:200]}. (2FA accounts are not supported here.)")
    auth = {"Authorization": f"Bearer {login.json()['access_token']}"}

    created = []
    groups = group_images(Path(args.images))
    if not groups:
        sys.exit(f"No images found in {args.images}")
    for slide, images in list(groups.items())[: args.max_patients]:
        code = f"DEMO-{re.sub(r'[^A-Za-z0-9]+', '-', slide).strip('-').upper()}"[:64]
        found = http.get("/patients", params={"q": code, "size": 1}, headers=auth).json()["items"]
        if found and found[0]["patient_code"] == code:
            patient = found[0]
        else:
            dx = DIAGNOSES.get(slide.split("_")[0].upper())
            notes = f"Imported from public dataset images (slide {slide}). Not a real patient record."
            if dx:
                notes += f"\nReference slide diagnosis from the dataset: {dx} (use it to compare with the AI finding)."
            patient = http.post("/patients", headers=auth, json={
                "patient_code": code, "full_name": f"Demo patient {slide}", "hpv_status": "unknown",
                "clinical_notes": notes,
            }).json()
        for img in images[: args.per_patient]:
            a = http.post("/analyses", headers=auth, json={
                "patient_id": patient["id"], "specimen": {"specimen_type": "pap_smear",
                                                         "notes": f"Dataset image {img.name}"}}).json()
            with img.open("rb") as fh:
                up = http.post(f"/analyses/{a['id']}/upload", headers=auth,
                               files={"file": (img.name, fh, "image/png")})
            status = "uploaded" if up.status_code == 201 else f"upload failed: {up.text[:120]}"
            if args.run and up.status_code == 201:
                r = http.post(f"/analyses/{a['id']}/run", headers=auth)
                status = "running" if r.status_code == 202 else f"run failed: {r.json()['error']['message']}"
            created.append({"patient": code, "analysis_id": a["id"], "image": img.name, "status": status})
            print(f"{code:<28} analysis #{a['id']:<5} {img.name:<30} {status}")
    print(f"\nImported {len(created)} images for {len({c['patient'] for c in created})} patients.")
    return created


if __name__ == "__main__":
    main()
