# v12: Gmail seat alerts

Added (nothing existing was removed):

- `advisor/services/seat_monitor.py`: worker that checks live seat counts and sends one Gmail e-mail per request (SSL on 465, STARTTLS on 587, retries with back-off, row locks against duplicates). A request is accepted only when every open section of the course is full.
- `migration_v12_seat_watch.sql`: table `seat_watch_requests` (additive; also in `setup_db.py` and on new Docker volumes).
- API: `GET/POST /api/v1/seat-alerts`, `POST /api/v1/seat-alerts/{id}/cancel`.
- Frontend: alert button on the registration page for full courses, and a list of the student's alerts with cancel.
- `docker-compose.monitoring.yml`, `.env.monitoring.example`, `scripts/seat_demo.py`, `Gmail_Monitoring_Test.ipynb`, `GMAIL_MONITORING_README.md`.
- `tests/test_seat_monitor.py`: 11 tests (8 without a database, 3 end-to-end on PostgreSQL). Full suite: 142 tests OK.
- `.dockerignore`: `.env.*` and notebooks are no longer copied into images (keeps the Gmail password out of them).

