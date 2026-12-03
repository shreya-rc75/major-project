# Contributing

1. Create a branch from `main` (`feature/<short-name>`).
2. Backend: add or update tests in `backend/tests`; run `ruff check app tests` and `python -m pytest`.
   Schema changes need an Alembic migration (`alembic revision --autogenerate -m "..."`).
3. Frontend: `npm run lint`, `npm test`, `npm run build`.
4. ML: changes to preprocessing or training must keep `python -m pytest ml/tests` passing; record the
   new model version in `ml/configs/train.yaml` and update `docs/MODEL_CARD.md`.
5. Never commit secrets, `.env` files, patient data, raw datasets or model weights.
6. Open a pull request describing what changed and how you tested it; CI must pass before merging.

Rules that must not be broken: no mocked or hardcoded medical results; every AI output is labelled as
requiring clinician review; uploads are validated server-side.
