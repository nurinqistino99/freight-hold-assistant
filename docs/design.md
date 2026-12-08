# Design

## Users and flow
| Who | Does what |
| --- | --- |
| Customer (importer or exporter) | Asks on Telegram |
| Worker | Turns each message into a ticket, masks it and drafts a reply |
| Operations executive | Reviews, edits and approves the reply |
| Supervisor | Sees all tickets, reassigns them and watches overdue reviews |
| Admin | Creates users and links Telegram chats to customers |

| Who does it | What | Why |
| --- | --- | --- |
| Plain code | Cleaning and linking, OCR, mismatch rules, cause rules, timeline, D&D arithmetic, identity checks, ticket states | Must be exact, repeatable and explainable |
| AI | Wording the reply from given facts and sources; answering procedure questions from retrieved sections | Language is where it helps; it never decides facts or amounts |
| Person | Approves every reply and handles conflicting or missing evidence | Accountability, and the PDPA requirement for human review |

## Data linking
1. The **job number** is the main key, used across the job system, tracker and emails.
2. **B/L number** links to the job (from the job system and documents).
3. **Permit or customs form number** links to the job (from SE16).
4. **Container number** is normalised, repaired after OCR and validated with the ISO 6346 check digit. It links to the job through the containers table.
5. A document that mentions another linked document inherits its job. The packing list and invoice are linked through the invoice reference.
6. As a last resort, a shipper + consignee match counts as a *weak* link.

## Assumptions
- Day counts are end date minus start date. This matched the billed amounts.
- Free days and tiered rates follow each carrier's tariff in the company files.
- Weight tolerance is 1% (SOP-IMP-07 §2.2).
- A job's direction comes from its job prefix.
- When system records and messages disagree, system records win (weights: system 3, external email, tracker or mismatch 2, internal 1). Close scores are reported as *conflicting*.