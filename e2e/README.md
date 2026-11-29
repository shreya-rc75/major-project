# End-to-end browser test

Drives the full clinical workflow in a real browser: login (incl. wrong password) → register patient →
specimen → upload → run analysis → 2D/3D viewer → clinician review → PDF report → audit → 2FA setup → mobile view.

Requires the backend (with a model, even a demo one) and the frontend running, plus an admin
`admin@example.com` / `Admin12345` (set in `backend/.env`, then `python -m app.seed`).

```bash
pip install playwright && python -m playwright install chromium
python e2e/workflow.py            # screenshots go to e2e/screenshots/
```

`sample_slide.png` is a **synthetic** image (drawn ellipses), not patient data.
