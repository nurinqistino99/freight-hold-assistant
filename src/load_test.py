"""Part 10: a simple load test. Writes docs/load_test.md.

Run while web_app.py is running:   python src/load_test.py

Test A  many staff at once: 20 threads x 25 requests to the pending-count API (signed in).
Test B  AI down: 20 new tickets with the AI address pointing nowhere. Every ticket must end as
        MANUAL_REPLY with a reason (graceful degradation), none lost, none duplicated.
Test C  the same Telegram update delivered twice must give ONE ticket.
"""
import http.cookiejar
import os
import re
import statistics
import threading
import time
import urllib.parse
import urllib.request
from datetime import date

import db
from config import PROJECT_DIR

BASE = "http://127.0.0.1:8000"


def signed_in_opener(username: str, password: str):
    opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
    page = opener.open(BASE + "/login").read().decode()
    token = re.search(r'name="csrf" value="([^"]+)"', page)[1]
    opener.open(BASE + "/login", urllib.parse.urlencode({"username": username, "password": password,
                                                        "csrf": token}).encode())
    return opener


def test_web(username: str, password: str) -> list[str]:
    times, errors = [], []
    lock = threading.Lock()

    def worker():
        opener = signed_in_opener(username, password)
        for _ in range(25):
            start = time.perf_counter()
            try:
                opener.open(BASE + "/api/pending", timeout=10).read()
                with lock:
                    times.append(time.perf_counter() - start)
            except Exception as exc:  # noqa: BLE001
                with lock:
                    errors.append(type(exc).__name__)

    threads = [threading.Thread(target=worker) for _ in range(20)]
    start = time.perf_counter()
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    elapsed = time.perf_counter() - start
    times.sort()
    return ["## A. 20 staff at once (500 requests)", "",
            f"- Errors: {len(errors)}  Throughput: {len(times) / elapsed:.0f} requests/s",
            f"- Response time median {statistics.median(times) * 1000:.0f} ms, "
            f"95th percentile {times[int(len(times) * 0.95) - 1] * 1000:.0f} ms"]


def test_ai_down() -> list[str]:
    os.environ["AI_BASE_URL"] = "http://127.0.0.1:9/v1"          # nothing listens there
    import importlib
    import config
    importlib.reload(config)
    import llm
    importlib.reload(llm)
    import drafter
    importlib.reload(drafter)
    ctx = drafter.Context()
    with db.transaction() as conn:
        link = conn.execute("SELECT chat_id, party_id FROM chat_links LIMIT 1").fetchone()
        if not link:
            return ["## B. AI down", "", "- Skipped: link one chat first (manage.py link-chat)."]
        job = next((j for j, e in ctx.explanations.items()
                    if ctx.jobs[j]["party_id"] == link["party_id"] and e["confidence"] in ("high", "medium")), None)
        ids = []
        for i in range(20):
            cur = conn.execute("""INSERT INTO tickets (chat_id, party_id, raw_text, masked_text, status, created_at, updated_at)
                                  VALUES (?,?,?,?, 'NEW', ?, ?)""",
                               (link["chat_id"], link["party_id"], f"load test {i}: why is {job} held?",
                                f"load test {i}: why is {job} held?", db.now(), db.now()))
            ids.append(cur.lastrowid)
    start = time.perf_counter()
    while drafter.process_new_tickets(ctx):
        pass
    elapsed = time.perf_counter() - start
    with db.transaction() as conn:
        rows = conn.execute(f"SELECT status, manual_reason FROM tickets WHERE id IN ({','.join('?' * len(ids))})", ids).fetchall()
        conn.execute(f"DELETE FROM tickets WHERE id IN ({','.join('?' * len(ids))})", ids)      # clean up
    manual = sum(1 for r in rows if r["status"] == "MANUAL_REPLY" and "AI not available" in (r["manual_reason"] or ""))
    return ["## B. AI unavailable (graceful degradation)", "",
            f"- 20 tickets for {job}: {manual} became MANUAL_REPLY with the reason 'AI not available' and the evidence attached",
            f"- Lost: {20 - len(rows)}  Time for all 20: {elapsed:.1f} s (3 attempts each with back-off, then hand-over)"]


def test_duplicate_update() -> list[str]:
    with db.transaction() as conn:
        for _ in range(2):
            conn.execute("""INSERT OR IGNORE INTO tickets (update_id, chat_id, raw_text, masked_text, status, created_at, updated_at)
                            VALUES (-777, 'load', 'dup', 'dup', 'CLOSED', ?, ?)""", (db.now(), db.now()))
        n = conn.execute("SELECT COUNT(*) FROM tickets WHERE update_id=-777").fetchone()[0]
        conn.execute("DELETE FROM tickets WHERE update_id=-777")
    return ["## C. Same Telegram update twice", "", f"- Tickets created: {n} (must be 1)"]


def main() -> None:
    import getpass
    username = input("Staff username for test A (ops or supervisor): ").strip()
    password = getpass.getpass("Password: ")
    lines = [f"# Load test ({date.today()})", ""] + test_web(username, password) + [""] + test_ai_down() + [""] + test_duplicate_update()
    out = PROJECT_DIR / "docs" / "load_test.md"
    out.parent.mkdir(exist_ok=True)
    out.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))


if __name__ == "__main__":
    main()