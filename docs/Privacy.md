# Privacy Design Note and DPIA

Selat Bestari Logistics Sdn Bhd (data controller) · ATLAS Freight Hold Assistant · Version 1, 8 December 2026 · Author: Nurin Qistina binti Zairil Anuar

## 1. Purpose and lawful basis
ATLAS answers customers' questions about their own shipments and helps staff find procedures. Using personal data for this is part of the freight-forwarding contract with the customer, and of the company's legitimate business. No new purpose is created and no data is sold or profiled.

## 2. Personal data map
| Source | Personal data found | Sensitive? | How ATLAS treats it |
| --- | --- | --- | --- |
| Job system export (jobs, charges) | Contact person names, phone, email on some jobs | No | Cleaned to `data/clean` (staff only). Free-text fields are masked for `data/masked` |
| SE16 party master | Company and sole-proprietor names (some are a person's name), addresses, phone, email, bank account, IC numbers of sole proprietors | IC is a national identifier | Allow-list of columns. IC, bank and phone are never copied into the corpus; names become `[ORG_INDIVIDUAL_n]`/`[PERSON_n]` |
| Excel tracker | "Cust contact" column (names and phone numbers), free-text remarks with names | No | The "Cust contact" column is dropped on read; remarks go through the gateway |
| Shared mailbox (.eml) | Sender and recipient names and emails, signatures with phone numbers, greetings ("Dear Encik …"), forwarded threads | No | Headers reduced to roles; the body goes through all gateway layers |
| PDF documents (invoice, packing list, B/L, permits) | Shipper and consignee contact names, addresses, phone, email, signatures | No | Text layer or OCR, then the gateway; only masked fields are kept in `documents.csv` |
| Scans and images | **ID card copies** (photo, IC number, address), handwritten names, stamps | **Yes** | ID cards are detected and **quarantined (9)**; their text is never stored or cached; 3 unreadable scans are quarantined too |
| Company files: procedures | Staff names and approvers in the document history | No | Indexed after masking; the citation link opens the original PDF for staff only |
| Company files: closed cases | Customer and staff names, phone numbers in notes | No | Masked before indexing; shown as history only |
| Telegram messages | Chat id, display name, anything the customer types (names, phone, IC) | Possibly | Raw text is kept in the ticket for staff only; the masked copy is what the AI sees |
| Our app database | Staff usernames, staff emails, password hashes, audit log | No | Local SQLite; scrypt hashes; not in git |

## 3. Privacy gateway (`src/gateway.py`)
All text goes through the same gateway before the AI, the embedding model, the index or any log. That includes structured fields, free text, OCR text and customer messages. It works in layers:

1. **Patterns:** IC numbers (with a valid date check), emails, Malaysian phone formats, bank accounts, vehicle plates and passports.
2. **Known numbers:** every phone, IC and bank number from the party master is matched exactly, even when it is written differently.
3. **Dictionary:** party and contact names. This covers sole-proprietor variants and names truncated to 21 characters in SE16, so they still get the same token.
4. **Structure:** titles (Encik, Puan, Mr, Ms), greetings, signatures and "Attn:" lines. A NOT_NAMES list avoids false positives such as "Valued Customer" and "Shipper". Company suffixes are split off.
5. **Final check:** a fresh scan for anything that still looks personal. If it finds something, it raises `LeakBlocked` and the text is not sent.

Each real value is replaced by a stable token (for example `[PERSON_3]` or `[PHONE_2]`). The vault (`vault/vault.db`) stores the real value **encrypted with Fernet**. Lookups use an HMAC, so plain values are never stored. Only staff can reveal a value, and each reveal is written to the audit log.

**Images:** ID card copies are never sent to OCR output files, the index or the AI. Other scans are OCR'd locally (Tesseract) and the text is masked like any other text. No image is ever sent to a cloud model.

## 4. What the AI model receives
- Masked prompt only: the masked customer message, masked evidence quotes, D&D figures and procedure sections. It never receives the party master, an IC number, an image or the vault.
- `llm.py` runs `assert_clean` on every prompt before sending it. The trace in `logs/llm_calls.jsonl` stores only the masked prompt.
- Embeddings are computed **locally** (fastembed, in the `models/` folder). Index text never leaves the PC.

## 5. Leak test (`src/leak_test.py`)
- **What it scans:** `data/masked`, the search index, `logs/` and every traced prompt.
- **What it looks for:** every real value from the vault and the clean data (names, phones, emails, IC numbers), plus the patterns.
- **Canary:** planted fake values must be found. This proves the scanner works.
- **Result on 8 Dec 2026:** canary PASS, 1,071 files scanned, **0 findings, PASS**.
- **Earlier failure:** 4 names in `documents.csv`. Fixed by masking every field and running `assert_clean` on each row.

## 6. Cross-border transfer (PDPA s.129, as amended)
Since 1 April 2025, amended s.129 allows a transfer abroad when the destination has a substantially similar law or an equivalent level of protection, or when another listed condition applies (for example consent, or performance of the contract). The Commissioner's *Cross Border Personal Data Transfer Guidelines* (29 April 2025) describe a Transfer Impact Assessment (TIA) for this.

| What leaves Malaysia | Why | Safeguards | Remaining risk |
| --- | --- | --- | --- |
| Masked prompt text to the cloud AI provider (OpenAI-compatible API) | Drafting replies and answering procedure questions | Masking before sending, final check, no images, no party master; API terms say data is not used for training; daily cost cap; cache to reduce calls | A name that the gateway misses inside free text. Reduced by the leak test; residual risk is low |
| Telegram messages and our approved replies | The customer chose Telegram to contact us; the reply is needed to perform the contract (s.129(3)) | A reply goes only to a chat an admin linked to that customer; nothing is sent without approval; replies contain no IC, bank or other third-party data | Telegram's servers are outside Malaysia; the customer started the conversation there |

**TIA summary (AI provider):**
- **Data:** masked business text only.
- **Recipient:** a processor bound by its API terms (no training on API data, retention limited).
- **Destination law:** comparable protection, with contract terms.
- **Conclusion:** acceptable with the safeguards above. Review the TIA if the provider or model changes.
- **Alternative:** a local model (see the improvement plan), which removes this transfer.

## 7. DPIA (short)
| Risk | Likelihood | Impact | Control | Residual |
| --- | --- | --- | --- | --- |
| Personal data reaches the AI | Low | High | Gateway, final check, leak test | Low |
| Shipment details to the wrong person | Low | High | Admin links chat to party; unlinked chats get a template only; job must belong to that party | Low |
| A reply is sent without review | Very low | Medium | Only `ops`/`supervisor` can approve; state machine; audit log | Very low |
| Invented reason or amount | Medium | Medium | Rules in code; amounts must appear in sources; "not enough evidence" | Low |
| Prompt injection in a message | Medium | Medium | Instructions are treated as data; output validation; flag for staff | Low |
| Vault key or token leaked | Low | High | `.env` not committed; key rotation; vault encrypted | Low |
| Staff misuse of reveal | Low | Medium | Staff only, each reveal audited | Low |

## 8. Governance
- **Access:**
  - Three roles, checked on the server.
  - Re-identification (revealing a token) is for staff only and is audited.
  - Admins manage users but cannot approve replies.
- **Human review:** every customer reply is approved by a person, and their edits are kept.
- **Retention:**

  | Data | Kept for |
  | --- | --- |
  | Tickets and raw messages | 12 months after closing, then deleted |
  | Masked data and index | Rebuilt from the exports when the exports change |
  | AI trace log | 90 days |
  | Audit log | 7 years (business records) |
  | Quarantined ID cards | Not copied; the original stays in the company file store under existing access control |

  The purge job is designed, not yet built.
- **Breach plan:**
  1. Contain: revoke keys, disable accounts, take the repository private.
  2. Assess what and whose data was involved, using the audit log and the leak test.
  3. Notify the Commissioner within 72 hours, and the affected individuals without undue delay where significant harm is likely, as the PDPA Amendment requires.
  4. Fix the cause and record it in the incident log.
- **Repository and video:** contain no data, vault, index, `.env` or screenshots with personal data. These are checked with `git grep` before each push.

## 9. Incident log
| Date | What | Action |
| --- | --- | --- |
| During development | The vault key was shown in the AI coding assistant's chat | A new key was created the same day and the vault rebuilt; the old key was never committed |
| During development | Leak test found 4 names in `documents.csv` | All fields masked and checked; leak test re-run: PASS |
| During development | 3 documents were blocked by the gateway's final check | Added the known-number layer; blocked text was never sent |