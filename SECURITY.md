# Security policy

## Reporting a vulnerability
Please do not open a public issue. Email the project team (repository owner) with steps to reproduce.
We aim to respond within 7 days.

## What is implemented
See "Security and privacy" in the README: bcrypt hashing, short-lived JWTs, rotating httpOnly refresh
cookies with reuse detection, TOTP 2FA, rate limiting, role-based access, audit log, content-based
upload validation, private storage, security headers, dependency audits in CI.

## Deployment checklist
- [ ] Unique `JWT_SECRET` (≥32 random bytes) and database password; never commit `.env`
- [ ] `ENV=production` behind **HTTPS** (secure cookies, HSTS, `/docs` disabled)
- [ ] `CORS_ORIGINS` limited to your real frontend origin
- [ ] Encrypted disk/volume for the database and `UPLOAD_DIR`; regular encrypted backups
      (`docker compose exec db pg_dump -U nextcervical nextcervical > backup.sql` plus the `uploads` volume)
- [ ] 2FA enabled for administrator and clinician accounts
- [ ] Model file checksum pinned with `MODEL_SHA256`
- [ ] Only de-identified data unless ethics approval and data-protection obligations are in place
- [ ] Keep dependencies patched (CI fails on known high-severity vulnerabilities)

## Known gaps
No field-level encryption of patient data, no email delivery for password resets, in-process
background jobs, and no external penetration test.
