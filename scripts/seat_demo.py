"""Demo data for testing Gmail seat alerts. DEMO DATABASE ONLY.

Works on ALL courses of the first open registration term, or only on the course codes you add at the end.

    python scripts/seat_demo.py show            # summary of seats + every alert request
    python scripts/seat_demo.py fill            # make every OPEN section of every course full (keeps a backup)
    python scripts/seat_demo.py free            # free ONE seat in every full course -> the worker sends the alerts
    python scripts/seat_demo.py reset           # put the original seat counts back and drop the backup

    python scripts/seat_demo.py fill CCE452 ICE452   # same actions, only for these courses
    python scripts/seat_demo.py show CCE452          # seats of one course, section by section

In Docker run it inside the monitor container, e.g.
    docker compose @compose run --rm monitor python scripts/seat_demo.py fill
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
try:
    from dotenv import load_dotenv
    load_dotenv(ROOT / ".env")
except ImportError:
    pass

from advisor import db  # noqa: E402
from advisor.services import registration  # noqa: E402

BACKUP = "seat_watch_demo_backup"


def _term() -> str:
    return registration.registration_terms()[0]


def _scope(codes: list[str]) -> tuple[str, dict]:
    """SQL filter for the chosen courses: all courses when no codes are given."""
    params = {"t": _term(), "c": [c.strip().upper() for c in codes]}
    return ("term=%(t)s AND status='OPEN'" + (" AND course_code = ANY(%(c)s)" if codes else "")), params


def show(codes: list[str]) -> None:
    where, p = _scope(codes)
    print(f"term {p['t']}" + (f"  courses {', '.join(p['c'])}" if codes else "  (all courses)"))
    if codes:
        for r in db.fetch_all(f"""SELECT course_code, section_code, enrolled_count, capacity FROM course_sections
                                  WHERE {where} ORDER BY course_code, section_code""", p):
            print(f"  {r['course_code']} {r['section_code']}: {r['enrolled_count']}/{r['capacity']}")
    s = db.fetch_one(f"""SELECT count(DISTINCT course_code) AS courses,
                                count(DISTINCT course_code) FILTER (WHERE NOT has_free) AS full_courses
                         FROM (SELECT course_code, bool_or(enrolled_count < capacity) AS has_free
                               FROM course_sections WHERE {where} GROUP BY course_code) x""", p)
    print(f"  courses: {s['courses']}  |  completely full: {s['full_courses']}  |  with a free seat: {s['courses'] - s['full_courses']}")
    if not db.fetch_one("SELECT to_regclass('public.seat_watch_requests') AS t")["t"]:
        print("seat_watch_requests does not exist yet: run python -m advisor.services.seat_monitor --init")
        return
    rows = db.fetch_all("""SELECT s.student_number, s.email, w.course_code, w.term, w.status, w.delivery_mode, w.attempts
                           FROM seat_watch_requests w JOIN students s ON s.id=w.student_id
                           ORDER BY w.requested_at""")
    print(f"alert requests: {len(rows)}")
    for r in rows:
        print(f"  {r['student_number']} {r['course_code']} {r['term']} {r['status']} "
              f"mode={r['delivery_mode'] or '-'} attempts={r['attempts']}")


def fill(codes: list[str]) -> None:
    where, p = _scope(codes)
    with db.transaction() as cur:
        cur.execute(f"""CREATE TABLE IF NOT EXISTS {BACKUP} (
                            section_id INT PRIMARY KEY REFERENCES course_sections(id) ON DELETE CASCADE,
                            enrolled_count INT NOT NULL)""")
        # the first fill keeps the true original counts; later fills never overwrite them
        cur.execute(f"""INSERT INTO {BACKUP}(section_id, enrolled_count)
                        SELECT id, enrolled_count FROM course_sections WHERE {where}
                        ON CONFLICT (section_id) DO NOTHING""", p)
        cur.execute(f"UPDATE course_sections SET enrolled_count = capacity WHERE {where}", p)
        print(f"filled {cur.rowcount} open sections in {p['t']}" + (f" ({', '.join(p['c'])})" if codes else " (all courses)"))


def free(codes: list[str]) -> None:
    where, p = _scope(codes)
    with db.transaction() as cur:
        # one seat in the first section of every course that is completely full
        cur.execute(f"""UPDATE course_sections cs SET enrolled_count = cs.enrolled_count - 1
                        FROM (SELECT DISTINCT ON (course_code) id FROM course_sections
                              WHERE {where} AND enrolled_count > 0
                                AND course_code IN (SELECT course_code FROM course_sections WHERE {where}
                                                    GROUP BY course_code HAVING bool_and(enrolled_count >= capacity))
                              ORDER BY course_code, section_code) one
                        WHERE cs.id = one.id""", p)
        print(f"freed one seat in {cur.rowcount} full course(s); the worker will notice on its next scan")


def reset(codes: list[str]) -> None:
    if not db.fetch_one(f"SELECT to_regclass('public.{BACKUP}') AS t")["t"]:
        print("nothing to reset (no backup table)")
        return
    with db.transaction() as cur:
        # back to the saved counts, but never below the seats really held by saved registrations
        cur.execute(f"""UPDATE course_sections cs
                        SET enrolled_count = LEAST(cs.capacity, GREATEST(b.enrolled_count,
                            (SELECT count(*) FROM registration_items i JOIN registrations r ON r.id=i.registration_id
                             WHERE i.section_id = cs.id AND r.status='ACTIVE')))
                        FROM {BACKUP} b WHERE b.section_id = cs.id""")
        print(f"restored {cur.rowcount} sections")
        cur.execute(f"DROP TABLE {BACKUP}")


if __name__ == "__main__":
    action = sys.argv[1] if len(sys.argv) > 1 else "show"
    actions = {"show": show, "fill": fill, "free": free, "reset": reset}
    if action not in actions:
        sys.exit(__doc__)
    actions[action](sys.argv[2:])

