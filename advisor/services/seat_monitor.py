"""Independent course-seat watch worker. Run: python -m advisor.services.seat_monitor.
No LLM, no automatic enrollment, no writes to course_sections.
"""
from __future__ import annotations

import argparse
import logging
import os
import smtplib
import ssl
import time
from email.message import EmailMessage
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
# Load local configuration before advisor.config is imported by db.
from dotenv import load_dotenv
load_dotenv(ROOT / '.env')

from .. import db
from . import registration

LOG = logging.getLogger('seat_monitor')

# One request per student/course/term; explicitly re-requesting after an alert
# re-arms it, but clicking twice while pending does not reset the queue.
UPSERT = """
INSERT INTO seat_watch_requests(student_id, term, course_code)
VALUES (%(sid)s, %(term)s, %(course)s)
ON CONFLICT (student_id, term, course_code) DO UPDATE SET
    status = 'PENDING', requested_at = now(), notified_at = NULL,
    delivery_mode = NULL, attempts = 0, next_attempt_at = now()
WHERE seat_watch_requests.status <> 'PENDING'
"""
ALREADY_REGISTERED = """
EXISTS (SELECT 1 FROM registrations r JOIN registration_items i ON i.registration_id=r.id
        WHERE r.student_id=w.student_id AND r.term=w.term AND r.status='ACTIVE'
        AND i.course_code=w.course_code)
"""
CANCEL = f"""
UPDATE seat_watch_requests w SET status='CANCELLED'
WHERE w.status='PENDING' AND (NOT (w.term = ANY(%(terms)s)) OR
    {ALREADY_REGISTERED} OR NOT EXISTS (
        SELECT 1 FROM students s WHERE s.id=w.student_id AND s.status='ACTIVE') OR
    NOT EXISTS (SELECT 1 FROM courses c WHERE c.code=w.course_code AND c.is_active))
"""
CANDIDATE = f"""
SELECT w.id, w.term, w.course_code, w.attempts, s.email, c.name_en,
       a.sections, a.free_seats
FROM seat_watch_requests w
JOIN students s ON s.id=w.student_id
JOIN courses c ON c.code=w.course_code
JOIN LATERAL (
    SELECT string_agg(cs.section_code, ', ' ORDER BY cs.section_code) AS sections,
           sum(cs.capacity-cs.enrolled_count) AS free_seats
    FROM course_sections cs WHERE cs.term=w.term AND cs.course_code=w.course_code
      AND cs.status='OPEN' AND cs.enrolled_count < cs.capacity
) a ON a.free_seats > 0
WHERE w.status='PENDING' AND w.next_attempt_at <= now()
  AND w.term = ANY(%(terms)s) AND s.status='ACTIVE' AND c.is_active
  AND NOT ({ALREADY_REGISTERED})
ORDER BY w.requested_at, w.id LIMIT 1 FOR UPDATE OF w SKIP LOCKED
"""


def initialize() -> None:
    with db.transaction() as cur:
        # Serialize concurrent worker startups.
        cur.execute('SELECT pg_advisory_xact_lock(12012026)')
        cur.execute((ROOT / 'migration_v12_seat_watch.sql').read_text(encoding='utf-8'))


def request_watch(student_id: int, term: str, course_code: str) -> dict:
    """Explicit student request, not a side effect of read-only validation.
    Only a course whose OPEN sections are all full can be watched; otherwise the student
    should simply register now."""
    term, course_code = term.strip().upper(), course_code.strip().upper()
    if term not in registration.registration_terms():
        raise ValueError('هذا الفصل غير مفتوح للتسجيل.')
    options = registration.get_registration_options(student_id, term)
    if options.get('error'):
        raise ValueError(options['error'])
    course = next((c for c in options['courses'] if c['code'] == course_code), None)
    open_sections = [s for s in (course or {}).get('sections', []) if s['status'] == 'OPEN']
    if not course or not open_sections:
        raise ValueError('اختر مقررًا مسموحًا لك تسجيله وله شعبة مفتوحة واحدة على الأقل.')
    if any(int(s['seats_available']) > 0 for s in open_sections):
        raise ValueError('توجد مقاعد متاحة الآن في هذا المقرر؛ سجّله مباشرة بدل طلب تنبيه.')
    with db.transaction() as cur:
        cur.execute("SELECT email, status FROM students WHERE id=%(sid)s", {'sid': student_id})
        student = cur.fetchone()
        if not student or student['status'] != 'ACTIVE':
            raise ValueError('طلبات التنبيه متاحة للطلاب النشطين فقط.')
        if not valid_address(student['email']):
            raise ValueError('لا يوجد بريد إلكتروني صالح مسجل لهذا الطالب.')
        cur.execute("""SELECT 1 FROM registrations r JOIN registration_items i ON i.registration_id=r.id
                       WHERE r.student_id=%(sid)s AND r.term=%(term)s AND r.status='ACTIVE'
                       AND i.course_code=%(course)s""", {'sid': student_id, 'term': term, 'course': course_code})
        if cur.fetchone():
            raise ValueError('أنت مسجل بالفعل في هذا المقرر.')
        cur.execute(UPSERT, {'sid': student_id, 'term': term, 'course': course_code})
    return {'ok': True, 'course_code': course_code, 'term': term,
            'message': 'تم تسجيل طلب التنبيه. سيصلك بريد عند توفر مقعد في هذا المقرر.'}


def list_watches(student_id: int) -> list[dict]:
    """The student's own requests, newest first (no other student's data)."""
    return db.fetch_all("""SELECT w.id, w.term, w.course_code, c.name_en AS course_name, w.status,
                                  w.requested_at, w.notified_at
                           FROM seat_watch_requests w JOIN courses c ON c.code = w.course_code
                           WHERE w.student_id = %(sid)s ORDER BY w.requested_at DESC, w.id DESC""",
                        {'sid': student_id})


def cancel_watch(student_id: int, watch_id: int) -> bool:
    """Cancel one of the student's own PENDING requests. Returns False if there was nothing to cancel."""
    with db.transaction() as cur:
        cur.execute("""UPDATE seat_watch_requests SET status='CANCELLED'
                       WHERE id=%(id)s AND student_id=%(sid)s AND status='PENDING'""",
                    {'id': watch_id, 'sid': student_id})
        return cur.rowcount == 1


def valid_address(value: str | None) -> bool:
    if not value or any(x.isspace() for x in value) or value.count('@') != 1:
        return False
    local, domain = value.split('@')
    return bool(local and '.' in domain and not domain.startswith('.') and not domain.endswith('.'))


def make_message(row: dict, sender: str, recipient: str) -> EmailMessage:
    msg = EmailMessage()
    msg['From'], msg['To'] = sender, recipient
    msg['Subject'] = f"Seat available: {row['course_code']} ({row['term']})"
    msg.set_content(
        f"A seat is now available in {row['course_code']} - {row['name_en']}.\n"
        f"Term: {row['term']}\nOpen sections with free seats: {row['sections']}\n"
        f"Free seats at the time of checking: {row['free_seats']}\n\n"
        "Please sign in to the Academic Advisor and register if you are still eligible.\n"
        "This alert does not reserve a seat or bypass any registration rules.\n"
        "Seats may fill before you register.\n")
    return msg


class EmailSender:
    def __init__(self):
        self.mode = os.getenv('MONITOR_EMAIL_MODE', 'smtp').strip().lower()
        self.override = os.getenv('MONITOR_TEST_RECIPIENT', '').strip()
        if self.mode not in ('console', 'smtp'):
            raise ValueError('MONITOR_EMAIL_MODE must be console or smtp.')
        if self.mode == 'smtp':
            self.host = os.getenv('SMTP_HOST', 'smtp.gmail.com')
            self.port = int(os.getenv('SMTP_PORT', '587'))
            self.user = os.getenv('SMTP_USER', '').strip()
            self.password = ''.join(os.getenv('SMTP_PASSWORD', '').split())
            self.sender = os.getenv('SMTP_FROM', '').strip() or self.user
            if not self.user or not self.password or not valid_address(self.sender):
                raise ValueError('Set SMTP_USER, SMTP_PASSWORD and a valid sender.')
            if self.override and not valid_address(self.override):
                raise ValueError('Invalid MONITOR_TEST_RECIPIENT.')
            if not self.override and os.getenv('MONITOR_ALLOW_REAL_RECIPIENTS', '').lower() != 'true':
                raise ValueError('Set MONITOR_TEST_RECIPIENT for tests, or explicitly enable real recipients.')

    def send(self, row: dict) -> None:
        if not valid_address(row['email']):
            raise ValueError('Student email is missing or invalid.')
        if self.mode == 'console':
            # Simulate successful delivery; no personal email addresses in logs.
            LOG.info('DEMO EMAIL: request=%s course=%s term=%s sections=%s free_seats=%s',
                     row['id'], row['course_code'], row['term'], row['sections'], row['free_seats'])
            return
        msg = make_message(row, self.sender, self.override or row['email'])
        self.deliver(msg)

    def deliver(self, msg: EmailMessage) -> None:
        if self.mode != 'smtp':
            raise ValueError('Real email requires MONITOR_EMAIL_MODE=smtp.')
        context = ssl.create_default_context()
        # Gmail-style SMTP: 587 = STARTTLS, 465 = implicit TLS. Never plaintext.
        if self.port == 465:
            with smtplib.SMTP_SSL(self.host, self.port, timeout=15, context=context) as smtp:
                smtp.login(self.user, self.password)
                refused = smtp.send_message(msg)
                if refused:
                    raise smtplib.SMTPRecipientsRefused(refused)
        else:
            with smtplib.SMTP(self.host, self.port, timeout=15) as smtp:
                smtp.ehlo()
                smtp.starttls(context=context)
                smtp.ehlo()
                smtp.login(self.user, self.password)
                refused = smtp.send_message(msg)
                if refused:
                    raise smtplib.SMTPRecipientsRefused(refused)


def scan_once(sender: EmailSender, batch_size: int = 50) -> dict:
    """Poll live counts and process at most batch_size requests. No stale event queue.
    SMTP + PostgreSQL cannot guarantee exactly-once delivery after a process crash.
    Row locks prevent ordinary concurrent duplicates; failed sends retry with backoff.
    """
    open_terms = registration.registration_terms()
    counts = {'notified': 0, 'failed': 0, 'cancelled': 0}
    with db.transaction() as cur:
        cur.execute(CANCEL, {'terms': open_terms})
        counts['cancelled'] = cur.rowcount
    for _ in range(batch_size):
        with db.transaction() as cur:
            cur.execute(CANDIDATE, {'terms': open_terms})
            row = cur.fetchone()
            if row is None:
                break
            try:
                sender.send(row)
            except Exception as exc:
                delay = min(3600, 60 * 2 ** min(int(row['attempts']), 6))
                cur.execute("""UPDATE seat_watch_requests SET attempts=attempts+1,
                               next_attempt_at=now() + %(delay)s * interval '1 second' WHERE id=%(id)s""",
                            {'delay': delay, 'id': row['id']})
                counts['failed'] += 1
                LOG.warning('Delivery failed: request=%s error=%s smtp_code=%s retry_seconds=%s', row['id'], type(exc).__name__, getattr(exc, 'smtp_code', '-'), delay)
            else:
                cur.execute("""UPDATE seat_watch_requests SET status='NOTIFIED', notified_at=now(),
                               delivery_mode=%(mode)s, attempts=attempts+1 WHERE id=%(id)s""",
                            {'mode': sender.mode, 'id': row['id']})
                counts['notified'] += 1
                LOG.info('Alert processed: request=%s mode=%s', row['id'], sender.mode)
    return counts


def test_email(sender: EmailSender, recipient: str) -> None:
    """Standalone live SMTP check: no database, no waitlist modifications."""
    if not valid_address(recipient):
        raise ValueError('Provide a valid email address.')
    if sender.mode != 'smtp':
        raise ValueError('Set MONITOR_EMAIL_MODE=smtp before testing.')
    msg = EmailMessage()
    msg['From'], msg['To'] = sender.sender, recipient
    msg['Subject'] = 'Academic Advisor - Gmail SMTP test'
    msg.set_content('Gmail SMTP accepted this test message from your Academic Advisor monitoring service.\nNo registration was changed.')
    sender.deliver(msg)
    LOG.info('SMTP accepted test email. Check your Inbox and Spam folders.')


def main() -> None:
    # Local execution uses a dedicated private settings file; Docker injects it
    # into the monitor container directly. Local monitoring settings win over legacy .env entries.
    load_dotenv(ROOT / '.env.monitoring', override=True)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--init', action='store_true', help='Apply additive migration and exit')
    parser.add_argument('--once', action='store_true', help='Check seats once and exit')
    parser.add_argument('--status', action='store_true', help='Print request counts and delivery modes, without student data')
    parser.add_argument('--test-email', metavar='RECIPIENT', help='Send a real test email without connecting to PostgreSQL')
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format='%(asctime)s %(levelname)s %(message)s')
    if args.test_email:
        try:
            # The explicit test recipient is sufficient authorization for this one email.
            os.environ['MONITOR_TEST_RECIPIENT'] = args.test_email
            test_email(EmailSender(), args.test_email)
        except smtplib.SMTPAuthenticationError as exc:
            parser.exit(1, f'Gmail authentication failed ({exc.smtp_code}). Check SMTP_USER and the Google App Password.\n')
        except smtplib.SMTPResponseException as exc:
            parser.exit(1, f'SMTP rejected the message/connection (code {exc.smtp_code}). Check Gmail account and SMTP settings.\n')
        except (OSError, ValueError, smtplib.SMTPException) as exc:
            parser.exit(1, f'SMTP test failed: {type(exc).__name__}. Check .env.monitoring, recipient and outbound port 465/587.\n')
        return
    initialize()
    if args.init:
        LOG.info('Seat monitoring migration ready.')
        return
    if args.status:
        rows = db.fetch_all("SELECT status, coalesce(delivery_mode, '-') AS mode, count(*) AS requests FROM seat_watch_requests GROUP BY status, delivery_mode ORDER BY status, mode")
        for row in rows:
            print(row)
        if not rows:
            print('No alert requests yet.')
        return
    sender = EmailSender()
    interval = max(5, int(os.getenv('MONITOR_INTERVAL_SECONDS', '60')))
    LOG.info('Monitoring started: interval=%ss mode=%s', interval, sender.mode)
    while True:
        try:
            LOG.info('Monitoring scan: %s', scan_once(sender))
        except Exception as exc:
            LOG.error('Scan failed: %s', type(exc).__name__)
            if args.once:
                raise
        if args.once:
            break
        time.sleep(interval)


if __name__ == '__main__':
    main()

