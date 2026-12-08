# ATLAS: Freight Hold Assistant

**Author:** Nurin Qistina binti Zairil Anuar · Capstone 2 · December 2026

## About this project
When a shipping container is stuck at Port Klang, the importer or exporter pays every day it waits. The charges are called **demurrage and detention (D&D)**. The first thing the customer asks is: *"Why is my container held, and why am I being charged?"*

At a freight forwarder, the answer is spread across many places:
- an old job system;
- an Excel tracker;
- a shared mailbox;
- hundreds of PDFs and scanned documents;
- a folder of procedures, some of them out of date.

A staff member needs about 40 minutes to piece the answer together for every question. All the while, customers' personal data (names, phone numbers, even ID card copies) is copied around freely.

**ATLAS** (Advanced Tracking & Logistics Assistant System) is a working prototype that does this investigation in seconds, for a fictional company, *Selat Bestari Logistics*:

1. **It explains the hold.** It links every record for a shipment, finds the most likely cause, and builds a timeline that shows where each piece of evidence came from. It calculates the D&D charge in code, split by cause and by who should pay. It says *"not enough evidence"* rather than guessing.
2. **It drafts the reply.** When a customer asks on Telegram, ATLAS prepares a reply that cites the company procedure (document, section and page). A staff member always checks, edits and approves it before anything is sent.
3. **It protects personal data.** Names, phone numbers, IC numbers and other personal details are replaced with tokens such as `[PERSON_3]` before the AI sees anything. ID card scans never leave the computer.

**Results on the project data:**

| | |
| --- | --- |
| D&D calculated in code vs amount billed | 58 of 58 jobs exactly equal |
| Documents read (text and OCR) | 487, of which 80% linked to their shipment |
| Privacy leak test | PASS: no personal data in 1,071 files |
| Right procedure found first | 18 of 21 questions (keyword search: 16 of 21) |
| Time to answer one question | about 42 minutes before, about 5 minutes after |
| AI cost | about USD 0.00025 per question |
| Replies sent without staff approval | 0 |

> The company, the customers and all data are fictional teaching material. This repository contains **code and documentation only**; no data files are published.

## Problem
Customers (importers and exporters) ask on Telegram and email "why is my container held?" and "why was I charged D&D?". Today an operations executive answers by hand:

- finding the job in the legacy job system, the Excel tracker and the shared mailbox;
- opening invoices, packing lists, B/Ls and scanned permits;
- looking up the right procedure (and avoiding superseded versions);
- working out D&D days with a calculator;
- writing the reply.

This takes about 40 minutes per question. Answers differ between staff, and personal data gets copied around freely.

## What it does
**Built and working**
- Cleans the legacy exports (job system, SE16 tables), the Excel tracker and the mailbox into one record per job, linked by job number, B/L, permit number and container number (ISO 6346 check digit).
- Reads 487 documents: text PDFs, OCR for scans (rotated and poor quality), and bundles split into separate documents. 80% are linked to a job, and mismatches are checked under SOP-IMP-07 §2.2.
- Rule-based cause engine (17 causes) that produces:
  - a timeline and evidence quotes, each with its source;
  - the responsible party and confidence;
  - "not enough evidence" when that is the case.
- D&D days and amount calculated in code, with tiered rates per container and a split by cause and payer. It matched the billed amount on 58 of 58 jobs.
- Privacy gateway and encrypted token vault. The AI and the search index only see masked text. Leak test: PASS on 1,071 files.
- RAG over current procedures and closed cases (hybrid BM25 + multilingual embeddings), with citations that open the PDF at the right page.
- Telegram intake (simulator or a real bot) creates one ticket per message. Customers get shipment details only when their chat is linked.
- AI draft with sources, or a manual hand-over. A person approves; edits are recorded. One reminder email after 2 hours that survives a restart.
- ATLAS web app with three roles. It has dashboards, a ticket workspace, Shipment Intelligence, a staff chatbot, a procedures and closed-case library, notifications and an audit log.

**Designed only**
- Single sign-on and HTTPS deployment, and automatic retention purge jobs.
- Reading the live legacy system through an API instead of exports.
- A local model for the sensitive steps.

## Demo video

Upload `video6107048585554043520_captioned.mp4` to a GitHub issue to get a playable attachment URL, then replace this line with that URL.

## Architecture
```mermaid
flowchart LR
  subgraph Sources["Sources (stay on the company PC)"]
    A[Job system exports<br>SE16 tables] --- B[Excel tracker]
    B --- C[Shared mailbox .eml]
    C --- D[PDFs and scans]
    D --- E[Procedures and<br>closed cases]
  end
  Sources --> CL[Clean and link<br>job / B/L / permit / container]
  D --> OCR[OCR, bundle split,<br>ID cards quarantined]
  OCR --> CL
  CL --> CLEAN[(data/clean<br>staff only)]
  CLEAN --> GW{{Privacy gateway<br>patterns, known numbers,<br>names, structure, final check}}
  GW <--> V[(Encrypted vault<br>token ↔ real value)]
  GW --> MASK[(data/masked<br>AI-safe)]
  MASK --> CE[Cause engine + D&D<br>plain code]
  MASK --> IDX[(Search index<br>masked)]
  TG[Telegram customer] --> W[Worker] --> GW
  CE --> DR[Drafter]
  IDX --> DR
  DR -- masked prompt only --> LLM[(Cloud AI model)]
  DR --> T[(Tickets)]
  T --> UI[ATLAS web app<br>ops / supervisor / admin]
  UI -- approved by a person --> W --> TG
  W --> M[Reminder email]
  classDef new fill:#e8f0fe,stroke:#3478F6
  class CL,OCR,GW,V,MASK,CE,IDX,W,DR,T,UI new
```
Everything to the right of the privacy gateway sees tokens such as `[PERSON_3]` instead of real values. Blue boxes are new.

## How to run
1. **Prerequisites:**
   - Windows 10/11 with Python 3.12 (conda) and Docker Desktop.
   - Tesseract 5.x with `eng`, `msa` and `osd`.
   - The legacy system folder you were given.
2. **Install:**
   ```
   conda create -n freight python=3.12 -y
   conda activate freight
   pip install -r requirements.txt
   ```
3. **Settings:** copy `.env.example` to `.env` and fill in your own values. Create the vault key with `python src/vault.py --new-key`. Do not commit `.env`.
4. **Data:**
   - Set `LEGACY_DIR` to the legacy folder. It must contain `exports/` and `company_files/`.
   - Start the simulator and mailbox with `docker compose up -d testtools` in that folder.
   - Then build everything:
   ```
   python src/clean_all.py
   python src/seed_vault.py
   python src/process_documents.py
   python src/mask_corpus.py
   python src/leak_test.py
   python src/cause_engine.py --all
   python src/build_index.py
   ```
5. **Users** (no default passwords):
   ```
   python src/manage.py create-admin <username>
   ```
   The admin then creates the operations and supervisor accounts in **User Management** and links customer chats in **Customer Chat Linking**.
6. **Start:** run the following in two terminals, then open http://127.0.0.1:8000.
   ```
   python src/worker.py
   python src/web_app.py
   ```

## Example
Question from a linked customer: *"Why is my container for IM26xxxx held?"* (personal data masked)
- **Cause:** customs HS-code query (`CUSTOMS_HS_QUERY`), high confidence. Payer: consignee. Procedure: SOP-IMP-01 §3.
- **Timeline:** vessel arrival, K1 submitted, customs query email, documents supplied, release, gate-out. Each step shows its source (job system, tracker or email).
- **Evidence:** a quote from the customs query email `[PERSON_2]` forwarded, plus the tracker remark.
- **D&D:** container-days over free time × tiered rate = RM amount, split by cause. This equals the billed amount.
- **Draft reply:** cites SOP-IMP-01 §3.1 p.2 and waits for approval.

## Roles
| | Operations executive | Supervisor | Admin |
| --- | --- | --- | --- |
| Tickets, Shipment Intelligence, chatbot | Own and unassigned tickets | All tickets | No |
| Approve and send replies | Yes | Yes | **No** |
| Reassign tickets, audit log | No | Yes | No |
| Users, chat linking | No | No | Yes |
| Procedures library | Yes | Yes | Yes |

Every route checks the permission on the server (`requires(...)`). A direct request returns 403 even if the button is hidden.

## Procedures, cases and citations
- Only the **current** version of each procedure is indexed. A document whose register entry and PDF footer disagree is left out.
- Chunks are cut by section, and each keeps its page number. Each closed case is one chunk labelled *history*.
- Search is hybrid: BM25 plus `paraphrase-multilingual-MiniLM-L12-v2` (English and Malay), joined by RRF. Questions are routed by import or export direction.
- Results below a minimum score count as "no match", so the bot says it does not know.
- On 24 of our own questions (`tests/rag_questions.csv`), hybrid+direction found the right document first in 18 of 21 answerable questions (keyword search: 16 of 21), in the top 3 in 19 of 21 (keyword: 17 of 21), and correctly said "no match" for 2 of 3 (keyword: 0 of 3).
- Full table: [docs/rag_comparison.md](docs/rag_comparison.md).

## Privacy and PDPA
- Names, IC numbers, phones, emails, addresses, bank accounts, vehicle plates and passports are replaced by tokens before any AI call, embedding or log entry.
- ID card copies are quarantined and never OCR'd into the corpus.
- The only cross-border transfer is masked text to the AI provider. Telegram messages are handled as customer-initiated.
- Leak test: **PASS** on 1,071 files, with a canary check.
- See [Privacy Design Note and DPIA](docs/Privacy.md).

## Security, load and AI harness
- **Security:**
  - scrypt passwords and a lock after 5 failed sign-ins;
  - CSRF tokens and strict same-site cookies with an 8-hour session;
  - server-side roles; no keys in code;
  - only files from the procedure and case folders can be served;
  - every login, edit, approval, send, link and reveal is logged.
- **Load:**
  - The Telegram update id is UNIQUE and the offset is saved after commit, so no message is lost or answered twice.
  - Sends go APPROVED → SENDING → SENT, and a crash leaves SEND_UNCERTAIN instead of a double send.
  - AI calls have a rate limit per hour, a daily cost cap, a cache, a timeout and 3 retries. If the AI is down, tickets become manual replies.
- **Harness:**
  - JSON output is validated, and citations must come from the given sources.
  - Every RM amount must appear in the sources; no promises; no tokens in the reply.
  - Prompt-injection flag; prompt version and trace for each call.
- Details: [docs/security_load_harness.md](docs/security_load_harness.md) and [docs/load_test.md](docs/load_test.md).

## Time saved
| Step | Before (minutes) | After (minutes) |
| --- | --- | --- |
| Read the message, find the job | 3 | 0.5 |
| Job system + tracker lookup | 7 | 0 (on the ticket) |
| Search emails for the reason | 8 | 1 (evidence list) |
| Open and compare documents | 8 | 0.5 (mismatch list) |
| Find the current procedure | 5 | 0.5 (citation) |
| Calculate D&D | 6 | 0.5 (check the figure) |
| Write and check the reply | 5 | 2 (edit and approve) |
| **Total** | **42** | **5** |

Time saved: 37 minutes per question (88%).

**Assumptions:**
- "Before" times are estimated for an experienced executive with all systems open.
- "After" was timed on the prototype from opening the ticket to pressing *Approve and send*.
- Manual replies take longer, about 10 minutes.

## Cost estimate
See [docs/cost.md](docs/cost.md). Model `gpt-6-luna` at USD 0.10 / 0.50 per 1M tokens in / out (OpenAI pricing page, checked 8 Dec 2026). One draft measured 1,044 tokens in and 284 out, which is **USD 0.00025 per question**. At 42 drafts and 40 chatbot questions a day, that is about **USD 0.02 per day**. Ticket questions in the chatbot cost nothing, and repeated prompts are cached.

## Evaluation
Full report: [docs/evaluation_metrics.md](docs/evaluation_metrics.md).

| Measure | Result |
| --- | --- |
| Cause confidence (100 jobs) | 20 high, 57 medium, 22 conflicting (handed to a person), 1 not enough evidence |
| D&D vs billed | 58 of 58 equal |
| Document mismatches | 17 real, 20 cosmetic ignored, 5 within tolerance, 14 OCR checks |
| Documents linked | 393 of 487 (80%) |
| Replies sent without approval | 0 |
| Leak test | PASS |

**Errors found and fixed:**
- D&D was 1 day too high (an inclusive count); fixed by removing the +1.
- OCR invoice quantities were unreliable; these now get a CHECK_OCR verdict instead of being called a mismatch.
- Net weight was read instead of gross; gross weight is now taken from the TOTAL line.
- Closed cases swamped procedures in search; they are now searched separately, with direction routing.
- An upright ID card was read as rotated; both orientations are now tried.

## Assumptions, risks and limits
- The exports are a snapshot. The answer is only as current as the last export.
- **Do not trust the answer when:**
  - confidence is *conflicting* or *not enough evidence*;
  - a document is marked CHECK_OCR;
  - the job has no linked documents;
  - the chatbot says "no match".
- In these cases a person checks the sources.
- Rules cover the 17 causes seen in the data. A new kind of hold falls back to "not enough evidence".
- Name masking depends on the party master and the dictionary. A name that appears only inside free text and nowhere else could be missed; the final check and the leak test reduce this risk.

## Improvement plan
1. **First (1–2 weeks, low cost):**
   - Run in shadow mode for a month: staff answer as usual and compare with ATLAS.
   - Measure real cause accuracy on new jobs, and tune the rules with the team.
2. **Process change:** ask customs agents and hauliers to email a shared, structured address. Most "conflicting" cases come from evidence spread across personal mailboxes.
3. **Integration (1–2 months):**
   - Read the job system through an API instead of exports.
   - Move to HTTPS with single sign-on, and add scheduled retention purges.
4. **Model:** a local model for drafting would keep all text in Malaysia, removing the cross-border transfer. It needs a GPU PC (about RM 8–10k) and an evaluation against the cloud model.
5. **People and risks:**
   - Supervisors must own the approval step and the reminder emails.
   - Risk: staff approve without reading. Mitigation: track edit rates and do spot audits.

## AI assistance
Claude (Anthropic) helped me plan the work and write and debug the code, step by step. I ran everything on my PC and checked the results. The AI never received project data: only counts, file shapes, error messages and masked samples.

**Incident:** the vault key was shown in the chat once. A new key was created and the vault rebuilt; the old key was never committed.

GitHub Copilot also helped prepare the demo captions and review the final submission checklist. No project data was provided to the assistant.

## License
MIT. See [LICENSE](LICENSE).