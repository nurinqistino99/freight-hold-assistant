"""Part 5: why is this container held, whose fault is the D&D, and what is the evidence?

Run:  python src/cause_engine.py IM260012          one job, readable report
      python src/cause_engine.py --all             every job -> data/masked/explanations.jsonl

Everything here is PLAIN CODE, not AI: finding evidence, choosing the cause, counting days and
money. The AI only writes the customer reply from this result (Part 8). Reasons:
  * POL-01 v2 §2.4: "The calculation is done by the system, never estimated by an assistant."
  * the same input must always give the same answer, and every step can be explained.

Reads only data that is safe for the AI: data/masked/ (texts) and data/clean/ numbers and dates.
"""
import csv
import json
import re
import sys
from collections import defaultdict
from dataclasses import asdict, dataclass, field
from datetime import date, timedelta

from config import settings

CLEAN, MASKED = settings.data_dir / "clean", settings.data_dir / "masked"
TODAY = date(2026, 11, 20)                    # "today" in the scenario (README section 2)

# ------------------------------------------------------------------ causes
# cause: (direction, words that show it, procedure, section on who pays, who pays)
CAUSES = {
    "CUSTOMS_HS_QUERY": ("IMPORT", r"\bhs\b|tariff code|classification|klasifikasi|kod hs", "SOP-IMP-01", "5.1", "consignee"),
    "CUSTOMS_VALUATION_QUERY": ("IMPORT", r"valuation|declared value|under-?valu|proof of payment|harga terlalu", "SOP-IMP-02", "5.1", "consignee"),
    "CUSTOMS_EXAMINATION": ("IMPORT", r"examination|inspection|physical exam|periksa|scanning|unstuff", "SOP-IMP-03", "5.1", "consignee"),
    "PERMIT_PENDING": ("IMPORT", r"\bpermit\b|licen[cs]e|sirim|mcmc|miti|\bdvs\b|halal|kelulusan|agency approval", "SOP-IMP-04", "5.1", "consignee"),
    "DUTY_UNPAID": ("IMPORT", r"\bduty\b|\bduti\b|tax payment|cukai|not funded|bayar duti", "SOP-IMP-05", "5.1", "consignee"),
    "DO_NOT_RELEASED": ("IMPORT", r"delivery order|\bd/?o\b (?:on )?hold|\bd/?o\b not released|freight (?:unpaid|not paid)|telex|original b/?l|surrender", "SOP-IMP-06", "5.1", "consignee (may recover from the shipper)"),
    "DOCUMENT_MISMATCH": ("IMPORT", r"mismatch|discrepan|amend|wrong (?:consignee|weight|quantity|invoice)|tak sama", "SOP-IMP-07", "5.1", "consignee (line bills the consignee)"),
    "VESSEL_DELAY": ("IMPORT", r"vessel delay|revised eta|new eta|vessel (?:is )?delayed|late arrival|omit", "SOP-IMP-08", "3.3", "nobody: no D&D, free time starts at discharge"),
    "PORT_CONGESTION": ("IMPORT", r"congest|berthing queue|yard (?:is )?full|no gate slot", "SOP-IMP-08", "4.3", "carrier/terminal (waiver claim within 14 days)"),
    "CONSIGNEE_NOT_READY": ("IMPORT", r"warehouse (?:is )?(?:full|not ready)|not ready to receive|delay (?:the )?delivery|gudang|tangguh", "SOP-IMP-09", "6.1", "consignee"),
    "HAULIER_SHORTAGE": ("IMPORT", r"no trailer|no driver|haulier (?:shortage|cancel|not available)|lori tak", "SOP-IMP-09", "6.2", "Selat Bestari, if the haulier was booked by us (supervisor approval)"),
    "MISSED_CUTOFF": ("EXPORT", r"cut-?off|missed (?:the )?vessel|late (?:documents|shipping instruction)", "SOP-EXP-01", "6.1", "exporter"),
    "VGM_LATE": ("EXPORT", r"\bvgm\b|verified gross mass|weighbridge", "SOP-EXP-01", "6.1", "exporter"),
    "K2_QUERY": ("EXPORT", r"\bk2\b.{0,40}(?:query|tanya)|export declaration query", "SOP-EXP-02", "6.1", "exporter"),
    "EXPORT_PERMIT_PENDING": ("EXPORT", r"export licen[cs]e|health certificate|\bmpob\b|\bmtib\b|\bpermit\b", "SOP-EXP-02", "6.1", "exporter"),
    "ROLLED_CARGO": ("EXPORT", r"roll(?:ed)?[- ]?over|\brolled\b|shut ?out", "SOP-EXP-03", "6.1", "carrier (claim within 14 days)"),
    "EMPTY_SHORTAGE": ("EXPORT", r"empty (?:container )?shortage|no empty|depot cannot release|kontena kosong", "SOP-EXP-03", "6.1", "carrier"),
}
CAUSE_RES = {name: re.compile(spec[1], re.I) for name, spec in CAUSES.items()}
NOT_SHIPMENT_DOMAINS = {"misc.example"}
# "We have opened the job ..." mails list the goods (and words like 'permit'): they are not evidence.
ROUTINE_MAIL_RE = re.compile(r"shipment advice|we have opened the job|booking confirmation", re.I)
CUSTOMS_CAUSES = {"CUSTOMS_HS_QUERY", "CUSTOMS_VALUATION_QUERY", "CUSTOMS_EXAMINATION", "DUTY_UNPAID"}


@dataclass
class Evidence:
    cause: str
    when: str               # yyyy-mm-dd or ""
    source: str             # what a person can open: file, sheet+row, table+field
    text: str               # short masked quote
    weight: int             # 3 = system record, 2 = carrier/customs/tracker, 1 = internal note


@dataclass
class Explanation:
    job_no: str
    direction: str
    status: str
    primary_cause: str = "NOT_ENOUGH_EVIDENCE"
    confidence: str = "none"
    responsible: str = ""
    procedure: str = ""
    note: str = ""
    evidence: list = field(default_factory=list)
    timeline: list = field(default_factory=list)
    mismatches: list = field(default_factory=list)
    dd: dict = field(default_factory=dict)


# ------------------------------------------------------------------ loading
def read(folder, name) -> list[dict]:
    path = folder / name
    if not path.exists():
        return []
    with open(path, encoding="utf-8-sig") as handle:
        return list(csv.DictReader(handle))


def day(text: str | None) -> date | None:
    try:
        return date.fromisoformat(text[:10]) if text else None
    except ValueError:
        return None


class Data:
    def __init__(self):
        self.jobs = {j["job_no"]: j for j in read(MASKED, "jobs.csv")}
        self.containers = defaultdict(list)
        for c in read(CLEAN, "containers.csv"):
            self.containers[c["job_no"]].append(c)
        self.customs = {c["job_no"]: c for c in read(CLEAN, "customs.csv")}
        self.permits = defaultdict(list)
        for p in read(CLEAN, "permits.csv"):
            self.permits[p["job_no"]].append(p)
        self.charges = defaultdict(list)
        for c in read(CLEAN, "charges.csv"):
            self.charges[c["job_no"]].append(c)
        self.tracker = defaultdict(list)
        for t in read(MASKED, "tracker.csv"):
            self.tracker[t["job_no"]].append(t)
        self.mismatches = defaultdict(list)
        for m in read(MASKED, "mismatches.csv"):
            if m["verdict"] == "MISMATCH":
                self.mismatches[m["job_no"]].append(m)
        # emails -> jobs, through job, container or B/L numbers
        by_container = {c["container_no"]: c["job_no"] for rows in self.containers.values() for c in rows}
        by_bl = {j["bl_no"]: j["job_no"] for j in self.jobs.values()}
        self.emails = defaultdict(list)
        for e in read(MASKED, "email_index.csv"):
            if e["from_domain"] in NOT_SHIPMENT_DOMAINS:
                continue
            jobs = set(e["jobs"].split()) | {by_container[c] for c in e["containers"].split() if c in by_container} \
                | {by_bl[b] for b in e["bls"].split() if b in by_bl}
            for job in jobs:
                self.emails[job].append(e)
        self.tariff = load_tariff()


def load_tariff() -> dict:
    """carrier code -> {"import_free": n, "export_free": n, "tiers": [(days or None, rate20, rate40)]}"""
    rows = read(settings.exports_dir, "REF_carrier_free_time_and_tariff.csv")
    tariff: dict[str, dict] = {}
    for row in rows:
        code = row.get("carrier_code", "").strip()
        if not code or not row.get("rate_20ft_RM_per_day"):
            continue
        export_col = next((k for k in row if k.startswith("export_empty")), None)
        entry = tariff.setdefault(code, {"carrier": row.get("carrier", ""), "tiers": [],
                                         "import_free": int(row.get("import_combined_free_days") or 0),
                                         "export_free": int(row.get(export_col) or 0) if export_col else 0,
                                         "valid_from": row.get("valid_from", "")})
        tier = row.get("tier_days", "").strip()
        entry["tiers"].append((int(tier) if tier.isdigit() else None,
                               float(row["rate_20ft_RM_per_day"]), float(row["rate_40ft_RM_per_day"])))
    return tariff


# ------------------------------------------------------------------ D&D in code
def money_for(days: int, size: str, tiers: list) -> float:
    """Tiers in order, per container (TAR-01 v3 §3.1). A tier of None days = 'thereafter'."""
    total, left = 0.0, days
    for tier_days, rate20, rate40 in tiers:
        rate = rate40 if size.startswith("4") else rate20
        used = left if tier_days is None else min(left, tier_days)
        total += used * rate
        left -= used
        if left <= 0:
            break
    return round(total, 2)


def compute_dd(job: dict, containers: list, tariff: dict, holds: list[tuple[str, date, date]]) -> dict:
    """Days over free time and amount, per container, split by cause (POL-01 v2 §2.1-2.2).
    holds: (cause, start, end) in time order. Days caused by a hold = the smaller of the
    chargeable days and the days of the hold; what is left is 'not explained by a hold'."""
    carrier = job["bl_no"][:4]
    terms = tariff.get(carrier)
    if not terms:
        return {"error": f"no tariff for carrier {carrier}"}
    importing = job["direction"] == "IMPORT"
    free = terms["import_free"] if importing else terms["export_free"]
    result = {"carrier": terms["carrier"] or carrier, "free_days": free,
              "basis": "TAR-01 v3 §1.2 (import: combined, from discharge day)" if importing
              else "TAR-01 v3 §1.3 (export: from empty pick-up)", "containers": [], "total_myr": 0.0,
              "by_cause": {}}
    for c in containers:
        start = day(c["discharged"]) if importing else day(c["gate_out"])
        end = day(c["empty_returned"]) if importing else day(c["gate_in"])
        if not start:
            result["containers"].append({"container": c["container_no"], "note": "start date missing"})
            continue
        running = end is None
        end = end or TODAY
        # Day count = end date - start date. ASSUMPTION checked on real data (8 Dec): this gives exactly
        # the DEM/DET billed in LEGACY_CHARGES on 3 of 3 jobs; counting the start day as well did not.
        used = (end - start).days
        chargeable = max(0, used - free)
        amount = money_for(chargeable, c["size"], terms["tiers"])
        # split the chargeable days over the holds, in time order, then the rest
        left, split = chargeable, []
        for cause, h_start, h_end in holds:
            hold_days = (h_end - max(h_start, start)).days + 1 if h_end >= max(h_start, start) else 0
            share = min(left, max(0, hold_days))
            if share:
                split.append((cause, share))
                left -= share
        if left:
            split.append(("NOT_EXPLAINED_BY_A_HOLD", left))
        # money per cause: days are charged in order, so earlier causes take the cheaper tiers
        done = 0
        for cause, days_ in split:
            part = money_for(done + days_, c["size"], terms["tiers"]) - money_for(done, c["size"], terms["tiers"])
            result["by_cause"].setdefault(cause, {"days": 0, "myr": 0.0})
            result["by_cause"][cause]["days"] += days_
            result["by_cause"][cause]["myr"] = round(result["by_cause"][cause]["myr"] + part, 2)
            done += days_
        result["containers"].append({"container": c["container_no"], "size": c["size"], "from": str(start),
                                     "to": str(end) + (" (still out)" if running else ""), "days_used": used,
                                     "chargeable_days": chargeable, "amount_myr": amount})
        result["total_myr"] = round(result["total_myr"] + amount, 2)
    return result


# ------------------------------------------------------------------ evidence
def find_causes(text: str, direction: str) -> list[str]:
    return [name for name, regex in CAUSE_RES.items() if CAUSES[name][0] == direction and regex.search(text)]


def email_text(file_name: str) -> str:
    path = MASKED / "emails" / f"{file_name}.txt"
    if not path.exists():
        return ""
    raw = path.read_text(encoding="utf-8")
    subject = re.search(r"^Subject: (.*)$", raw, re.M)
    body = raw.split("\n\n", 1)[1] if "\n\n" in raw else raw
    body = re.split(r"\n\s*(?:best regards|kind regards|regards|thanks|terima kasih)\b", body, flags=re.I)[0]
    return f"{subject[1] if subject else ''}\n{body}"


def collect_evidence(job_no: str, data: Data) -> list[Evidence]:
    job = data.jobs[job_no]
    direction = job["direction"]
    found: list[Evidence] = []

    containers = data.containers.get(job_no, [])
    discharge = min((day(c["discharged"]) for c in containers if c["discharged"]), default=None)
    customs = data.customs.get(job_no)
    if customs and direction == "IMPORT" and discharge and day(customs["approved"]) and day(customs["approved"]) > discharge:
        # A system FACT: customs released the goods only after the box was already at the port.
        late = (day(customs["approved"]) - discharge).days
        found.append(Evidence("CUSTOMS_DELAY", customs["approved"], f"SE16_CUSREF JOBNO={job_no} APPRDT={customs['approved']}",
                              f"customs approval {late} day(s) after discharge", 2))
    for permit in data.permits.get(job_no, []):
        if direction == "IMPORT" and discharge and day(permit["approved"]) and day(permit["approved"]) > discharge:
            late = (day(permit["approved"]) - discharge).days
            found.append(Evidence("PERMIT_PENDING", permit["approved"], f"SE16_PRMMST {permit['permit_no']} APPRDT={permit['approved']}",
                                  f"{permit['permit_type']} approved {late} day(s) after discharge", 2))
    if customs:
        source = f"SE16_CUSREF JOBNO={job_no} CUSSTATUS={customs['customs_status']}"
        if not customs["submitted"]:
            found.append(Evidence("DECLARATION_NOT_SUBMITTED", "", source, "declaration has no submission date", 3))
        elif customs["customs_status"] == "SUB" and not customs["approved"]:
            generic = "CUSTOMS_HS_QUERY" if direction == "IMPORT" else "K2_QUERY"
            found.append(Evidence(generic, customs["submitted"], source,
                                  f"submitted {customs['submitted']}, not yet approved or released", 2))
    for permit in data.permits.get(job_no, []):
        cause = "PERMIT_PENDING" if direction == "IMPORT" else "EXPORT_PERMIT_PENDING"
        source = f"SE16_PRMMST {permit['permit_no']} STATUS={permit['permit_status']}"
        if permit["permit_status"] == "PND" or not permit["approved"]:
            found.append(Evidence(cause, permit["applied"], source,
                                  f"{permit['permit_type']}: applied {permit['applied'] or '?'}, not approved", 3))

    for mismatch in data.mismatches.get(job_no, []):
        if mismatch["field"] in {"consignee", "shipper", "gross_weight_kg", "packages", "quantity"}:
            found.append(Evidence("DOCUMENT_MISMATCH", "", f"{mismatch['doc_a']} vs {mismatch['doc_b']}",
                                  f"{mismatch['field']}: {mismatch['value_a']} vs {mismatch['value_b']}", 2))
        elif mismatch["field"] == "hs_code":
            found.append(Evidence("CUSTOMS_HS_QUERY", "", f"{mismatch['doc_a']} vs {mismatch['doc_b']}",
                                  f"HS code {mismatch['value_a']} vs {mismatch['value_b']}", 1))

    for row in data.tracker.get(job_no, []):
        text = f"{row['status']} {row['remarks']}"
        for cause in find_causes(text, direction):
            found.append(Evidence(cause, row["date"], f"Ops_Tracker.xlsx sheet '{row['sheet']}' row {row['excel_row']}",
                                  row["remarks"][:160], 2))

    for email in data.emails.get(job_no, []):
        text = email_text(email["file"])
        if ROUTINE_MAIL_RE.search(text[:300]):
            continue
        external = not email["from_domain"].startswith("selatbestari")
        for cause in find_causes(text, direction):
            line = next((l for l in text.splitlines() if CAUSE_RES[cause].search(l)), text.splitlines()[0])
            found.append(Evidence(cause, email["date"][:10], f"email {email['file']} (from {email['from_domain']})",
                                  line.strip()[:160], 2 if external else 1))
    return found


def build_timeline(job: dict, data: Data, evidence: list[Evidence]) -> list[dict]:
    events = []
    label = "ETA" if job["direction"] == "IMPORT" else "ETD"
    if job.get("eta_etd"):
        events.append({"date": job["eta_etd"], "event": f"{label} {job['vessel']}", "source": "job list"})
    customs = data.customs.get(job["job_no"])
    if customs:
        if customs["submitted"]:
            events.append({"date": customs["submitted"], "event": f"{customs['form_type']} submitted", "source": "SE16_CUSREF"})
        if customs["approved"]:
            events.append({"date": customs["approved"], "event": f"{customs['form_type']} approved", "source": "SE16_CUSREF"})
    for permit in data.permits.get(job["job_no"], []):
        if permit["applied"]:
            events.append({"date": permit["applied"], "event": f"permit applied ({permit['permit_type']})", "source": "SE16_PRMMST"})
        if permit["approved"]:
            events.append({"date": permit["approved"], "event": "permit approved", "source": "SE16_PRMMST"})
    for c in data.containers.get(job["job_no"], []):
        for column, name in [("discharged", "discharged"), ("gate_out", "gate out"), ("gate_in", "gate in"),
                             ("empty_returned", "empty returned")]:
            if c[column]:
                events.append({"date": c[column], "event": f"{c['container_no']} {name}", "source": "container list"})
    for item in evidence:
        if item.when:
            events.append({"date": item.when[:10], "event": f"{item.cause}: {item.text[:90]}", "source": item.source})
    return sorted(events, key=lambda e: e["date"])


def hold_intervals(job: dict, data: Data, evidence: list[Evidence], cause: str) -> list[tuple[str, date, date]]:
    """When was the shipment held for this cause? From the system dates when we have them."""
    customs, holds = data.customs.get(job["job_no"]), []
    gate_out = min((day(c["gate_out"]) for c in data.containers.get(job["job_no"], []) if c["gate_out"]), default=None)
    if cause in CUSTOMS_CAUSES | {"CUSTOMS_DELAY", "K2_QUERY"} and customs:
        start = day(customs["submitted"])
        end = day(customs["approved"]) or TODAY
        if start:
            holds.append((cause, start, end))
    elif cause in {"PERMIT_PENDING", "EXPORT_PERMIT_PENDING"}:
        for permit in data.permits.get(job["job_no"], []):
            start, end = day(permit["applied"]), day(permit["approved"]) or TODAY
            if start:
                holds.append((cause, start, end))
    if not holds:          # from the first evidence date until the box moved on
        dates = sorted(day(e.when) for e in evidence if e.cause == cause and day(e.when))
        # import: until the full box left the port; export: until the full box came back in (gate in)
        column = "gate_out" if job["direction"] == "IMPORT" else "gate_in"
        moved = min((day(c[column]) for c in data.containers.get(job["job_no"], []) if c[column]), default=None)
        if dates:
            holds.append((cause, dates[0], moved if moved and moved >= dates[0] else TODAY))
    return holds


def explain(job_no: str, data: Data) -> Explanation:
    job = data.jobs[job_no]
    result = Explanation(job_no, job["direction"], job["status"])
    evidence = collect_evidence(job_no, data)
    # A late customs approval supports the customs cause that the messages name (examination,
    # valuation ...). With no message naming one, it stays a general customs delay.
    named = defaultdict(int)
    for item in evidence:
        if item.cause in CUSTOMS_CAUSES:
            named[item.cause] += item.weight
    for item in evidence:
        if item.cause == "CUSTOMS_DELAY" and named:
            item.cause = max(named, key=named.get)
    scores: dict[str, int] = defaultdict(int)
    for item in evidence:
        scores[item.cause] += item.weight
    ranked = sorted(scores.items(), key=lambda kv: -kv[1])

    if not ranked or ranked[0][1] < 2:
        result.note = "Not enough evidence: no system record, carrier/customs message or tracker remark shows a cause."
    else:
        top, top_score = ranked[0]
        result.primary_cause = top
        result.confidence = "high" if top_score >= 4 and (len(ranked) == 1 or top_score >= 2 * ranked[1][1]) else "medium"
        if top in CAUSES:
            _, _, procedure, section, payer = CAUSES[top]
            result.procedure, result.responsible = f"{procedure} §{section}", payer
        elif top == "CUSTOMS_DELAY":
            result.procedure = "POL-01 §3"
            result.responsible = "consignee (customs query, examination, permit or duty: POL-01 §3); the type of query is not recorded"
        else:
            result.responsible = "needs review"
        if len(ranked) > 1 and ranked[1][1] >= 0.8 * top_score:
            second = ranked[1][0]
            result.confidence = "conflicting"
            result.note = (f"Conflicting evidence: {top} (score {top_score}) and {second} (score {ranked[1][1]}). "
                           "A person must decide; do not state one cause as fact.")

    result.evidence = [asdict(e) for e in sorted(evidence, key=lambda e: (-e.weight, e.when))][:8]
    result.timeline = build_timeline(job, data, evidence)
    result.mismatches = data.mismatches.get(job_no, [])
    holds = []
    for cause, _ in ranked[:2]:
        holds += hold_intervals(job, data, evidence, cause)
    holds.sort(key=lambda h: h[1])
    result.dd = compute_dd(job, data.containers.get(job_no, []), data.tariff, holds)
    billed = sum(float(c["amount_myr"]) for c in data.charges.get(job_no, []) if c["code"] in {"DEM", "DET"})
    if billed:
        result.dd["billed_dem_det_myr"] = round(billed, 2)
    if (result.primary_cause == "NOT_ENOUGH_EVIDENCE" and not billed and result.dd.get("total_myr") == 0
            and all("note" not in c and "still out" not in c["to"] for c in result.dd.get("containers", []))):
        result.primary_cause, result.confidence = "NO_DELAY_FOUND", "high"
        result.note = "Every container came back within free time and no hold is recorded."
    return result


def print_report(e: Explanation) -> None:
    print(f"=== {e.job_no} ({e.direction}, status {e.status}) ===")
    print(f"Most likely cause : {e.primary_cause}  [confidence: {e.confidence}]")
    if e.responsible:
        print(f"Responsible party : {e.responsible}   (procedure {e.procedure})")
    if e.note:
        print(f"Note              : {e.note}")
    print("Evidence:")
    for item in e.evidence:
        print(f"  [{item['weight']}] {item['cause']:<24} {item['when'] or '':<10} {item['source']}")
        print(f"        \"{item['text']}\"")
    print("Timeline:")
    for event in e.timeline:
        print(f"  {event['date']}  {event['event'][:95]}")
    dd = e.dd
    if "error" in dd:
        print(f"D&D: {dd['error']}")
    else:
        print(f"D&D ({dd['carrier']}, {dd['free_days']} free days, {dd['basis']}):")
        for c in dd["containers"]:
            if "note" in c:
                print(f"  {c['container']}: {c['note']}")
            else:
                print(f"  {c['container']} {c['size']}ft {c['from']} -> {c['to']}: {c['days_used']} days used, "
                      f"{c['chargeable_days']} over free time, RM {c['amount_myr']:,.2f}")
        print(f"  TOTAL RM {dd['total_myr']:,.2f}" + (f"   (billed DEM/DET in job system: RM {dd['billed_dem_det_myr']:,.2f})"
                                                     if "billed_dem_det_myr" in dd else ""))
        for cause, part in dd["by_cause"].items():
            payer = (CAUSES[cause][4] if cause in CAUSES else
                     "consignee (POL-01 §3)" if cause == "CUSTOMS_DELAY" else "needs review")
            print(f"    {cause:<26} {part['days']:>3} container-days  RM {part['myr']:>9,.2f}  -> {payer}")


def main() -> None:
    data = Data()
    if "--all" in sys.argv:
        out, counts = MASKED / "explanations.jsonl", defaultdict(int)
        with open(out, "w", encoding="utf-8") as handle:
            for job_no in sorted(data.jobs):
                e = explain(job_no, data)
                counts[(e.primary_cause, e.confidence)] += 1
                handle.write(json.dumps(asdict(e), ensure_ascii=False, default=str) + "\n")
        print(f"Wrote {out}")
        for (cause, confidence), n in sorted(counts.items(), key=lambda kv: -kv[1]):
            print(f"  {n:>3}  {cause:<26} {confidence}")
        return
    for job_no in sys.argv[1:]:
        if job_no.upper() not in data.jobs:
            print(f"{job_no}: no such job")
            continue
        print_report(explain(job_no.upper(), data))
        print()


if __name__ == "__main__":
    main()