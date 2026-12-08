# Load test (2026-12-08)

## A. 20 staff at once (500 requests)

- Errors: 0  Throughput: 10 requests/s
- Response time median 1827 ms, 95th percentile 3149 ms

## B. AI unavailable (graceful degradation)

- 20 tickets for IM260006: 20 became MANUAL_REPLY with the reason 'AI not available' and the evidence attached
- Lost: 0  Time for all 20: 39.7 s (3 attempts each with back-off, then hand-over)

## C. Same Telegram update twice

- Tickets created: 1 (must be 1)
