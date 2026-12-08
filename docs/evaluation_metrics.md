# Evaluation metrics (measured 2026-12-08)

## 1. Cause engine (100 jobs)

- Confidence: {'medium': 57, 'conflicting': 22, 'high': 20, 'none': 1}
- Not enough evidence (no invented reason): 1; conflicting evidence handed to a person: 22

| Cause | Jobs |
| --- | --- |
| CUSTOMS_DELAY | 31 |
| CUSTOMS_HS_QUERY | 18 |
| MISSED_CUTOFF | 12 |
| EXPORT_PERMIT_PENDING | 5 |
| DOCUMENT_MISMATCH | 5 |
| DUTY_UNPAID | 5 |
| ROLLED_CARGO | 4 |
| CUSTOMS_EXAMINATION | 4 |
| NO_DELAY_FOUND | 3 |
| VGM_LATE | 2 |
| DO_NOT_RELEASED | 2 |
| CUSTOMS_VALUATION_QUERY | 2 |
| PERMIT_PENDING | 2 |
| DECLARATION_NOT_SUBMITTED | 2 |
| NOT_ENOUGH_EVIDENCE | 1 |
| EMPTY_SHORTAGE | 1 |
| K2_QUERY | 1 |

## 2. D&D amount: calculated in code vs billed in the job system

- Jobs with billed DEM/DET: 58
- Exactly equal: 58 (100%)
- Within 5%: 0
- Different: 0

## 3. Document mismatches (rule SOP-IMP-07 v3 §2.2)

- By verdict: {'CHECK_OCR': 14, 'WITHIN_TOLERANCE': 5, 'MISMATCH': 17, 'COSMETIC': 20}
- Real mismatches by field: {'bl_no': 4, 'shipper': 1, 'consignee': 7, 'gross_weight_kg': 4, 'quantity': 1}
- COSMETIC and WITHIN_TOLERANCE are ignored on purpose; CHECK_OCR goes to a person.

## 4. Documents

- Documents: 487 (by source {'text layer': 279, 'OCR': 208})
- Linked to a job: 393 (80%)
- Quarantined: {'unreadable scan': 3, 'ID card copy': 9}

## 5. Tickets: drafts versus manual hand-over

- Status: {'MANUAL_REPLY': 23, 'SENT': 1}
- AI drafts: 0; tickets edited before approval: 1
- Replies sent without approval: 0 (must be 0)

## 6. AI calls (measured)

- Calls: 64 (63 cached or failed)
- Average tokens in 21, out 23; average cost USD 0.00001 per call
- Prompt versions: {'draft_reply_v1': 63, 'ping_v1': 1}

## 7. Leak test (from logs/leak_test_report.md)

Canary check (scanner finds planted fake data): PASS
Files scanned: 1071
Findings: none
RESULT: PASS

## 8. Search comparison (from docs/rag_comparison.md)

| Mode | doc@1 | doc@3 | section@3 | no-match correct |
| --- | --- | --- | --- | --- |
| keyword | 16/21 | 17/21 | 14/21 | 0/3 |
| semantic | 17/21 | 18/21 | 12/21 | 2/3 |
| hybrid | 17/21 | 18/21 | 13/21 | 2/3 |
| hybrid+direction | 18/21 | 19/21 | 13/21 | 2/3 |
| documents | 17/21 | 18/21 | n/a | 2/3 |
| Question | Expected | keyword | semantic | hybrid | hybrid+direction | documents |
| --- | --- | --- | --- | --- | --- | --- |
| customs asked a question about our K1 how fast must we answer | SOP-IMP-01 §3.1|3.3 | SOP-IMP-01 §2.1 ✓ | SOP-IMP-01 §7.1 ✓ | SOP-EXP-02 §3.1 top3 | SOP-IMP-02 §2.1 top3 | SOP-IMP-01 ✓ |
| Kastam tanya pasal kod HS barang kami. Dokumen apa kena minta dari customer? | SOP-IMP-01 §3.2|4 | SOP-IMP-01 §1.1 ✓ sec✓ | SOP-IMP-01 §4.4 ✓ sec✓ | SOP-IMP-01 §4.1 ✓ sec✓ | SOP-IMP-01 §4.1 ✓ sec✓ | SOP-IMP-01 ✓ |
| customs thinks our declared price is too low. what proof do we need | SOP-IMP-02 §3.1|4 | SOP-IMP-02 §2.1 ✓ sec✓ | SOP-IMP-02 §2.1 ✓ sec✓ | SOP-IMP-02 §2.1 ✓ sec✓ | SOP-IMP-02 §2.1 ✓ sec✓ | SOP-IMP-02 ✓ |
