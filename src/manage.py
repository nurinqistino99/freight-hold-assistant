"""Part 7: command-line admin tasks.

  python src/manage.py redraft                           re-draft tickets that failed only because the AI was down
  python src/manage.py create-admin <username>              first admin (asks for a password; no defaults)
  python src/manage.py create-user <username> <role> <email> role: ops, supervisor or admin
  python src/manage.py whose-job <job_no>                    which customer (party id) owns a job
  python src/manage.py chat-ids-for <party_id>               Telegram chat ids on file for that customer
  python src/manage.py link-chat <chat_id> <party_id>        link a chat to a customer (admin task)
  python src/manage.py demo-pairs                            customers with a Telegram chat on file, and their jobs
  python src/manage.py test-ticket <chat_id> "<text>"        put a test message in, as if from Telegram
"""
import getpass
import sys

import db
from gateway import PrivacyGateway
from security import hash_password, password_problem


def create_admin(username: str) -> None:
    password = getpass.getpass("Password for the new admin: ")
    problem = password_problem(password)
    if problem:
        raise SystemExit(problem)
    if password != getpass.getpass("Again: "):
        raise SystemExit("The two passwords differ.")
    db.init()
    with db.transaction() as conn:
        if conn.execute("SELECT 1 FROM users WHERE username=?", (username,)).fetchone():
            raise SystemExit("That user exists.")
        conn.execute("INSERT INTO users (username, password_hash, role, created_at) VALUES (?,?,?,?)",
                     (username, hash_password(password), "admin", db.now()))
        db.audit(conn, "cli", "user_create", detail=f"{username} as admin")
    print(f"Admin {username} created. Sign in, then create the operations and supervisor users on the Users screen.")


def test_ticket(chat_id: str, text: str) -> None:
    db.init()
    masked = PrivacyGateway().mask(text, source="test-ticket").text
    with db.transaction() as conn:
        link = conn.execute("SELECT party_id FROM chat_links WHERE chat_id=?", (chat_id,)).fetchone()
        cur = conn.execute("""INSERT INTO tickets (chat_id, party_id, raw_text, masked_text, status, manual_reason,
                              created_at, updated_at) VALUES (?,?,?,?,?,?,?,?)""",
                           (chat_id, link["party_id"] if link else None, text, masked, "MANUAL_REPLY",
                            "test ticket: no draft yet (drafting comes in Part 8)", db.now(), db.now()))
        db.audit(conn, "cli", "ticket_create", cur.lastrowid, "test ticket")
    print(f"Ticket #{cur.lastrowid} created.")


def create_user(username: str, role: str, email: str) -> None:
    if role not in {"ops", "supervisor", "admin"}:
        raise SystemExit("role must be ops, supervisor or admin")
    password = getpass.getpass(f"Password for {username}: ")
    problem = password_problem(password)
    if problem:
        raise SystemExit(problem)
    db.init()
    with db.transaction() as conn:
        if conn.execute("SELECT 1 FROM users WHERE username=?", (username,)).fetchone():
            raise SystemExit("That user exists.")
        conn.execute("INSERT INTO users (username, password_hash, role, email, created_at) VALUES (?,?,?,?,?)",
                     (username, hash_password(password), role, email, db.now()))
        db.audit(conn, "cli-admin", "user_create", detail=f"{username} as {role}")
    print(f"User {username} ({role}) created.")


def whose_job(job_no: str) -> None:
    """Which customer (party) owns a job: party id and company name only."""
    import csv
    from config import settings
    jobs = {j["job_no"]: j for j in csv.DictReader(open(settings.data_dir / "masked" / "jobs.csv", encoding="utf-8"))}
    job = jobs.get(job_no.upper())
    if not job:
        raise SystemExit("No such job.")
    print(f"{job['job_no']} belongs to party {job['party_id']} ({job['customer_name_short']})")


def chat_ids_for(party_id: str) -> None:
    """The Telegram chat ids the company has on file for a customer (no names or phones shown)."""
    import csv
    from config import settings
    rows = [r for r in csv.DictReader(open(settings.company_dir / "telegram_contacts.csv", encoding="utf-8-sig"))
            if r["party_id"] == party_id]
    print("\n".join(f"chat id {r['chat_id']}" for r in rows) or "No chat on file for this customer.")


def link_chat(chat_id: str, party_id: str) -> None:
    db.init()
    with db.transaction() as conn:
        conn.execute("INSERT OR REPLACE INTO chat_links VALUES (?,?,?,?)", (chat_id, party_id, "cli-admin", db.now()))
        # Tickets this chat already sent: they now belong to the customer and are drafted again.
        conn.execute("UPDATE tickets SET party_id=?, status=CASE WHEN status='MANUAL_REPLY' THEN 'NEW' ELSE status END, "
                     "manual_reason=NULL WHERE chat_id=? AND party_id IS NULL", (party_id, chat_id))
        db.audit(conn, "cli-admin", "chat_link", detail=f"chat {chat_id} -> {party_id}")
    print(f"Chat {chat_id} linked to {party_id}.")


def demo_pairs() -> None:
    """Customers that have a Telegram chat on file, with a few of their jobs and the engine's cause.
    Shows chat id, party id, job numbers and cause codes only (no names, no phones)."""
    import csv
    import json
    from config import settings
    contacts = list(csv.DictReader(open(settings.company_dir / "telegram_contacts.csv", encoding="utf-8-sig")))
    jobs = list(csv.DictReader(open(settings.data_dir / "masked" / "jobs.csv", encoding="utf-8")))
    causes = {}
    path = settings.data_dir / "masked" / "explanations.jsonl"
    if path.exists():
        for line in open(path, encoding="utf-8"):
            item = json.loads(line)
            causes[item["job_no"]] = f"{item['primary_cause']} ({item['confidence']})"
    for contact in contacts:
        own = [j["job_no"] for j in jobs if j["party_id"] == contact["party_id"]][:3]
        if own:
            print(f"chat {contact['chat_id']}  party {contact['party_id']}  jobs: " +
                  ", ".join(f"{j} {causes.get(j, '')}" for j in own))


def redraft() -> None:
    """Tickets that became manual only because the AI was down go back to NEW, so the worker drafts them again."""
    with db.transaction() as conn:
        n = conn.execute("UPDATE tickets SET status='NEW', manual_reason=NULL, updated_at=? "
                         "WHERE status='MANUAL_REPLY' AND manual_reason LIKE 'AI not available%'", (db.now(),)).rowcount
        db.audit(conn, "system", "redraft", None, f"{n} ticket(s) back to NEW")
    print(f"{n} ticket(s) back to NEW. Keep the worker running: it drafts them on its next round.")


COMMANDS = {
    "redraft": (redraft, 0),
    "demo-pairs": (demo_pairs, 0),
    "create-admin": (create_admin, 1), "test-ticket": (test_ticket, 2), "create-user": (create_user, 3),
    "whose-job": (whose_job, 1), "chat-ids-for": (chat_ids_for, 1), "link-chat": (link_chat, 2),
}

if __name__ == "__main__":
    command = COMMANDS.get(sys.argv[1] if len(sys.argv) > 1 else "")
    if command and len(sys.argv) - 2 == command[1]:
        command[0](*sys.argv[2:])
    else:
        print(__doc__)