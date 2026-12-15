/* =====================================================================
   v12: Gmail seat alerts (course-level waiting requests).
   Additive and safe to run more than once: it never drops or resets data.
   The worker (python -m advisor.services.seat_monitor) reads this table,
   checks live seat counts and sends one e-mail per request.
   ===================================================================== */
CREATE TABLE IF NOT EXISTS seat_watch_requests (
    id              SERIAL PRIMARY KEY,
    student_id      INT NOT NULL REFERENCES students(id) ON DELETE CASCADE,
    term            VARCHAR(20) NOT NULL REFERENCES terms(code),
    course_code     VARCHAR(20) NOT NULL REFERENCES courses(code),
    status          VARCHAR(10) NOT NULL DEFAULT 'PENDING'
                    CHECK (status IN ('PENDING', 'NOTIFIED', 'CANCELLED')),
    requested_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    notified_at     TIMESTAMPTZ,
    delivery_mode   VARCHAR(10) CHECK (delivery_mode IN ('smtp', 'console')),
    attempts        INT NOT NULL DEFAULT 0 CHECK (attempts >= 0),
    next_attempt_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (student_id, term, course_code)
);

/* The worker only looks at waiting requests that are due */
CREATE INDEX IF NOT EXISTS idx_seat_watch_due
    ON seat_watch_requests (next_attempt_at)
    WHERE status = 'PENDING';

