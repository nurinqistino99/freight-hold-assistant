"""Show statistics and the SHAPE of a few emails, never their content.

Run:  python src/peek_emails.py          (3 sample emails)
      python src/peek_emails.py 6        (6 sample emails)

Sender DOMAINS are printed (they are companies, e.g. carrier.example), not full addresses.
"""
import random
import re
import sys
from collections import Counter
from email import policy
from email.parser import BytesParser

from config import settings
from peek_headers import shape

JOB = re.compile(r"\b(IM|EX)26\d{4}\b", re.I)
CONTAINER = re.compile(r"\b[A-Z]{4}[ -]?\d{6}[ -]?\d\b", re.I)
BL = re.compile(r"\b[A-Z]{4}26\d{8}\b")


def domain(address: str) -> str:
    match = re.search(r"@([\w.-]+)", address or "")
    return match[1].lower() if match else "(none)"


def body_text(message) -> str:
    part = message.get_body(preferencelist=("plain", "html"))
    return part.get_content() if part else ""


def main() -> None:
    sample_size = int(sys.argv[1]) if len(sys.argv) > 1 else 3
    files = sorted((settings.exports_dir / "emails").glob("*.eml"))
    parser = BytesParser(policy=policy.default)

    from_domains, header_names, attachments = Counter(), Counter(), Counter()
    with_job = with_container = with_bl = with_none = 0
    messages = []
    for path in files:
        message = parser.parse(path.open("rb"))
        messages.append((path.name, message))
        from_domains[domain(message["From"])] += 1
        header_names.update(message.keys())
        for part in message.iter_attachments():
            attachments[part.get_content_type()] += 1
        text = f"{message['Subject']} {body_text(message)}"
        found = [bool(JOB.search(text)), bool(CONTAINER.search(text)), bool(BL.search(text))]
        with_job += found[0]
        with_container += found[1]
        with_bl += found[2]
        with_none += not any(found)

    print(f"=== {len(files)} emails ===")
    print(f"headers used      : {dict(header_names.most_common(12))}")
    print(f"sender domains    : {dict(from_domains.most_common(20))}")
    print(f"attachments       : {dict(attachments) or 'none'}")
    print(f"mention a job no  : {with_job}")
    print(f"mention container : {with_container}")
    print(f"mention a B/L     : {with_bl}")
    print(f"mention none      : {with_none}  (not about a shipment, or linked another way)")
    print(f"file names look like: {sorted({shape(name) for name, _ in messages})[:5]}")

    random.seed(1)
    for name, message in random.sample(messages, min(sample_size, len(messages))):
        print(f"\n--- sample: {shape(name)}  from domain {domain(message['From'])}")
        print(f"    Subject: {shape(message['Subject'])}")
        for line in body_text(message).splitlines()[:25]:
            if line.strip():
                print(f"    | {shape(line)}")


if __name__ == "__main__":
    main()