"""Gmail seat alerts: unit tests (no network, no database) + one end-to-end run on the demo PostgreSQL.

    python -m unittest tests.test_seat_monitor -v
"""
import os
import smtplib
import unittest
from unittest import mock

import pgshim  # noqa: F401
from advisor.services import seat_monitor as M

SMTP_ENV = {"MONITOR_EMAIL_MODE": "smtp", "SMTP_HOST": "smtp.gmail.com", "SMTP_PORT": "465",
            "SMTP_USER": "sender@gmail.com", "SMTP_PASSWORD": "abcd efgh ijkl mnop",
            "SMTP_FROM": "", "MONITOR_TEST_RECIPIENT": "me@gmail.com", "MONITOR_ALLOW_REAL_RECIPIENTS": "false"}
ROW = {"id": 7, "term": "2026-SPRING", "course_code": "CCE452", "name_en": "Some Course", "sections": "S1",
       "free_seats": 1, "attempts": 0, "email": "student@gmail.com"}


class Addresses(unittest.TestCase):
    def test_valid_and_invalid(self):
        self.assertTrue(M.valid_address("a.b@gmail.com"))
        for bad in (None, "", "a b@gmail.com", "no-at.com", "a@@b.com", "a@gmail", "a@.com", "@gmail.com"):
            self.assertFalse(M.valid_address(bad), bad)


class Sender(unittest.TestCase):
    def sender(self, **over):
        with mock.patch.dict(os.environ, {**SMTP_ENV, **over}, clear=False):
            return M.EmailSender()

    def test_password_spaces_removed_and_from_defaults_to_user(self):
        s = self.sender()
        self.assertEqual(s.password, "abcdefghijklmnop")
        self.assertEqual(s.sender, "sender@gmail.com")

    def test_real_recipients_need_explicit_switch(self):
        with self.assertRaises(ValueError):
            self.sender(MONITOR_TEST_RECIPIENT="")
        self.assertEqual(self.sender(MONITOR_TEST_RECIPIENT="", MONITOR_ALLOW_REAL_RECIPIENTS="true").override, "")

    def test_missing_password_rejected(self):
        with self.assertRaises(ValueError):
            self.sender(SMTP_PASSWORD="")

    def test_override_recipient_used(self):
        s = self.sender()
        with mock.patch.object(s, "deliver") as deliver:
            s.send(ROW)
        self.assertEqual(deliver.call_args[0][0]["To"], "me@gmail.com")

    def test_message_text(self):
        msg = M.make_message(ROW, "sender@gmail.com", "me@gmail.com")
        self.assertIn("CCE452", msg["Subject"])
        self.assertIn("does not reserve a seat", msg.get_content())

    def test_port_465_uses_ssl_and_587_uses_starttls(self):
        msg = M.make_message(ROW, "sender@gmail.com", "me@gmail.com")
        with mock.patch.object(smtplib, "SMTP_SSL") as ssl_cls:
            ssl_cls.return_value.__enter__.return_value.send_message.return_value = {}
            self.sender().deliver(msg)
        ssl_cls.assert_called_once()
        with mock.patch.object(smtplib, "SMTP") as plain_cls:
            smtp = plain_cls.return_value.__enter__.return_value
            smtp.send_message.return_value = {}
            self.sender(SMTP_PORT="587").deliver(msg)
        smtp.starttls.assert_called_once()

    def test_falls_back_to_587_when_465_is_cut_off(self):
        msg = M.make_message(ROW, "sender@gmail.com", "me@gmail.com")
        with mock.patch.object(smtplib, "SMTP_SSL", side_effect=smtplib.SMTPServerDisconnected("closed")), \
                mock.patch.object(smtplib, "SMTP") as plain_cls:
            smtp = plain_cls.return_value.__enter__.return_value
            smtp.send_message.return_value = {}
            self.sender().deliver(msg)
        smtp.starttls.assert_called_once()
        smtp.send_message.assert_called_once()

    def test_wrong_password_is_not_retried_on_other_port(self):
        msg = M.make_message(ROW, "sender@gmail.com", "me@gmail.com")
        with mock.patch.object(smtplib, "SMTP_SSL") as ssl_cls, mock.patch.object(smtplib, "SMTP") as plain_cls:
            ssl_cls.return_value.__enter__.return_value.login.side_effect = smtplib.SMTPAuthenticationError(535, b"bad")
            with self.assertRaises(smtplib.SMTPAuthenticationError):
                self.sender().deliver(msg)
        plain_cls.assert_not_called()

    def test_console_mode_sends_nothing(self):
        with mock.patch.dict(os.environ, {"MONITOR_EMAIL_MODE": "console"}):
            s = M.EmailSender()
        with mock.patch.object(smtplib, "SMTP_SSL") as ssl_cls, mock.patch.object(smtplib, "SMTP") as plain_cls:
            s.send(ROW)
        ssl_cls.assert_not_called()
        plain_cls.assert_not_called()


try:
    from advisor import db
    db.fetch_one("SELECT 1 AS ok")
    DB_READY = db.fetch_one("SELECT to_regclass('public.registrations') AS t")["t"] is not None
except Exception:
    DB_READY = False


@unittest.skipUnless(DB_READY, "needs the demo PostgreSQL database (python setup_db.py)")
class EndToEnd(unittest.TestCase):
    STUDENT, COURSE = "20223003", "CCE452"

    def setUp(self):
        from scripts import seat_demo
        self.demo = seat_demo
        M.initialize()
        self.sid = db.fetch_one("SELECT id FROM students WHERE student_number=%(n)s", {"n": self.STUDENT})["id"]
        self.term = M.registration.registration_terms()[0]
        db_clean(self.sid)
        seat_demo.reset([])
        with mock.patch.dict(os.environ, {"MONITOR_EMAIL_MODE": "console"}):
            self.sender = M.EmailSender()

    def tearDown(self):
        self.demo.reset([])
        db_clean(self.sid)

    def status(self):
        row = db.fetch_one("""SELECT status, delivery_mode FROM seat_watch_requests
                              WHERE student_id=%(s)s AND course_code=%(c)s""", {"s": self.sid, "c": self.COURSE})
        return row and (row["status"], row["delivery_mode"])

    def test_request_refused_while_seats_are_free(self):
        with self.assertRaises(ValueError):
            M.request_watch(self.sid, self.term, self.COURSE)

    def test_full_course_then_free_seat_sends_once(self):
        self.demo.fill([])
        out = M.request_watch(self.sid, self.term, self.COURSE)
        self.assertTrue(out["ok"])
        self.assertEqual(M.scan_once(self.sender)["notified"], 0)  # still full
        self.assertEqual(self.status(), ("PENDING", None))
        self.demo.free([])
        with mock.patch.object(self.sender, "send", wraps=self.sender.send) as send:
            self.assertEqual(M.scan_once(self.sender)["notified"], 1)
            self.assertEqual(M.scan_once(self.sender)["notified"], 0)  # never twice
        self.assertEqual(send.call_count, 1)
        self.assertEqual(self.status(), ("NOTIFIED", "console"))
        self.assertEqual(M.list_watches(self.sid)[0]["status"], "NOTIFIED")

    def test_cancel_own_pending_request(self):
        self.demo.fill([])
        M.request_watch(self.sid, self.term, self.COURSE)
        watch_id = M.list_watches(self.sid)[0]["id"]
        self.assertTrue(M.cancel_watch(self.sid, watch_id))
        self.assertFalse(M.cancel_watch(self.sid, watch_id))
        self.assertEqual(self.status(), ("CANCELLED", None))


def db_clean(student_id):
    with db.transaction() as cur:
        cur.execute("DELETE FROM seat_watch_requests WHERE student_id=%(s)s", {"s": student_id})


if __name__ == "__main__":
    unittest.main()

