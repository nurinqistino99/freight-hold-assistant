"""Part 8: the background worker.  Run in its own terminal:  python src/worker.py

Every few seconds it:
  1. reads new Telegram messages (simulator or the real Telegram: TELEGRAM_API_BASE) -> tickets
     * the update id is UNIQUE in the database, so a message can never become two tickets
     * the read position (offset) is saved only after the ticket is stored, so nothing is lost
  2. drafts replies for NEW tickets (drafter.py)
  3. sends APPROVED replies; a reply is marked SENDING before the call, so after a crash it is
     never sent twice (a stuck SENDING becomes SEND_UNCERTAIN for a person to check)
  4. emails ONE reminder per draft that waits longer than REVIEW_REMINDER_MINUTES; the time of the
     reminder is stored in the database, so a restart does not send it again
"""
import json
import smtplib
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage

import db
from config import settings
from drafter import Context, process_new_tickets
from gateway import PrivacyGateway

APP_URL = "http://127.0.0.1:8000"


def telegram(method: str, **params) -> dict:
    url = f"{settings.telegram_api_base.rstrip('/')}/bot{settings.telegram_token}/{method}"
    data = urllib.parse.urlencode(params).encode()
    with urllib.request.urlopen(url, data=data, timeout=30) as response:
        return json.loads(response.read())


def get_setting(conn, key: str, default: str) -> str:
    row = conn.execute("SELECT value FROM settings_kv WHERE key=?", (key,)).fetchone()
    return row["value"] if row else default


def poll_telegram(gateway: PrivacyGateway) -> int:
    with db.transaction() as conn:
        offset = int(get_setting(conn, "telegram_offset", "0"))
    result = telegram("getUpdates", offset=offset, timeout=10)
    stored = 0
    for update in result.get("result", []):
        message = update.get("message") or {}
        text, chat = message.get("text", ""), str(message.get("chat", {}).get("id", ""))
        with db.transaction() as conn:
            if text and chat and not text.startswith("/"):
                link = conn.execute("SELECT party_id FROM chat_links WHERE chat_id=?", (chat,)).fetchone()
                masked = gateway.mask(text, source="telegram").text
                cur = conn.execute("""INSERT OR IGNORE INTO tickets (update_id, chat_id, party_id, raw_text, masked_text,
                                      status, created_at, updated_at) VALUES (?,?,?,?,?, 'NEW', ?, ?)""",
                                   (update["update_id"], chat, link["party_id"] if link else None, text[:4000],
                                    masked[:4000], db.now(), db.now()))
                if cur.rowcount:
                    stored += 1
                    db.audit(conn, "telegram", "ticket_create", cur.lastrowid, f"chat {chat}")
            # move the offset only after the ticket is safely stored
            conn.execute("INSERT OR REPLACE INTO settings_kv VALUES ('telegram_offset', ?)", (str(update["update_id"] + 1),))
    return stored


def send_approved() -> int:
    with db.transaction() as conn:
        rows = [dict(r) for r in conn.execute("SELECT * FROM tickets WHERE status='APPROVED' ORDER BY id LIMIT 10")]
        for row in rows:      # claim them first: a second worker or a crash can never send twice
            conn.execute("UPDATE tickets SET status='SENDING', updated_at=? WHERE id=? AND status='APPROVED'",
                         (db.now(), row["id"]))
    sent = 0
    for row in rows:
        try:
            telegram("sendMessage", chat_id=row["chat_id"], text=row["final_text"])
            with db.transaction() as conn:
                conn.execute("UPDATE tickets SET status='SENT', sent_at=?, updated_at=? WHERE id=?", (db.now(), db.now(), row["id"]))
                db.audit(conn, "system", "sent", row["id"])
            sent += 1
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            with db.transaction() as conn:
                attempts = row["send_attempts"] + 1
                status = "APPROVED" if attempts < 5 else "SEND_FAILED"
                conn.execute("UPDATE tickets SET status=?, send_attempts=?, updated_at=? WHERE id=?",
                             (status, attempts, db.now(), row["id"]))
                db.audit(conn, "system", "send_retry" if status == "APPROVED" else "send_failed", row["id"], type(exc).__name__)
    return sent


def recover_after_crash() -> None:
    """A reply left in SENDING may or may not have reached the customer: a person checks it."""
    with db.transaction() as conn:
        stuck = conn.execute("SELECT id FROM tickets WHERE status='SENDING'").fetchall()
        for row in stuck:
            conn.execute("UPDATE tickets SET status='SEND_UNCERTAIN', updated_at=? WHERE id=?", (db.now(), row["id"]))
            db.audit(conn, "system", "send_uncertain", row["id"], "worker restarted while sending")


def send_reminders() -> int:
    limit = datetime.now(timezone.utc) - timedelta(minutes=settings.review_reminder_minutes)
    with db.transaction() as conn:
        due = conn.execute("""SELECT * FROM tickets WHERE status IN ('PENDING_REVIEW','MANUAL_REPLY')
                              AND reminder_sent_at IS NULL AND created_at < ?""", (limit.isoformat(timespec="seconds"),)).fetchall()
        supervisors = [r["email"] for r in conn.execute("SELECT email FROM users WHERE role='supervisor' AND active=1 AND email<>''")]
        ops = {r["username"]: r["email"] for r in conn.execute("SELECT username, email FROM users WHERE role='ops' AND active=1 AND email<>''")}
    sent = 0
    for ticket in due:
        reviewers = [ops[ticket["assigned_to"]]] if ticket["assigned_to"] in ops else list(ops.values())
        recipients = sorted(set(reviewers + supervisors))
        if not recipients:
            continue
        message = EmailMessage()
        message["Subject"] = f"Reminder: ticket #{ticket['id']} waits for review"
        message["From"] = "freight-hold-assistant@selatbestari.example"
        message["To"] = ", ".join(recipients)
        # No customer data in the email: only the ticket number and a link (README 4.5).
        message.set_content(f"Ticket #{ticket['id']} has waited more than {settings.review_reminder_minutes} minutes "
                            f"for review.\nOpen it: {APP_URL}/tickets/{ticket['id']}\n")
        try:
            with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=10) as smtp:
                smtp.send_message(message)
        except OSError:
            continue                                      # try again next round
        with db.transaction() as conn:
            conn.execute("UPDATE tickets SET reminder_sent_at=? WHERE id=?", (db.now(), ticket["id"]))
            db.audit(conn, "system", "reminder_email", ticket["id"], f"{len(recipients)} recipient(s)")
        sent += 1
    return sent


def main() -> None:
    db.init()
    recover_after_crash()
    ctx = Context()
    print(f"Worker running. Telegram: {settings.telegram_api_base}  reminder after {settings.review_reminder_minutes} min. Ctrl+C to stop.")
    while True:
        try:
            new = poll_telegram(ctx.gateway)
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            print(f"   Telegram not reachable ({type(exc).__name__}); retrying.")
            new = 0
            time.sleep(5)
        drafted = process_new_tickets(ctx)
        sent = send_approved()
        reminded = send_reminders()
        if new or drafted or sent or reminded:
            print(f"   {datetime.now():%H:%M:%S} new {new}, drafted {drafted}, sent {sent}, reminders {reminded}")
        time.sleep(2)


if __name__ == "__main__":
    main()