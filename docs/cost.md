# Cost estimate per run

## Measured tokens
Run `python src/cost_report.py`. It reads `logs/llm_calls.jsonl` and prints the average tokens in and out per paid call, for each prompt version.

| Prompt | Calls | Avg tokens in | Avg tokens out |
| --- | --- | --- | --- |
| draft_reply_v1 | 21 successful (63 failed calls with 0 tokens left out) | 1,044 | 284 |
| chatbot_v1 | not yet measured; estimated from prompt size | about 1,500 | about 250 |

## Price
- **Model:** `gpt-6-luna` (OpenAI)
- **Price per 1M tokens:** input USD 0.10 (cached input USD 0.01), output USD 0.50
- **Source:** OpenAI API pricing, https://developers.openai.com/api/docs/pricing (Luna prices set at the GPT-6 launch, 22 Sep 2026), checked 8 Dec 2026

## Cost per question and per day
Cost per call = tokens in / 1,000,000 × input price + tokens out / 1,000,000 × output price.

One draft: 1,044 × 0.10 / 1,000,000 + 284 × 0.50 / 1,000,000 = USD 0.000104 + 0.000142 = **USD 0.000246 per question**. This matches the cost logged by `llm.py` for those calls.

**Volume assumption:**
- 100 jobs in the export period, about 60 customer questions per working day across Telegram and email, and about 1.5 questions per hold.
- About 70% of questions get an AI draft. The rest are template replies (unlinked sender, no job), which make no AI call.
- Staff ask the chatbot about 40 procedure questions per day. Ticket questions are answered in code for free.

| | Calls per day | Cost per call | Cost per day |
| --- | --- | --- | --- |
| Drafts | 42 | USD 0.000246 | USD 0.0103 |
| Chatbot | 40 | USD 0.000275 | USD 0.0110 |
| **Total** | | | **USD 0.021 per day** (about USD 0.47, roughly RM 2, per month at 22 working days) |

The `AI_DAILY_CAP_USD` cap protects against runaway cost.

**How to reduce cost:**
- The cache already returns repeated prompts for free.
- Send only the top 3 procedure sections instead of 5.
- Use a smaller model for chatbot questions.
- Embeddings already run locally at no cost.
- A local model would remove the per-token cost altogether.