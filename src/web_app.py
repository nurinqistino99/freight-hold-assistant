"""Part 7: the staff web app.  Run:  python src/web_app.py   then open http://127.0.0.1:8000

Sign in, role-based screens (checked on the server), tickets, evidence, approve / edit /
reject, reassign, audit log, admin screens for users and Telegram chat links.
"""
import csv
import json
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

import uvicorn
from starlette.applications import Starlette
from starlette.middleware import Middleware
from starlette.middleware.sessions import SessionMiddleware
from starlette.responses import FileResponse, JSONResponse, PlainTextResponse, RedirectResponse
from starlette.routing import Route
from starlette.templating import Jinja2Templates

import db
from config import settings
from security import (ROLE_LABELS, can, clear_failures, csrf_token, current_user, hash_password, is_locked, password_problem,
                      record_failure, requires, verify_password)

templates = Jinja2Templates(directory=str(Path(__file__).parent / "templates"))
PENDING = ("PENDING_REVIEW", "MANUAL_REPLY")
STATUS_LABELS = {"NEW": "New", "PENDING_REVIEW": "Pending review", "MANUAL_REPLY": "Manual reply needed",
                 "APPROVED": "Approved", "SENDING": "Sending", "SENT": "Sent", "SEND_UNCERTAIN": "Send uncertain",
                 "SEND_FAILED": "Send failed", "REJECTED": "Rejected", "CLOSED": "Closed"}
PAGE_SIZE = 25
SHIPMENT_DETAIL_RE = re.compile(r"\b(?:IM|EX)26\d{4}\b|\b[A-Z]{4}\d{7,8}\b", re.I)   # job, container, B/L


def render(request, name: str, **context):
    user = current_user(request)
    context.update(request=request, user=user, csrf=csrf_token(request), can=lambda p: can(user, p),
                   role_label=ROLE_LABELS.get((user or {}).get("role"), ""), path=request.url.path,
                   status_labels=STATUS_LABELS, today=datetime.now().strftime("%A, %d %B %Y"))
    return templates.TemplateResponse(request, name, context)


def overdue(ticket) -> bool:
    if ticket["status"] not in PENDING:
        return False
    created = datetime.fromisoformat(ticket["created_at"])
    return datetime.now(timezone.utc) - created > timedelta(minutes=settings.review_reminder_minutes)


def visible_tickets_sql(user: dict) -> tuple[str, list]:
    """Operations staff see their own and unassigned tickets; supervisors see everything."""
    if can(user, "view_all_tickets"):
        return "1=1", []
    return "(assigned_to = ? OR assigned_to IS NULL)", [user["username"]]


def load_ticket(user: dict, ticket_id: int):
    where, params = visible_tickets_sql(user)
    with db.transaction() as conn:
        return conn.execute(f"SELECT * FROM tickets WHERE id = ? AND {where}", [ticket_id, *params]).fetchone()


_explanations: dict = {"mtime": 0, "data": {}}


def explanation(job_no: str | None) -> dict | None:
    path = settings.data_dir / "masked" / "explanations.jsonl"
    if not job_no or not path.exists():
        return None
    if path.stat().st_mtime != _explanations["mtime"]:
        _explanations["data"] = {json.loads(l)["job_no"]: json.loads(l) for l in open(path, encoding="utf-8")}
        _explanations["mtime"] = path.stat().st_mtime
    return _explanations["data"].get(job_no)


def parties() -> list[dict]:
    path = settings.data_dir / "masked" / "parties.csv"
    if not path.exists():
        return []
    with open(path, encoding="utf-8") as handle:
        return [p for p in csv.DictReader(handle) if p["party_type"] == "LOCAL"]


# ---------------------------------------------------------------- sign-in
async def login(request):
    if request.method == "GET":
        return render(request, "login.html", title="Sign in", error=None)
    form = await request.form()
    username, password = str(form.get("username", "")).strip(), str(form.get("password", ""))
    if is_locked(username):
        return render(request, "login.html", title="Sign in", error="Too many failed attempts. Try again in 5 minutes.")
    with db.transaction() as conn:
        row = conn.execute("SELECT * FROM users WHERE username = ? AND active = 1", (username,)).fetchone()
        if not row or not verify_password(password, row["password_hash"]):
            record_failure(username)
            db.audit(conn, username or "?", "login_failed")
            return render(request, "login.html", title="Sign in", error="Wrong username or password.")
        clear_failures(username)
        db.audit(conn, username, "login")
    request.session.clear()                                   # new session id after sign-in
    request.session["user"] = {"username": row["username"], "role": row["role"]}
    return RedirectResponse("/", status_code=303)


async def logout(request):
    request.session.clear()
    return RedirectResponse("/login", status_code=303)


async def home(request):
    """Role-based dashboard with real numbers from the database (nothing invented)."""
    user = current_user(request)
    if not user:
        return RedirectResponse("/login", status_code=303)
    with db.transaction() as conn:
        if user["role"] == "admin":
            roles = dict(conn.execute("SELECT role, COUNT(*) FROM users WHERE active=1 GROUP BY role").fetchall())
            stats = {"users": sum(roles.values()), "roles": roles,
                     "links": conn.execute("SELECT COUNT(*) FROM chat_links").fetchone()[0],
                     "unlinked": conn.execute("SELECT COUNT(DISTINCT chat_id) FROM tickets WHERE party_id IS NULL").fetchone()[0]}
            recent = conn.execute("SELECT * FROM audit WHERE action IN ('user_create','user_disable','user_enable','chat_link','chat_unlink') ORDER BY id DESC LIMIT 8").fetchall()
            return render(request, "dashboard_admin.html", stats=stats, recent=recent, title="Admin dashboard")
        where, params = visible_tickets_sql(user)
        rows = [dict(r) for r in conn.execute(f"SELECT * FROM tickets WHERE {where} ORDER BY id DESC", params)]
    counts = {status: sum(1 for r in rows if r["status"] == status) for status in STATUS_LABELS}
    stats = {"total": len(rows), "pending": counts["PENDING_REVIEW"], "manual": counts["MANUAL_REPLY"],
             "approved": counts["APPROVED"], "sent": counts["SENT"],
             "overdue": sum(1 for r in rows if overdue(r)), "counts": counts}
    return render(request, "dashboard.html", stats=stats, recent=rows[:6],
                  sent=[r for r in rows if r["status"] == "SENT"][:5],
                  overdue_list=[r for r in rows if overdue(r)][:5],
                  title="Supervisor dashboard" if user["role"] == "supervisor" else "Operations dashboard")


# ---------------------------------------------------------------- tickets
@requires("view_tickets")
async def tickets(request):
    user = current_user(request)
    q = request.query_params
    status, search, assignee = q.get("status", "all"), q.get("q", "").strip(), q.get("assignee", "")
    page = max(1, int(q.get("page", "1") or 1)) if q.get("page", "1").isdigit() else 1
    where, params = visible_tickets_sql(user)
    with db.transaction() as conn:
        everything = [dict(r) for r in conn.execute(f"SELECT * FROM tickets WHERE {where} ORDER BY id DESC", params)]
        staff = [r["username"] for r in conn.execute("SELECT username FROM users WHERE role IN ('ops','supervisor')")]
    counts = {s_: sum(1 for t in everything if t["status"] == s_) for s_ in STATUS_LABELS}
    items = everything
    if status == "pending":
        items = [t for t in items if t["status"] in PENDING]
    elif status == "overdue":
        items = [t for t in items if overdue(t)]
    elif status in STATUS_LABELS:
        items = [t for t in items if t["status"] == status]
    if assignee:
        items = [t for t in items if (t["assigned_to"] or "") == assignee]
    if search:     # ticket id, customer code, job number or the MASKED message (never the raw text)
        needle = search.lower().lstrip("#")
        items = [t for t in items if needle == str(t["id"]) or needle in (t["party_id"] or "").lower()
                 or needle in (t["job_no"] or "").lower() or needle in t["masked_text"].lower()]
    total_pages = max(1, -(-len(items) // PAGE_SIZE))
    page = min(page, total_pages)
    shown = [t | {"overdue": overdue(t)} for t in items[(page - 1) * PAGE_SIZE: page * PAGE_SIZE]]
    return render(request, "tickets.html", tickets=shown, status=status, counts=counts, total=len(everything),
                  overdue_count=sum(1 for t in everything if overdue(t)), q=search, assignee=assignee,
                  staff=staff if can(user, "view_all_tickets") else [], page=page, total_pages=total_pages,
                  found=len(items), title="Ticket Management")


@requires("view_tickets")
async def ticket_detail(request):
    user = current_user(request)
    ticket = load_ticket(user, int(request.path_params["ticket_id"]))
    if not ticket:
        return PlainTextResponse("404: no such ticket, or not yours.", status_code=404)
    with db.transaction() as conn:
        edits = conn.execute("SELECT * FROM ticket_edits WHERE ticket_id = ? ORDER BY at", (ticket["id"],)).fetchall()
        history = conn.execute("SELECT * FROM audit WHERE ticket_id = ? ORDER BY at", (ticket["id"],)).fetchall()
        staff = conn.execute("SELECT username FROM users WHERE role IN ('ops','supervisor') AND active = 1").fetchall()
    sources = json.loads(ticket["draft_sources"] or "[]")
    return render(request, "ticket.html", title=f"Ticket #{ticket['id']}", t=ticket, edits=edits, history=history, sources=sources,
                  staff=[s["username"] for s in staff], explain=explanation(ticket["job_no"]),
                  overdue=overdue(ticket))


@requires("approve")
async def ticket_approve(request):
    user = current_user(request)
    ticket = load_ticket(user, int(request.path_params["ticket_id"]))
    if not ticket or ticket["status"] not in PENDING:
        return PlainTextResponse("This ticket is not waiting for approval.", status_code=409)
    form = await request.form()
    final = str(form.get("final_text", "")).strip()
    if not final:
        return PlainTextResponse("The reply is empty.", status_code=400)
    # Shipment details go only to a chat linked to the customer (README 4.3). Checked here, on the server.
    if not ticket["party_id"] and SHIPMENT_DETAIL_RE.search(final):
        return PlainTextResponse("Refused: this chat is not linked to a customer, so the reply may not contain "
                                 "job, container or B/L numbers.", status_code=403)
    with db.transaction() as conn:
        if final != (ticket["draft_text"] or ""):
            conn.execute("INSERT INTO ticket_edits (ticket_id, at, username, before_text, after_text) VALUES (?,?,?,?,?)",
                         (ticket["id"], db.now(), user["username"], ticket["draft_text"], final))
        conn.execute("""UPDATE tickets SET status='APPROVED', final_text=?, approved_by=?, approved_at=?,
                        assigned_to=COALESCE(assigned_to, ?), updated_at=? WHERE id=? AND status IN (?,?)""",
                     (final, user["username"], db.now(), user["username"], db.now(), ticket["id"], *PENDING))
        db.audit(conn, user["username"], "approve" + ("_edited" if final != (ticket["draft_text"] or "") else ""),
                 ticket["id"])
    return RedirectResponse(f"/tickets/{ticket['id']}", status_code=303)


@requires("approve")
async def ticket_reject(request):
    user = current_user(request)
    ticket = load_ticket(user, int(request.path_params["ticket_id"]))
    if not ticket or ticket["status"] not in PENDING:
        return PlainTextResponse("This ticket is not waiting for approval.", status_code=409)
    form = await request.form()
    with db.transaction() as conn:
        conn.execute("UPDATE tickets SET status='REJECTED', assigned_to=COALESCE(assigned_to, ?), updated_at=? WHERE id=?",
                     (user["username"], db.now(), ticket["id"]))
        db.audit(conn, user["username"], "reject", ticket["id"], str(form.get("reason", ""))[:200])
    return RedirectResponse(f"/tickets/{ticket['id']}", status_code=303)


@requires("reassign")
async def ticket_reassign(request):
    user = current_user(request)
    ticket_id = int(request.path_params["ticket_id"])
    form = await request.form()
    target = str(form.get("assignee", ""))
    with db.transaction() as conn:
        ok = conn.execute("SELECT 1 FROM users WHERE username=? AND role IN ('ops','supervisor') AND active=1",
                          (target,)).fetchone()
        if not ok:
            return PlainTextResponse("Unknown staff member.", status_code=400)
        conn.execute("UPDATE tickets SET assigned_to=?, updated_at=? WHERE id=?", (target, db.now(), ticket_id))
        db.audit(conn, user["username"], "reassign", ticket_id, f"to {target}")
    return RedirectResponse(f"/tickets/{ticket_id}", status_code=303)


@requires("view_tickets")
async def pending_count(request):
    """Small JSON for the badge in the menu (refreshed every 30 s while staff work)."""
    user = current_user(request)
    where, params = visible_tickets_sql(user)
    with db.transaction() as conn:
        n = conn.execute(f"SELECT COUNT(*) FROM tickets WHERE {where} AND status IN (?,?)", [*params, *PENDING]).fetchone()[0]
    return JSONResponse({"pending": n})


@requires("view_tickets")
async def job_page(request):
    return render(request, "job.html", explain=explanation(request.path_params["job_no"].upper()),
                  job_no=request.path_params["job_no"].upper(), title="Shipment Intelligence", q="")


def find_job_number(text: str) -> str | None:
    """Job, container or B/L number -> job number (from the cleaned, non-personal tables)."""
    text = re.sub(r"[\s-]", "", text.upper())
    if re.fullmatch(r"(IM|EX)26\d{4}", text):
        return text
    for name, column in [("masked/jobs.csv", "bl_no"), ("clean/containers.csv", "container_no")]:
        path = settings.data_dir / name
        if path.exists():
            with open(path, encoding="utf-8") as handle:
                for row in csv.DictReader(handle):
                    if row[column].upper() == text:
                        return row["job_no"]
    return None


@requires("view_tickets")
async def shipments(request):
    q = request.query_params.get("q", "").strip()
    if q:
        job = find_job_number(q)
        if job:
            return RedirectResponse(f"/jobs/{job}", status_code=303)
    return render(request, "job.html", explain=None, job_no=None, q=q, not_found=bool(q), title="Shipment Intelligence")


@requires("knowledge")
async def procedures(request):
    path = settings.company_dir / "procedures" / "PROCEDURE_REGISTER.csv"
    rows = list(csv.DictReader(open(path, encoding="utf-8-sig"))) if path.exists() else []
    rows.sort(key=lambda r: (r["doc_code"], -int(r["version"] or 0)))
    return render(request, "procedures.html", rows=rows, title="Procedures & Documents")


@requires("view_tickets")
async def cases(request):
    """Closed-case library: codes, direction, carrier and a MASKED first line (from the index)."""
    path = settings.company_dir / "closed_cases" / "CASE_INDEX.csv"
    rows = list(csv.DictReader(open(path, encoding="utf-8-sig"))) if path.exists() else []
    summaries, incomplete = {}, set()
    index = Path(settings.data_dir).parent / "index" / "chunks.jsonl"
    if index.exists():
        for line in open(index, encoding="utf-8"):
            chunk = json.loads(line)
            if chunk["kind"] == "case":
                lines = chunk["text"].splitlines()
                summaries[chunk["doc"]] = lines[1] if len(lines) > 1 else ""
                if chunk.get("incomplete"):
                    incomplete.add(chunk["doc"])
    q = request.query_params.get("q", "").strip().lower()
    items = [r | {"summary": summaries.get(r["case_id"], ""), "incomplete": r["case_id"] in incomplete} for r in rows]
    if q:
        items = [r for r in items if q in r["case_id"].lower() or q in r["summary"].lower() or q in r["direction"].lower()]
    return render(request, "cases.html", rows=items[:200], q=q, total=len(rows), title="Closed Case Library")


@requires("view_tickets")
async def notifications(request):
    user = current_user(request)
    where, params = visible_tickets_sql(user)
    with db.transaction() as conn:
        rows = [dict(r) for r in conn.execute(f"SELECT * FROM tickets WHERE {where} ORDER BY id DESC", params)]
        ids = {r["id"] for r in rows}
        events = [dict(e) for e in conn.execute(
            "SELECT * FROM audit WHERE action IN ('reminder_email','send_failed','send_uncertain','reassign','approve',"
            "'approve_edited','reject','sent','draft','manual_handover') ORDER BY id DESC LIMIT 200")]
    events = [e for e in events if e["ticket_id"] in ids][:60]
    return render(request, "notifications.html", pending=[r for r in rows if r["status"] in PENDING],
                  overdue_list=[r for r in rows if overdue(r)], events=events, title="Notifications")


@requires("view_tickets")
async def company_file(request):
    """Opens a procedure or closed-case PDF for a citation link (#page=N). Staff only.
    Only files that really are in that folder can be served (no ../ tricks)."""
    folder = request.path_params["folder"]
    if folder not in {"procedures", "closed_cases"}:
        return PlainTextResponse("404", status_code=404)
    base = (settings.company_dir / folder).resolve()
    allowed = {p.name: p for p in base.glob("*.pdf")}
    path = allowed.get(request.path_params["name"])
    if not path:
        return PlainTextResponse("404", status_code=404)
    return FileResponse(path, media_type="application/pdf", headers={"Content-Disposition": "inline"})


@requires("view_audit")
async def audit_page(request):
    with db.transaction() as conn:
        rows = conn.execute("SELECT * FROM audit ORDER BY id DESC LIMIT 300").fetchall()
    return render(request, "audit.html", rows=rows, title="Audit log")


# ---------------------------------------------------------------- admin
@requires("manage_users")
async def admin_users(request):
    user, message = current_user(request), None
    if request.method == "POST":
        form = await request.form()
        action = form.get("action")
        with db.transaction() as conn:
            if action == "create":
                username, role = str(form.get("username", "")).strip(), str(form.get("role", ""))
                problem = password_problem(str(form.get("password", "")))
                if not re.fullmatch(r"[a-z0-9_.-]{3,30}", username) or role not in {"ops", "supervisor", "admin"}:
                    message = "Username: 3-30 small letters, digits, . _ -; choose a role."
                elif problem:
                    message = problem
                elif conn.execute("SELECT 1 FROM users WHERE username=?", (username,)).fetchone():
                    message = "That username exists."
                else:
                    conn.execute("INSERT INTO users (username, password_hash, role, email, created_at) VALUES (?,?,?,?,?)",
                                 (username, hash_password(str(form["password"])), role,
                                  str(form.get("email", "")).strip(), db.now()))
                    db.audit(conn, user["username"], "user_create", detail=f"{username} as {role}")
                    message = f"User {username} created."
            elif action in {"disable", "enable"}:
                target = str(form.get("username"))
                if target == user["username"]:
                    message = "You cannot disable yourself."
                else:
                    conn.execute("UPDATE users SET active=? WHERE username=?", (1 if action == "enable" else 0, target))
                    db.audit(conn, user["username"], f"user_{action}", detail=target)
    with db.transaction() as conn:
        users = conn.execute("SELECT username, role, email, active, created_at FROM users ORDER BY username").fetchall()
    return render(request, "admin_users.html", users=users, message=message, title="User Management")


@requires("link_chats")
async def admin_links(request):
    user, message = current_user(request), None
    if request.method == "POST":
        form = await request.form()
        chat_id, party_id = str(form.get("chat_id", "")).strip(), str(form.get("party_id", "")).strip()
        with db.transaction() as conn:
            if form.get("action") == "unlink":
                conn.execute("DELETE FROM chat_links WHERE chat_id=?", (chat_id,))
                db.audit(conn, user["username"], "chat_unlink", detail=f"chat {chat_id}")
                message = f"Chat {chat_id} unlinked."
            elif not re.fullmatch(r"-?\d{3,20}", chat_id) or party_id not in {p["party_id"] for p in parties()}:
                message = "Enter a numeric chat id and choose a customer."
            else:
                conn.execute("INSERT OR REPLACE INTO chat_links VALUES (?,?,?,?)", (chat_id, party_id, user["username"], db.now()))
                # tickets already received from this chat now belong to the customer
                # Tickets this chat already sent: they now belong to the customer and are drafted again.
                conn.execute("UPDATE tickets SET party_id=?, status=CASE WHEN status='MANUAL_REPLY' THEN 'NEW' ELSE status END, "
                             "manual_reason=NULL WHERE chat_id=? AND party_id IS NULL", (party_id, chat_id))
                db.audit(conn, user["username"], "chat_link", detail=f"chat {chat_id} -> {party_id}")
                message = f"Chat {chat_id} linked to {party_id}."
    with db.transaction() as conn:
        links = conn.execute("SELECT * FROM chat_links ORDER BY linked_at DESC").fetchall()
        unlinked = conn.execute("SELECT chat_id, COUNT(*) n FROM tickets WHERE party_id IS NULL GROUP BY chat_id").fetchall()
    return render(request, "admin_links.html", links=links, unlinked=unlinked, parties=parties(), message=message,
                  title="Customer Chat Linking")


_chat_state: dict = {}


@requires("chatbot")
async def chat(request):
    """Staff chatbot (read only). Questions about procedures, closed cases and tickets."""
    import chatbot
    if "gateway" not in _chat_state:
        from gateway import PrivacyGateway
        _chat_state["gateway"] = PrivacyGateway()
        try:
            from search import SearchIndex
            _chat_state["search"] = SearchIndex()
        except Exception:  # noqa: BLE001 - no index: ticket questions still work
            _chat_state["search"] = None
    result, question = None, ""
    if request.method == "POST":
        form = await request.form()
        question = str(form.get("question", ""))[:500]
        if question.strip():
            result = chatbot.answer(question, current_user(request), _chat_state["gateway"], _chat_state["search"])
    return render(request, "chat.html", question=question, result=result, title="ATLAS Intelligence")


routes = [
    Route("/chat", chat, methods=["GET", "POST"]), Route("/shipments", shipments), Route("/procedures", procedures),
    Route("/cases", cases), Route("/notifications", notifications),
    Route("/", home), Route("/login", login, methods=["GET", "POST"]), Route("/logout", logout),
    Route("/tickets", tickets), Route("/tickets/{ticket_id:int}", ticket_detail),
    Route("/tickets/{ticket_id:int}/approve", ticket_approve, methods=["POST"]),
    Route("/tickets/{ticket_id:int}/reject", ticket_reject, methods=["POST"]),
    Route("/tickets/{ticket_id:int}/reassign", ticket_reassign, methods=["POST"]),
    Route("/api/pending", pending_count), Route("/jobs/{job_no}", job_page),
    Route("/files/{folder}/{name}", company_file), Route("/audit", audit_page),
    Route("/admin/users", admin_users, methods=["GET", "POST"]),
    Route("/admin/links", admin_links, methods=["GET", "POST"]),
]

if not settings.app_secret_key or settings.app_secret_key.startswith("change-me"):
    raise SystemExit("Set APP_SECRET_KEY in .env to a long random value (python -c \"import secrets;print(secrets.token_urlsafe(32))\")")

app = Starlette(routes=routes, middleware=[
    Middleware(SessionMiddleware, secret_key=settings.app_secret_key, same_site="strict", max_age=8 * 3600,
               https_only=False)])                       # True when served over HTTPS
db.init()

if __name__ == "__main__":
    uvicorn.run(app, host="127.0.0.1", port=8000)