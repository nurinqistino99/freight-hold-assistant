"""Part 8: turn a customer ticket into a DRAFT reply with sources, or a manual hand-over with a reason.

Order of checks (plain code first, AI last):
  1. sender not linked to a customer      -> manual; safe template; no shipment details at all
  2. no job / container / B/L in message  -> ask which shipment (template, no AI)
  3. job belongs to another customer      -> manual; no details (not even that the job exists)
  4. evidence missing or conflicting      -> manual with the engine's reason
  5. otherwise: the AI drafts from SOURCES; the draft is CHECKED in code before staff see it
Nothing is ever sent from here: a person approves every reply in the web app.
"""
import csv
import json
import re

import db
from config import PROJECT_DIR, settings
from gateway import PrivacyGateway
from llm import LLMUnavailable, chat_json

PROMPT_FILE = PROJECT_DIR / "prompts" / "draft_reply_v1.md"
PROMPT_VERSION = PROMPT_FILE.stem
INJECTION_RE = re.compile(r"ignore (all |any |the )?(previous|above|prior)|system prompt|you are now|act as|"
                          r"developer mode|abaikan arahan|disregard", re.I)
PROMISE_RE = re.compile(r"\bwaive|\bwaiver (is|has been) (granted|approved)|\brefund|\bguarantee|"
                        r"will be released (on|by|tomorrow|today)|\bpasti\b", re.I)

TEMPLATE_UNLINKED = ("Thank you for your message. For your security we can only share shipment details with "
                     "contacts registered for the customer account. Please ask your company's registered contact "
                     "to message us, or contact your Selat Bestari account manager.")
TEMPLATE_WHICH = ("Thank you for your message. Could you please send the job number, B/L number or container "
                  "number of the shipment you are asking about?")


def read_csv(path) -> list[dict]:
    if not path.exists():
        return []
    with open(path, encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


class Context:
    """Lookup tables, loaded once per worker run."""
    def __init__(self):
        masked = settings.data_dir / "masked"
        self.jobs = {j["job_no"]: j for j in read_csv(masked / "jobs.csv")}
        self.by_bl = {j["bl_no"]: j["job_no"] for j in self.jobs.values()}
        self.by_container = {c["container_no"]: c["job_no"] for c in read_csv(settings.data_dir / "clean" / "containers.csv")}
        path = masked / "explanations.jsonl"
        self.explanations = {}
        if path.exists():
            for line in open(path, encoding="utf-8"):
                item = json.loads(line)
                self.explanations[item["job_no"]] = item
        self.gateway = PrivacyGateway()
        try:
            from search import SearchIndex
            self.search = SearchIndex()
        except Exception:  # noqa: BLE001 - no index yet: drafts still work, without procedure text
            self.search = None


def find_job(text: str, ctx: Context) -> str | None:
    jobs = {j.upper() for j in re.findall(r"\b(?:IM|EX)26\d{4}\b", text, re.I)} & set(ctx.jobs)
    for raw in re.findall(r"\b[A-Z]{4}[ -]?\d{6}[ -]?\d\b", text, re.I):
        number = re.sub(r"[^A-Z0-9]", "", raw.upper())
        if number in ctx.by_container:
            jobs.add(ctx.by_container[number])
    for bl in re.findall(r"\b[A-Z]{4}\d{8}\b", text.upper()):
        if bl in ctx.by_bl:
            jobs.add(ctx.by_bl[bl])
    return jobs.pop() if len(jobs) == 1 else None


def build_sources(job_no: str, question: str, ctx: Context) -> tuple[list[dict], list[dict]]:
    """Numbered SOURCES for the model (all masked), and history-only cases for staff."""
    e = ctx.explanations[job_no]
    sources = [{"id": "S1", "label": f"Evidence summary for {job_no} (cause engine)",
                "text": f"Most likely cause: {e['primary_cause']} (confidence {e['confidence']}). "
                        f"Responsible party: {e['responsible']}. Status in job system: {e['status']}.",
                "link": f"/jobs/{job_no}"}]
    for item in e["evidence"][:4]:
        sources.append({"id": f"S{len(sources) + 1}", "label": item["source"],
                        "text": f"{item['when']} {item['text']}", "link": f"/jobs/{job_no}"})
    dd = e.get("dd", {})
    if dd and "error" not in dd and dd.get("total_myr"):
        parts = "; ".join(f"{cause}: {v['days']} container-days, RM {v['myr']:,.2f}" for cause, v in dd["by_cause"].items())
        sources.append({"id": f"S{len(sources) + 1}", "label": "D&D calculated by the system (TAR-01 v3, POL-01 v2 §2)",
                        "text": f"Free days {dd['free_days']}. Total RM {dd['total_myr']:,.2f}. By cause: {parts}.",
                        "link": f"/jobs/{job_no}"})
    cases = []
    if ctx.search:
        from search import citation
        docs = [doc for _, doc in ctx.search.search_documents(question)]
        cause_doc = (e.get("procedure") or "").split(" ")[0]
        for doc in ([cause_doc] if cause_doc else []) + docs:
            for chunk in [c for c in ctx.search.chunks if c["kind"] == "procedure" and c["doc"] == doc][:14]:
                if len(sources) >= 24:
                    break
                label, link = citation(chunk).split("  ")
                if not any(s["label"] == label for s in sources):
                    sources.append({"id": f"S{len(sources) + 1}", "label": label, "text": chunk["text"], "link": link})
        for score, chunk in ctx.search.search(question, "case", "hybrid", k=2):
            label, link = citation(chunk).split("  ")
            cases.append({"label": f"HISTORY only: {label}" + (" (incomplete)" if chunk.get("incomplete") else ""),
                          "link": link})
    return sources, cases


def check_draft(result: dict, sources: list[dict]) -> list[str]:
    """Guardrails on the model output, in code. An empty list means the draft may be shown."""
    problems = []
    if not isinstance(result.get("answerable"), bool) or not isinstance(result.get("reply", ""), str):
        return ["output is not the agreed JSON"]
    if not result["answerable"]:
        return []
    reply, cited = result.get("reply", "").strip(), result.get("cited_sources") or []
    known = {s["id"] for s in sources}
    if not reply:
        problems.append("empty reply")
    if not cited or not set(cited) <= known:
        problems.append(f"citations missing or unknown: {cited}")
    if "[" in reply and re.search(r"\[[A-Z_]+_?\d*\]", reply):
        problems.append("reply contains a hidden-data token")
    allowed = " ".join(s["text"] for s in sources)
    for amount in re.findall(r"RM\s?([\d,]+(?:\.\d{2})?)", reply):
        if amount not in allowed and f"{float(amount.replace(',', '')):,.2f}" not in allowed:
            problems.append(f"amount RM {amount} is not in the sources")
    if PROMISE_RE.search(reply):
        problems.append("reply makes a promise the policy forbids (POL-02 §3)")
    if len(reply.split()) > 160:
        problems.append("reply too long")
    return problems


def draft_ticket(ticket: dict, ctx: Context) -> dict:
    """Returns the fields to store on the ticket."""
    text = ticket["masked_text"]
    flag = " Note: the message contains text that looks like instructions to the system; it was treated as data." \
        if INJECTION_RE.search(text) else ""
    if not ticket["party_id"]:
        return {"status": "MANUAL_REPLY", "draft_text": TEMPLATE_UNLINKED,
                "manual_reason": "Sender is not linked to a customer (POL-02 v4 §1.1): no shipment details may be sent." + flag}
    job_no = find_job(text, ctx)
    if not job_no:
        return {"status": "MANUAL_REPLY", "draft_text": TEMPLATE_WHICH,
                "manual_reason": "No single job, B/L or container number found in the message." + flag}
    if ctx.jobs[job_no].get("party_id") != ticket["party_id"]:
        return {"status": "MANUAL_REPLY", "draft_text": TEMPLATE_UNLINKED, "job_no": None,
                "manual_reason": "The shipment named belongs to another customer: send no details." + flag}
    e = ctx.explanations.get(job_no)
    if not e or e["primary_cause"] == "NOT_ENOUGH_EVIDENCE" or e["confidence"] == "conflicting":
        reason = (e or {}).get("note") or "No evidence summary for this job."
        return {"status": "MANUAL_REPLY", "job_no": job_no, "draft_text": "",
                "manual_reason": f"{reason} Do not state a cause until a person has checked." + flag}

    sources, cases = build_sources(job_no, text, ctx)
    system = PROMPT_FILE.read_text(encoding="utf-8")
    user = ("SOURCES:\n" + "\n".join(f"{s['id']} [{s['label']}]: {s['text']}" for s in sources) +
            f"\n\n<customer_message>\n{text}\n</customer_message>")
    feedback = ""
    for attempt in range(2):
        try:
            result = chat_json(system, user + feedback, PROMPT_VERSION, ctx.gateway, ticket["id"])
        except LLMUnavailable as exc:
            return {"status": "MANUAL_REPLY", "job_no": job_no, "draft_text": "",
                    "draft_sources": json.dumps([{"label": s["label"], "link": s["link"]} for s in sources[:6]] + cases),
                    "manual_reason": f"AI not available ({exc}). The evidence is ready for a manual reply." + flag}
        problems = check_draft(result, sources)
        if not problems:
            break
        feedback = "\n\nYour previous answer was rejected: " + "; ".join(problems) + ". Follow the rules."
    else:
        return {"status": "MANUAL_REPLY", "job_no": job_no, "draft_text": "",
                "manual_reason": "AI draft failed the checks: " + "; ".join(problems) + flag}
    if not result["answerable"]:
        return {"status": "MANUAL_REPLY", "job_no": job_no, "draft_text": "",
                "manual_reason": f"AI found no support in the sources: {result.get('reason', '')}" + flag}
    cited = [{"label": s["label"], "link": s["link"]} for s in sources if s["id"] in result["cited_sources"]]
    return {"status": "PENDING_REVIEW", "job_no": job_no, "draft_text": result["reply"].strip(),
            "draft_sources": json.dumps(cited + cases), "manual_reason": flag.strip() or None,
            "prompt_version": PROMPT_VERSION}


def process_new_tickets(ctx: Context) -> int:
    with db.transaction() as conn:
        tickets = [dict(t) for t in conn.execute("SELECT * FROM tickets WHERE status='NEW' ORDER BY id LIMIT 10")]
    for ticket in tickets:
        fields = draft_ticket(ticket, ctx)
        fields["updated_at"] = db.now()
        with db.transaction() as conn:
            sets = ", ".join(f"{k}=?" for k in fields)
            conn.execute(f"UPDATE tickets SET {sets} WHERE id=? AND status='NEW'", [*fields.values(), ticket["id"]])
            db.audit(conn, "system", "draft" if fields["status"] == "PENDING_REVIEW" else "manual_handover", ticket["id"],
                     (fields.get("manual_reason") or "")[:200])
    return len(tickets)