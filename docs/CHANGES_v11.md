# v11 - seat monitoring removed

Proactive seat monitoring (seat alerts, e-mail notifications, the scheduler and n8n) was removed from the project.
Everything else (chat agents, registration, roadmap, exception requests, advisor desk) is unchanged.

## Removed

| Area | What |
|---|---|
| Agents | `MONITOR` intent, Monitoring agent and its answers; the Supervisor now has 8 intents |
| Tools | `list_seat_alerts` (the General Advisor has 18 read-only tools) |
| Services | `advisor/services/monitoring.py`, `advisor/services/mailer.py`, `api/scheduler.py` |
| API | `/api/v1/seat-alerts`, `/api/v1/notifications`, `/api/v1/admin/monitoring/*`, `/api/v1/admin/demo/sections/*` |
| Frontend | the student **التنبيهات** page, the advisor **مراقبة التنبيهات** page, the alerts shortcut and quick prompt |
| Settings | `MONITORING_*`, `SMTP_*`, `SEAT_WATCH_DAYS`, `APP_PUBLIC_URL`, `ADVISOR_DEMO_MODE` |
| Database | migrations v8, v9, v10 (seat alerts, notifications, monitoring runs, Telegram tables) |
| Scripts / tests / docs | `scripts/monitoring_demo/`, `verify_monitoring.py`, `run_monitoring_worker.py`, monitoring tests, `docs/MONITORING.md`, alert screenshots |
| Dependencies | APScheduler |

Student e-mail addresses stay in the demo data (they are part of the student profile).

## Existing databases

A database created with the older versions still has the monitoring tables. Remove them once:

```bash
psql -U postgres -d advisor -f migration_v11_remove_monitoring.sql
# Docker:
Get-Content -Raw .\migration_v11_remove_monitoring.sql | docker compose exec -T db psql -U postgres -d advisor
```

`python setup_db.py` (demo database) already runs it.

## Verification

- `python -m unittest discover -s tests` → **131 tests OK**.
- `npm run build` OK. In Chrome: student menu shows Home, Chat, Registration, Roadmap, Exception requests; the
  advisor menu shows the advisor desk; a roadmap question in the chat is answered; no page errors.
- The removed endpoints return 404.

