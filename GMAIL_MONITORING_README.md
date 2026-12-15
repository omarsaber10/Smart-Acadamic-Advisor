# Gmail seat alerts

A student asks for an e-mail when a **full** course gets a free seat. The request is stored in
PostgreSQL (`seat_watch_requests`). A separate worker (`python -m advisor.services.seat_monitor`)
checks the live seat counts every `MONITOR_INTERVAL_SECONDS` and sends one e-mail per request through
Gmail. The alert never reserves a seat and never registers the student.

| Part | File |
|---|---|
| Worker (checks seats, sends e-mail) | `advisor/services/seat_monitor.py` |
| Table | `migration_v12_seat_watch.sql` (additive, safe to re-run) |
| API | `POST/GET /api/v1/seat-alerts`, `POST /api/v1/seat-alerts/{id}/cancel` in `api/main.py` |
| Button + list | `frontend/components/Registration.tsx` (button shows only when every open section is full) |
| Docker worker | `docker-compose.monitoring.yml` |
| Gmail settings | `.env.monitoring` (copy of `.env.monitoring.example`, never committed) |
| Demo data | `scripts/seat_demo.py show / fill / free / reset` |
| Guided test | `Gmail_Monitoring_Test.ipynb` |
| Tests | `tests/test_seat_monitor.py` |

## 1. Gmail app password
1. On the sender Gmail account turn on 2-Step Verification (https://myaccount.google.com/security).
2. Create an app password at https://myaccount.google.com/apppasswords and copy the 16 characters.

## 2. Settings (PowerShell, project root)
```powershell
if (-not (Test-Path .env.monitoring)) { Copy-Item .env.monitoring.example .env.monitoring }
notepad .env.monitoring
```
Fill `SMTP_USER`, `SMTP_FROM` (sender address), `SMTP_PASSWORD` (app password, no spaces) and
`MONITOR_TEST_RECIPIENT` (your own inbox: every test alert goes there). Keep
`MONITOR_ALLOW_REAL_RECIPIENTS=false` while testing.

## 3. Run with Docker
```powershell
$compose = @('-f','docker-compose.yml','-f','docker-compose.monitoring.yml')   # once per terminal
docker compose @compose build
docker compose @compose run --rm --no-deps monitor python -m advisor.services.seat_monitor --test-email YOUR_INBOX@gmail.com
docker compose @compose up -d db
docker compose @compose run --rm monitor python -m advisor.services.seat_monitor --init
docker compose @compose up -d
docker compose @compose logs -f monitor
```
`--init` only adds the table; it never resets data. On a brand-new database volume the table is created
automatically.

## 4. Demo test
```powershell
docker compose @compose run --rm monitor python scripts/seat_demo.py fill
```
Sign in at http://localhost:3000 as `20223003` / `20223003` → التسجيل → CCE452 → **طلب تنبيه بالبريد عند توفر مقعد**.
```powershell
docker compose @compose run --rm monitor python scripts/seat_demo.py show    # request = PENDING
docker compose @compose run --rm monitor python scripts/seat_demo.py free    # frees one seat
docker compose @compose run --rm monitor python scripts/seat_demo.py show    # after ~15 s: NOTIFIED mode=smtp
docker compose @compose run --rm monitor python scripts/seat_demo.py reset   # put the seats back
```
Demo courses: CCE452 (students 20223003, 20243002, 20253001) and ICE452 (student 20214002).

## 5. Statuses
| Status | Meaning |
|---|---|
| PENDING | Waiting for a seat (or for a retry after a failed send). |
| NOTIFIED (smtp) | Gmail accepted the e-mail. Check Inbox and Spam. |
| NOTIFIED (console) | Console mode: nothing was sent. Ask for a new alert in smtp mode. |
| CANCELLED | Cancelled by the student, already registered, term closed, or student not active. |

## 6. Troubleshooting
| Problem | Fix |
|---|---|
| `535` authentication error | Wrong `SMTP_USER` or app password. Create a new app password. |
| Timeout / `SMTPServerDisconnected` | Port blocked: set `SMTP_PORT=587`, then `docker compose @compose up -d --force-recreate monitor`. |
| Button not shown | The course still has a free seat in an open section, or the images were not rebuilt. |
| "خدمة التنبيهات غير مفعلة" | Run the `--init` command above against the same database. |
| Changed `.env.monitoring` | `docker compose @compose up -d --force-recreate monitor` |

## 7. Real students
Only after testing, and only with real, consenting addresses in `students.email`:
`MONITOR_TEST_RECIPIENT=` (empty) and `MONITOR_ALLOW_REAL_RECIPIENTS=true`, then recreate the worker.
Never do this on the synthetic demo database.

