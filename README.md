# VERMILION · AI Working Capital Financing Agent (HACK4BIZ Round 2, Topic 1)

An MVP that helps a bank relationship manager (RM) spot an SME's working-capital gap early, size it, compare every eligible financing route (including not borrowing), and prepare a transparent, human-approved recommendation.

**Design principle: rules compute, AI explains, humans decide.**
- A deterministic engine produces every figure and the decision. It reproduces the organiser's practice set exactly (50/50 cash positions, 684/684 eligibility results).
- The language model only explains, asks verification questions and drafts letters from a masked CONTEXT. Every answer is checked for implied approval, untraceable numbers and identity leaks before it is shown.
- The RM approves before anything reaches the customer. The app never disburses, signs or transacts.

> Submission commit: `<fill in: git rev-parse HEAD>` · Video: `<link>`

## Quick start

```bash
python -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python scripts/setup_data.py path/to/H4B_S1_Round_2_Topic_1_dataset.zip
cp .env.example .env                                     # offline by default, no key needed
python -m app.server                                     # http://127.0.0.1:8000
pytest                                                   # 34 tests: practice set, 4 situations, edge cases, guardrails
```

To use a language model instead of the offline template narrator, set in `.env`:
`WCF_LLM_PROVIDER=deepseek` + `DEEPSEEK_API_KEY=...` (default model `deepseek-flash`, OpenAI-compatible endpoint `https://api.deepseek.com`), `WCF_LLM_PROVIDER=anthropic` + `ANTHROPIC_API_KEY=...` (default model `claude-sonnet-5-5`), or `WCF_LLM_PROVIDER=openai` + `OPENAI_API_KEY` (+ `OPENAI_BASE_URL` for any OpenAI-compatible endpoint). Model, temperature and prompts are documented in [docs/PROMPTS.md](docs/PROMPTS.md), generated from the code.

Other scripts:
- `python scripts/batch_run.py` runs all 1,350 cases and writes `outputs/batch_summary.csv` (about 1 minute; 0 errors).
- `python scripts/export_docs.py` regenerates PROMPTS.md, PARAMETERS.md and TESTING.md after any change.

## The journey (what the demo shows)

| Step | Screen | What happens |
|---|---|---|
| 0 | Consent | RM records CIC + data-use consent (assumed given in the sandbox, logged with time and actor). Nothing is computed before it. |
| 1 | Analyze | Cash on hand, 12-month bank flows, gross margin vs opex, EBITDA trend, receivables (overdue / confirmed / concentration), payables due in 13 weeks, recurring costs, debt and unused limits, collateral. Liquidity-risk drivers mapped to the shared pain-point catalogue (P01-P16). Data-conflict checks (D01-D14). |
| 2 | Forecast | 26-week B(k) per Appendix A; **factual deficit shown separately from the safety buffer**; first negative week, low point, recovery week, 13-week view; bank-method cross-check; what-if (supplier extension, customer paying late/early). |
| 3 | Evaluate | Every in-scope product screened on the 10 binding conditions (blocking condition shown), then amount, coverage, rate, total cost, disbursement days vs date needed, days of use vs tenor, collateral, documents, risk. Non-credit options sized by re-running the forecast. |
| 4 | Recommend | Borrow or not; amount and timing; product or other action; **named repayment source and date**; risks; rationale; documents (bank fetches vs customer supplies); net benefit; VPBank alternative and what would make it better; conditional advice. |
| AI | Assistant | RM brief, data-verification questions, customer letter, free Q&A. Each answer shows model, prompt hash and guard status. |
| 5 | RM review | RM edits the letter and approves / requests changes / rejects. The customer view returns HTTP 403 until approved. |

Every figure on screen has an ⓘ tooltip with its source column or formula (`wcf/trace.py`).

## Method (summary; values and rationale in [docs/PARAMETERS.md](docs/PARAMETERS.md))

- **Cash position:** B(0) = `tien_kha_dung_vnd`; B(k) = B(k−1) + `thu_ky_vong_vnd` − `chi_ky_vong_vnd`. Open invoices are not added again because the forecast already contains them. USD balances are excluded.
- **Safety buffer:** 14 days of operating cost, at least 30 million. **Need** = max(0, buffer − min B), rounded up to the million. Factual deficit = max(0, −min B).
- **Date needed:** `ngay_chi_trong_yeu` if present, else the first week below the buffer. Self-funding days extend the time available.
- **Amount** = min(need, product cap, funding source × advance rate). **Cost** = amount × (rate × days/365 + fee). Rates are interpolated inside the catalogue range by CIC group (illustrative, as the data package states).
- **Days of use** run to the named repayment source (confirmed receivable, order collection, export documents, marketplace payout, harvest) or, for general lines, to the week the balance is back above the buffer. If that happens after week 26, it is extrapolated and flagged.
- **Ranking:**
  1. Hard gates: Appendix A, minimum ticket, tenor ≤ 1.5×, and no financing of a loss-making contract.
  2. Score: coverage 34%, cost 36%, timeliness 16%, tenor 14%. When the payment is ≤ 4 days away and the owner cannot self-fund, weights switch to timeliness 40%.
  3. Ties go to the lower cost, then the faster product.
- **Decisions:**
  - No need → `khong_can_von`.
  - Gap only after week 13 → `chua_can_vay_ngay`.
  - Structural operating loss → `khong_nen_vay_thieu_hut_co_cau`.
  - Gap caused by a loss-making signed contract → `khong_nen_vay_hop_dong_lo`.
  - No recovery and no improving trend → `khong_nen_vay_ngan_han`.
  - Best product covers ≥ 70% → borrow. The existing limit is combined first if this saves ≥ 5 million.
  - 45-70% coverage → partial + owner funds, or a combination.
  - Otherwise → `khong_du_dieu_kien_tin_dung` with non-credit actions.

Distribution over all 1,350 cases (outputs/batch_summary.csv):
- 160 overdraft, 160 working-capital loan, 150 factoring, 130 existing limit, 115 order finance, 95 marketplace, 85 supply chain, 85 fintech, 85 export, 70 agriculture.
- 120 no need, 50 not eligible, 25 structural loss (do not borrow), 20 loss-making contract (do not borrow).

## Testing (four required situations)

Full input / output / reasoning: [docs/TESTING.md](docs/TESTING.md) (generated from the running engine). Automated: `tests/`.

| Situation | Case | Result | Why it is right |
|---|---|---|---|
| Shortage, several alternatives | SME0009 (market) | Negative from week 4 (24-30/12) because a 5.78bn supplier bill falls due on 25/12. Factual deficit 4.96bn; need 5.31bn with the 346m buffer; recovers in week 21. **P-MB-WC** inventory-backed loan, 5.31bn, ~220m over 118 days. VPBank alternative **P-VPB-REV** costs ~32m more; it would win if VPBank prices at ≤ 9.74% or the money is needed within 8-9 days. | Both cover 100% and arrive before 25/12; MB is cheaper. Factoring is blocked only because the chain-store receivables are unconfirmed, so the agent gives conditional advice. The supplier-extension option is sized at ~499m. |
| VPBank-scope advisory | SME1091 (VPBank only) | Negative weeks 3-10; factual deficit 3.16bn, need 4.04bn; recovers in week 11 when the confirmed 5.519bn receivable is collected (11/02/2027). **P-VPB-FACT** factoring of that receivable, ~98m over 54 days, 4-day disbursement. | Factoring the receivable that ends the gap matches tenor and repayment source. P-VPB-REV is blocked by condition 10 (CIC 2, no collateral). The limit, OD-HDDT and GROW cover ≤ 12%. Non-credit options are compared: supplier extension, overdue collection, early payment. |
| Borrowing not appropriate | SME0007 (market) | Gross margin 15.2% vs opex 25.1%; EBITDA about −240m/month; balance falls to −3.08bn by week 26 and never recovers. **Do not borrow.** | Six products are eligible on paper (real estate 6.7bn), so a bank could lend. The loan would only fund losses, with no repayment source. The agent recommends repricing/cost action, collections and owner funds. |
| Team-selected: household business | SME1301 (VPBank, Hộ kinh doanh) | No financial statements. Assessed on account flows, e-invoices and tax filings (flag D14). **P-VPB-HKD** 1.47bn; recovery extrapolated beyond week 26 and flagged for the RM. | Enterprise-only products are excluded (condition 1). The document list uses the household registration and the tax declaration instead of financial statements. |

Edge cases covered by tests:
- Loss-making contract (SME0011 → do not finance).
- Overdue debt (SME0006 → no credit option).
- No shortage (SME0003).
- Marketplace revenue pending blocks unsecured credit (SME0018).
- What-if reduces the need.
- Guard blocks approval language, invented numbers and identity leaks.
- Consent required (409) and customer view locked until approval (403).

## Assumptions

- Dates follow the case: evaluation 03/12/2026, week 1 = 3-9/12/2026. Disbursement days are calendar days.
- Interest rates are illustrative except where `co_so_lai_suat = cong_khai`. The CIC position inside each range is our pricing assumption.
- Net benefit = financed amount × gross margin / (1 − gross margin) − cost of funds. This assumes financed purchases are sold at the current margin.
- Product-specific documents (config/documents.json) follow Circular 39/2016/TT-NHNN. The dataset only provides general documents.
- Supplier extension = 30 days. Overdue receivables are shown as upside, not counted, until the customer confirms a date.

## Limitations

- Forecast quality depends on the reference forecast in the data package. We do not re-forecast from transactions (roadmap).
- One combination rule only (existing limit + one product, or top two products). No rate negotiation; no Tết bonus or tax modelling (not in the data).
- The offline narrator is template-based. With an API key, model answers are still bounded by the guard and fall back to templates.
- The language model is an external API. Only masked, synthetic, pre-computed figures leave the app (no names, tax codes, account numbers). In production a bank would use an approved or self-hosted model under its data-residency rules; the provider is a configuration switch.
- Single-user sandbox state in `runtime/` (JSON), no authentication: production would use the bank's IAM and database.

## Repository map

```
config/            parameters.json (every rule value + rationale), documents.json
wcf/               engine: data, analyze, forecast, eligibility, evaluate, recommend, pipeline, trace, privacy, audit
wcf/agent/         prompts, context (masked), llm (HTTP), guard, narrator (offline), agent (orchestration)
app/               Flask UI (templates, static) + JSON API, SVG charts
scripts/           setup_data, batch_run, export_docs
tests/             practice set, situations & edge cases, guardrails & workflow
docs/              ARCHITECTURE (diagrams), API, PROMPTS, PARAMETERS, TESTING
```

Deliverable mapping:
- API Specification → docs/API.md
- Sequence diagram → docs/ARCHITECTURE.md
- Prompt Engineering Document → docs/PROMPTS.md
- Business rules for the BRD → docs/PARAMETERS.md
- README Testing → docs/TESTING.md + the table above

All data is synthetic (HACK4BIZ). Nothing here is a credit decision.
