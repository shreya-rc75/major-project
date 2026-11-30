# NextCervical — Backend (FastAPI)

## Run locally (Windows / macOS / Linux, Python 3.10–3.13)

```bash
cd backend
python -m venv venv
# Windows: venv\Scripts\activate     macOS/Linux: source venv/bin/activate
pip install -r requirements-dev.txt
copy .env.example .env               # macOS/Linux: cp .env.example .env
```

Edit `backend/.env`:
- `JWT_SECRET` → output of `python -c "import secrets; print(secrets.token_hex(32))"`
- `ADMIN_PASSWORD` → at least 8 characters with letters and digits

```bash
alembic upgrade head        # create / update the database tables
python -m app.seed          # create the first admin account
uvicorn app.main:app --reload
```

- Health: http://localhost:8000/health
- Interactive API docs: http://localhost:8000/docs

## Tests

```bash
python -m pytest --cov=app
```

## Changing the database schema

Edit `app/models.py`, then:

```bash
alembic revision --autogenerate -m "describe change"
alembic upgrade head
```

## Roles

| Role | Can do |
|---|---|
| admin | everything, incl. creating users and deleting analyses |
| clinician | patients, analyses, **clinical review** |
| technician | patients, analyses, uploads (no review) |
| viewer | read-only |

The AI model is not bundled. Until a trained checkpoint exists at `MODEL_PATH`,
`POST /api/analyses/{id}/run` returns **503 "Model not available — train the model first"**.
No fabricated predictions are ever returned.
