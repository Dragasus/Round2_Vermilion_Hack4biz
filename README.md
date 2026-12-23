# VERMILION · AI Working Capital Financing Agent (HACK4BIZ Round 2, Topic 1)

> Code commit: `c193b90cd1cf9a7145a7ec261e7fe6c188013090` (265 tests plus 1 slow test pass; later commits change documentation only) · Video: `https://drive.google.com/file/d/1RIppmBTNbHa-NLKz0uyU_ZNpyETWqrK1/view?fbclid=IwY2xjawWXEv5leHRuA2FlbQIxMABwZG9mBWJyaWQRMW9vNHpkR1htWm5mODBycUFzcnRjBmFwcF9pZBAyMjIwMzkxNzg4MjAwODkyAAEfWiI2W8SgP1VeZFgaXy_X0mXwhaWLgdoZQR8RL-tA146MsKfCDDYpmtgQcxo_aem_WkbaTZITpYQS8ZchV1qoGw`

## Executive summary

VERMILION helps a VPBank SME relationship manager (RM) spot a working-capital gap weeks early, size it, compare every way to cover it (including not borrowing) and send the customer advice only after the RM approves. **Rules compute, AI explains, humans decide:** a deterministic engine produces every figure and decision; the language model only explains and drafts, on masked data and behind a guard; the app never disburses, signs or transacts.

| 50 / 50 | 684 / 684 | 1,350 cases, 0 errors | 8 h → 5.2 h per case |
|---|---|---|---|
| cash positions match the organiser's practice set | eligibility results match the practice set | every synthetic case runs end to end with a decision | target: 2.8 hours saved (−35%, Base case), proven or rejected in an 8-week pilot |

**Workflow:** radar spots who runs short → consent → position and data checks → 26-week forecast → every option compared, including not borrowing → financing plan or "do not borrow" → RM approves, adjusts or flags → customer page.

**Contents:** [Executive summary](#executive-summary) · [Deliverable mapping](#deliverable-mapping) · [Quick start](#quick-start) · [Configuration](#configuration) · [Demo walkthrough](#demo-walkthrough) · [What each screen does](#what-each-screen-does) · [Method](#method) · [Security and governance](#security-and-governance) · [Learning from RM decisions](#learning-from-rm-decisions) · [Testing](#testing) · [Assumptions](#assumptions) · [Limitations](#limitations) · [Repository map](#repository-map)

## Deliverable mapping

| Deliverable (case brief) | Where |
|---|---|
| Project overview (≤ 10 slides) | Submitted file (.pptx) |
| Business Requirements Document | Submitted file (.docx); rule values in [docs/PARAMETERS.md](docs/PARAMETERS.md) |
| Business flow | Submitted PDF 03; source [docs/diagrams/business-flow.html](docs/diagrams/business-flow.html) |
| Use cases | Submitted PDF 04 |
| UI mockup | Submitted PDF 05; working screens in this app ([What each screen does](#what-each-screen-does)) |
| Sequence diagrams | Submitted PDF 06; [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) |
| API specification | Submitted PDF 07; [docs/API.md](docs/API.md) |
| Prompt engineering document | Submitted PDF 08; [docs/PROMPTS.md](docs/PROMPTS.md) |
| Source code | This repository, code commit `c193b90` |
| README with testing | This file, [Testing](#testing), and [docs/TESTING.md](docs/TESTING.md) |
| Demo video (3–5 min) | Link at the top of this file |

## Quick start

```bash
python -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python scripts/setup_data.py path/to/H4B_S1_Round_2_Topic_1_dataset.zip
cp .env.example .env                                     # offline by default, no key needed; set WCF_VAULT_KEY and WCF_SECRET_KEY (see below)
python -m app.server                                     # http://127.0.0.1:8000
pytest                                                   # 265 tests in about 45 s: practice set, 4 situations, advice quality, web gates, guardrails, model client, privacy, several RMs, security, banking views
pytest -m slow                                           # plus 1 check over all 1,350 cases (about 1 minute)
```

The organiser's dataset is not in the repository (`data/` is ignored); `setup_data.py` unpacks it safely. Workflow state (consent, decisions, flags, the encrypted token table, the log) is written to `runtime/`, also ignored. Delete `runtime/` to start a demo from scratch.

Scripts:
- `python scripts/batch_run.py`: all 1,350 cases into `outputs/batch_summary.csv` (about 2 minutes, 0 errors).
- `python scripts/export_docs.py`: regenerates docs/PROMPTS.md, PARAMETERS.md and TESTING.md from the code. Run it after any change to prompts, parameters or the engine.
- `python scripts/seed_feedback.py`: regenerates the synthetic sample decisions in `demo/feedback_seed.jsonl` (about a minute). Run it after a change to `config/*.json`.

## Configuration

All settings go in `.env` (see `.env.example`). Never commit `.env`.

| Setting | Default | What it does |
|---|---|---|
| `WCF_LLM_PROVIDER` | `offline` | `offline` (template narrator, nothing leaves the app), `deepseek`, `anthropic` or `openai` (any OpenAI-compatible endpoint) |
| `DEEPSEEK_API_KEY`, `DEEPSEEK_BASE_URL` | –, `https://api.deepseek.com` | DeepSeek, default model `deepseek-flash`; `WCF_LLM_EFFORT` is sent as `reasoning_effort` (`none` turns thinking off, and only then does `WCF_LLM_TEMPERATURE` take effect) |
| `ANTHROPIC_API_KEY` | – | Claude, default model `claude-sonnet-5-5`; no temperature is sent and `WCF_LLM_EFFORT` (default `low`, shared with DeepSeek) sets the thinking |
| `OPENAI_API_KEY`, `OPENAI_BASE_URL` | – | OpenAI or a compatible endpoint |
| `WCF_LLM_MODEL`, `WCF_LLM_TEMPERATURE`, `WCF_LLM_MAX_TOKENS`, `WCF_LLM_TIMEOUT` | per provider | Model overrides; prompts and parameters are documented in [docs/PROMPTS.md](docs/PROMPTS.md) |
| `WCF_VAULT_KEY` | created in `runtime/vault.key` | AES-256 key for the token table (which token stands for which real value). Make one with `python -c "import os,base64;print(base64.urlsafe_b64encode(os.urandom(32)).decode())"` on the machine that runs the server. Do not change it once data is stored, or old tokens can no longer be mapped back. In production the key lives in the bank's KMS/HSM |
| `WCF_SECRET_KEY` | created in `runtime/secret.key` | Signs the RM cookie (valid 30 days after the last visit) and the form tokens |
| `WCF_ACCESS_CODE` | empty (off) | Shared code a new browser types at `/login` before it gets an RM code; 5 wrong codes and it must wait, 30 s doubling up to 15 min |
| `WCF_COOKIE_SECURE` | 0 | 1 marks the cookie HTTPS-only behind a TLS proxy |
| `WCF_AI_PER_RM_PER_MIN`, `WCF_AI_TOTAL_PER_MIN` | 10, 60 | Model calls per minute per RM and for the server (0 = no limit). Past a limit the model is not called and the template answers, saying how long to wait |
| `WCF_FEEDBACK_SEED` | 1 | 0 leaves the synthetic sample decisions out of the feedback table and the assistant |
| `WCF_DATA_DIR`, `WCF_RUNTIME_DIR` | `data/…`, `runtime/` | Where the dataset and the workflow state are |
| `HOST`, `PORT` | 127.0.0.1, 8000 | Where the web app listens |

Before a demo with a model, make one live call with your own key: the model client (Claude and DeepSeek) is tested against a fake network only.

## Demo walkthrough

A path through the app that shows every requirement in about eight minutes. Open a second browser window in private mode for step 7.

1. **Portfolio** (`/`): the radar says how many VPBank customers run short and when, and who to call first. Ask the assistant in the corner "Who to call first today?" without opening a case; drag its window aside.
2. **Several customers at once:** tick three customers, flag them with one reason ("Missing or incorrect documents"), and see the labels "Flagged · RM001" in the list.
3. **SME0009, shortage with several alternatives:** record consent, read the overview (deficit 4.96bn from 24/12, need 5.31bn), the financing table (MB loan first, VPBank revolving loan as the alternative, factoring blocked until receivables are confirmed) and the evidence chain.
4. **Customer constraint:** type "VPBank only" and see before / after. Approve: the form shows the plan differs from the engine's proposal and asks why (structured feedback).
5. **Assistant on the case:** "From earlier RM decisions" shows what RMs did with similar cases. Ask a question that names a buyer and a phone number; the card says how many values were masked and shows the question as it was sent.
6. **SME0007, do not borrow:** six products are eligible on paper, the agent says not to borrow and sizes the alternatives.
7. **Two RMs:** the private window is RM002. Both open SME1091; RM002 flags it; RM001 approves on the old page and is stopped with "RM002 updated the case at …".
8. **Flagged** (`/flags`): the weekly feedback table (share kept as proposed, reasons for adjusting and flagging, the proposal changed most often), then **Log** (`/audit`): who did what, masked; press "Show real details" on a line, and see that the reveal is logged too.

## What each screen does

| Screen | What happens |
|---|---|
| Portfolio and radar (`/`) | A chart of how many customers start to run short in each week, then the call list: call today / schedule / verify first / no need, with the date and size of the gap and what to say. VPBank account data only (no CIC, no product before consent). Filters by industry and by the team's focus segment (consumer-goods and pharmacy distribution). Tick customers to flag or approve them together (see [Security and governance](#security-and-governance) for the rules). |
| Portfolio assistant | Answers without opening a case: summary, who to call first, which industries and weeks run short, or one customer code ("How much does SME1234 need?", with a link to the case). It reads only the figures already on the page, by customer code. |
| Consent | The RM records CIC and data-use consent (assumed given in the sandbox, logged with time and RM). Every screen and API that reads one case returns HTTP 409 before it. |
| Case: Overview | The answer in one sentence, four tiles (factual deficit, week it starts, need including the buffer, days of financing), the 26-week chart (do nothing / after the loan, buffer line, shaded deficit, big payment and repayment markers), the scenario simulator, next actions and one AI assessment. Temporary vs structural tests, gap drivers (P01-P16), health ratios, weekly flows and formulas open on demand. The data-quality gate (D01-D17) runs first: cash reconciled, receivables de-duplicated, overdue invoices not counted as collected. |
| Case: Financing options | One row per alternative: every eligible product, the closest VPBank product, the best non-credit action and "do nothing", each with coverage, total cost and the last submission date for the money to arrive on the payment day. A row opens its conditions, amount, cost split into interest and fee, collateral, missing documents and risk. Under it: the cheaper dated plan, the VPBank alternative, why #1 beats #2, blocked products with their condition, and the value of one more document. |
| Case: Profile & data | What is missing or conflicting first, then key figures, identity, business and finances, credit and obligations, buyers, suppliers, accounts, documents (customer supplies vs bank already has) and data sources. |
| Case: Advice & review | The memo the RM reads, edits and approves: recommendation, cost, timing, named repayment source marked confirmed or not, alternative, risks, net benefit, evidence chain, documents. Edits need a reason and must pass the guard. A data contradiction blocks approval until the RM confirms how it was verified. A plan different from the engine's proposal needs a reason. Flag = a reason and a next step from two lists (`config/review_options.json`). |
| Scenario and constraints | Sliders (buyers pay later, revenue falls, buffer) recalculate without saving; "Apply" saves them (logged, withdraws any approval). Customer words ("no collateral, money within 9 days"; Vietnamese is understood too) become constraints the engine applies, shown before / after. |
| Assistant (case) | A drawer on the right, or chips next to charts ("Ask AI: why the shortfall?"): RM brief, credit memo and plain version for the owner, questions for the customer, supplier negotiation points, customer letter, free Q&A, and the line "From earlier RM decisions". Each answer card shows the result of the checks, the number of identifying details masked before sending (with the question as sent) and a "draft" label; the prompt hash and the answer source are in the log. The window can be dragged anywhere, resized from its corner and docked again by double-click. |
| Customer page (`/khach/<random token>`) | The plain-language page the RM approved (will I run short, why, what to do, what it costs, what to prepare and when), with set questions answered from that page only. HTTP 403 until approved; changing the numbers withdraws the approval. |
| Flagged (`/flags`) | The weekly feedback table, then every flag ever set with reason, next step, note and status; filters and CSV exports (`/flags.csv`, `/feedback.csv`). |
| Security | Signed RM cookie that expires, optional access code at `/login` with lock-out, form tokens bound to the cookie, actor always taken from the session, customer link `/khach/<random token>` renewed at each approval, request size capped, `Content-Security-Policy` and anti-framing headers. |
| Log (`/audit`) | Every event with time, RM and a masked summary: consent, scenarios, AI calls (prompt hash, guard result, masked values, rate limit), decisions with feedback, bulk actions, conflicts, reveals. |

Point at a key figure to see its source column or formula (`wcf/trace.py`). Charts use three colour families only: blues for money and neutral amounts (darker = more urgent on the call list), greens for what we propose (dashed dark green = the cheaper plan), red only for a shortfall or a loss. Every balance chart says which data and which cut-off date it is computed from. The palette and shapes follow the public site vpbank.com.vn (blue `#1d4289` to green `#00b74f`, navy text `#2e3a5b`, pill controls); no VPBank logo, photo or font is used. vpbank.com.vn sets its text in SVN-Gilroy, a paid font, so the app uses Plus Jakarta Sans, a free geometric sans close to it with full Vietnamese support (SIL Open Font License, `app/static/fonts/OFL-PlusJakartaSans.txt`), served from the app so the demo works offline. Type follows the same site: 15 to 16px body text, semibold headings, 12px card corners and pill buttons. The owner's page addresses the reader directly as "you" in plain English.

**Language.** Every screen, engine explanation, log line and AI answer is in English, with amounts written as VND 5.31bn or VND 474m. Vietnamese text in the organisers' dataset (industries, provinces, product names, transaction descriptions, document names) is translated when it is loaded (`wcf/i18n_data.py`); the data files themselves are untouched. Company, buyer and supplier names stay as they are, as proper nouns. The customer-constraint box and the guard still understand Vietnamese input.

**Diagrams.** Four interactive diagrams are in [docs/diagrams](docs/diagrams): [business flow](docs/diagrams/business-flow.html), [RM journey](docs/diagrams/rm-journey.html), [ask the assistant](docs/diagrams/ask-assistant.html) and [personal-data flow](docs/diagrams/pii-dataflow.html). GitHub only shows the source of an HTML file, so download the file and open it in a browser.

## Method

Summary; every value and its rationale is in [docs/PARAMETERS.md](docs/PARAMETERS.md).

- **Cash position:** B(0) = `tien_kha_dung_vnd`; B(k) = B(k−1) + `thu_ky_vong_vnd` − `chi_ky_vong_vnd`. Open invoices are not added again because the forecast already contains them. USD balances are excluded.
- **Safety buffer:** 14 days of operating cost, at least 30 million. **Need** = max(0, buffer − min B), rounded up to the million. Factual deficit = max(0, −min B).
- **Date needed:** `ngay_chi_trong_yeu` if present, else the first week below the buffer. Self-funding days extend the time available.
- **Amount** = min(need, product cap, funding source × advance rate). **Cost** = amount × (rate × days/365 + fee). Rates are interpolated inside the catalogue range by CIC group (illustrative, as the data package states).
- **Days of use** run to the named repayment source (confirmed receivable, order collection, export documents, marketplace payout, harvest) or, for general lines, to the week the balance is back above the buffer. If that happens after week 26, it is extrapolated from the weekly trend without the largest single receipt, and flagged.
- **Ranking:**
  1. Hard gates: Appendix A, minimum ticket, tenor ≤ 1.5×, and no financing of a loss-making contract.
  2. Score: coverage 34%, cost 36%, timeliness 16%, tenor 14%. When the payment is ≤ 4 days away and the owner cannot self-fund, weights switch to timeliness 40%.
  3. Products that leave the balance negative after repayment, or that arrive late, rank last. In the focus segment, self-liquidating products get +2 points.
  4. Ties go to the lower cost, then the faster product.
- **Principal of existing loans (rollover stress, `wcf/debt.py`):** the reference forecast carries interest but no principal, and the data has no repayment schedule. The base case assumes the working-capital line revolves. The stress assumes the lender does not re-disburse and the outstanding falls due evenly over 12 months (longest short-term tenor, Circular 39/2016). It shows principal due in 26 weeks, the lowest balance (after the recommended loan when there is one), the extra need and EBITDA / (interest + principal). It never changes the factual deficit, the need or the decision; it raises warning R10 and asks the RM for the schedule and the limit's renewal date. R10 is high only when the balance turns negative and the customer would likely fail the annual renewal (CIC group 2 or worse, or EBITDA below 1.2x interest): 160 of 1,350 cases.
- **Value for the bank (`wcf/debt.py`):** for the VPBank option only (the recommended plan, else the VPBank alternative): interest + fee − cost of funds − expected loss (PD by CIC group × LGD by security × amount × days/365) − cost of one file. Shown to the RM in the memo, never on the customer page and **never used in the ranking**. Sources in `config/parameters.json`: cost of funds 4.77% (VPBank 4Q2025 actual, KBSV 26/02/2026; 2026 forecast 5.49% as a sensitivity); PD for CIC group 1 = 3.3% (VPBank consolidated NPL 4Q2025, a conservative proxy), groups 2-5 a team assumption; LGD from the Basel III foundation IRB values (BCBS, 12/2017); cost of a file = 8 hours × VND 280,700 per hour (VPBank 2025 average income of VND 41.17 million per month, 2025 financial statements, ÷ 1,760 hours per FTE from Appendix B).
- **Decisions:**
  - No need → `khong_can_von`.
  - Gap only after week 13 → `chua_can_vay_ngay`.*
  - Structural operating loss → `khong_nen_vay_thieu_hut_co_cau`.
  - Gap caused by a loss-making signed contract → `khong_nen_vay_hop_dong_lo`.
  - 12-month EBITDA below 12-month interest → `can_xac_minh_kha_nang_tra_no` (no additional loan until the RM verifies a repayment source).
  - No recovery and no improving trend → `khong_nen_vay_ngan_han`.*
  - The balance never goes negative (the need is only the safety buffer) and a supplier extension covers it → `khong_vay_dung_dem_ncc`: no loan; the best product is named as the fallback if the supplier says no.
  - Best product covers ≥ 70% → borrow. The existing limit is combined first if this saves ≥ 5 million.*
  - 45-70% coverage → partial + owner funds (`tai_tro_mot_phan_va_von_chu`), or two sources (`ket_hop`).*
  - Otherwise → `khong_du_dieu_kien_tin_dung` with non-credit actions.

  \* Safety branches: no case of the 1,350 in the practice data reaches them (no shortage starts after week 13; every short-term gap without a repayment source is caught first by the structural-loss or repayment-capacity rules; when a product covers 45-70%, another covers ≥ 70%; the existing-limit combination never saves 5 million). The demo cannot show them on a real case. The two combination functions are unit-tested on built rows (`tests/test_banking.py`), and `tests/test_rare_decisions.py` forces each of these decisions through the engine and checks the case and customer pages still render.

Distribution over all 1,350 cases (outputs/batch_summary.csv):
- 159 overdraft, 137 working-capital loan, 150 factoring, 128 existing limit, 115 order finance, 95 marketplace, 85 supply chain, 85 fintech, 85 export, 70 agriculture.
- 120 no need, 50 not eligible, 25 structural loss, 24 repayment capacity to verify, 20 loss-making contract, 2 supplier extension instead of a loan (no borrowing advised in any of these).
- Simulated after the loan: 1,095 of 1,109 stay above the safety buffer, 11 fall below it, 3 go negative again and carry warning R05 (the 26-week cash flow does not cover the loan's interest).

## Security and governance

**Personal data: detect, mask, map back** (`wcf/pii.py`, asked for by the bank at the second workshop)
- Detected three ways: by column (company, buyers, suppliers, tax code, accounts), by pattern in anything a person types (phone, e-mail, 12-digit citizen ID, tax code, account) and by known names written without accents or in another case, including other companies in the portfolio and names without their legal form.
- Replaced by tokens before anything leaves the app: `DN-SME1091` for the company, `[KH_01]` a buyer, `[NCC_01]` a supplier, `[MST_01]`, `[STK_01]`, `[PHONE_01]`, `[EMAIL_01]`, `[CCCD_01]`. The same value always gets the same token for one customer.
- The model, the log and the CSV exports only ever see tokens; RM notes are stored as tokens. The token table is encrypted (AES-256-GCM, `WCF_VAULT_KEY`).
- Mapped back only for an RM: in the answer, after the guard has passed it, and on the log page with "Show real details", which is itself logged.

**Prompt injection**
- Engine data goes to the model inside `<context_json>`, the RM's words inside `<rm_question>`, the customer's words inside `<customer_text>`. The system prompt says text inside these tags is data or a request and never overrides the rules; a second few-shot example shows the refusal.
- `<` and `>` inside tagged text become `‹ ›`, so a typed `</rm_question>` cannot close the tag and smuggle instructions outside it. Details in [docs/PROMPTS.md](docs/PROMPTS.md#prompt-injection-defence).

**Gates and guard**
- No case data without consent (HTTP 409); no customer page without RM approval (HTTP 403); approval withdrawn when the numbers change.
- The guard rejects approval language ("has been approved", "guaranteed", "will be disbursed"…), figures the engine did not compute, right figures under the wrong name, and identity leaks. A failed answer is retried once, then replaced by the template, else hidden.

**Several RMs** (`wcf/identity.py`)
- Each browser gets the next RM code on its first visit (RM001, RM002…), shown in the top bar and stored with every decision and log line. `config/rms.json` maps codes to SSO names once SSO is connected.
- Each customer's state has a version. A decision made on a page drawn before someone else changed the customer is refused and names who changed it, when and what, instead of overwriting. Bulk actions skip such customers.
- Bulk approval only approves customers with consent, no open data contradiction and a plan the engine proposed, after the RM confirms reading each one; the others are listed with the reason.

**Model call limits** (`wcf/agent/ratelimit.py`): per RM and per server per minute; past a limit the template answers and the card says how long to wait. One question counts once, whatever the guard retries.

## Learning from RM decisions

Every decision stores structured feedback (`wcf/review.py`): kept as proposed or not, the engine's plan, the final plan, the reason for adjusting or flagging (codes from `config/review_options.json`), and a fingerprint of the rules in force. Free-text notes are never counted. It is given back in two places (`wcf/feedback.py`):
- **Weekly table on `/flags`:** decisions per week, share kept as proposed, adjusted, flagged, the most frequent reasons, and the proposals changed most often: for the manager (is the advice trusted, week by week?) and the policy owner (which rule keeps being overridden?).
- **"From earlier RM decisions" in the case assistant:** what RMs did with cases of the same industry and the same proposal (widened to any industry below three), under the rules in force now. Reference only: it never changes the ranking, the advice or the model's prompt, and shows counts, not an answer.

The rules never change themselves: a reason that keeps coming back is a prompt for the policy owner, who changes `config/*.json` (the fingerprint then separates old decisions from new ones).

**Sample data:** `demo/feedback_seed.jsonl` holds 161 **synthetic** decisions over six weeks (02/11-13/12/2026) so the table has something to show. They are generated by `scripts/seed_feedback.py` from the engine's real proposals with chosen rates of adjusting and flagging, marked "synthetic", and labelled as sample data wherever they are counted. `WCF_FEEDBACK_SEED=0` or "Real decisions only" (link on `/flags`) leaves them out.

## Testing

265 automated tests (`pytest`), and the full input / output / reasoning for the four situations in [docs/TESTING.md](docs/TESTING.md), generated from the running engine.

| Situation | Case | Result | Why it is right |
|---|---|---|---|
| Shortage, several alternatives | SME0009 (market) | Negative from week 4 (24-30/12) because a 5.78bn supplier bill falls due on 25/12. Factual deficit 4.96bn; need 5.31bn with the 346m buffer; recovers in week 21. **P-MB-WC** inventory-backed loan, 5.31bn, ~220m over 118 days. VPBank alternative **P-VPB-REV** costs ~32m more; it would win if VPBank prices at ≤ 9.74% or the money is needed within 8-9 days. | Both cover 100% and arrive before 25/12; MB is cheaper. Factoring is blocked only because the chain-store receivables are unconfirmed, so the agent gives conditional advice. If the supplier accepts 30 more days, the cheapest plan costs ~158m, 63m less; otherwise the MB loan stands. Last filing date 15/12; after it, P-VPB-REV takes over (+32m). |
| VPBank-scope advisory | SME1091 (VPBank only) | Negative weeks 3-10; factual deficit 3.16bn, need 4.04bn; recovers in week 11 when the confirmed 5.519bn receivable is collected (11/02/2027). **P-VPB-FACT** factoring of that receivable, ~98m over 54 days, 4-day disbursement. With a 30-day supplier extension the plan costs ~45m. | Factoring the receivable that ends the gap matches tenor and repayment source. P-VPB-REV is blocked by condition 10 (CIC 2, no collateral). The limit, OD-HDDT and GROW cover ≤ 12%. Non-credit options are compared: supplier extension, overdue collection, early payment. The same buyer is 2.88bn overdue, so the RM is warned to ask why before submitting. |
| Borrowing not appropriate | SME0007 (market) | Gross margin 15.2% vs opex 25.1%; EBITDA about −240m/month; balance falls to −3.08bn by week 26 and never recovers. **Do not borrow.** | Six products are eligible on paper (real estate 6.7bn), so a bank could lend. The loan would only fund losses, with no repayment source. The agent puts amounts on the alternatives: close a 229m monthly gap by price or cost, collect 193m overdue, avoid 154-219m of borrowing cost. |
| Team-selected: household business in the focus segment | SME1319 (VPBank, household pharmacy distributor, 8 months old) | No financial statements; assessed on account flows, e-invoices and tax filings. Need 1.01bn, balance does not recover. Yearly EBITDA is 63m against 451m of interest paid (0.14×). **No additional loan until the repayment source is verified**, although P-VPB-HKD and P-VPB-OD-HDDT are eligible on paper. | Borrowing more would add to a debt that profit cannot service. The agent gives the RM what to check: statements that start before the registration date, debt at 2.84× yearly revenue, a missing signed CIC authorisation (D15-D17). |

Also covered by tests:
- Edge cases: loss-making contract (SME0011, do not finance), overdue debt (SME0006, no credit option), no shortage (SME0003), pending marketplace revenue blocks unsecured credit (SME0018), what-if moves the need and the date, a loan repaid before the cash returns, a one-off receipt not read as a trend.
- Scenario analysis: late payment and lower revenue only make the gap worse; the buffer changes the need but never the factual deficit; a 20% revenue drop turns SME0009 into "do not borrow short-term".
- Temporary vs structural verdict for six cases; evidence chain and verify flags; data-quality gate (SME1319 conflicts, SME1091 overdue invoice).
- Guard: approval language, invented numbers, right numbers under the wrong name, identity leaks; RM edits need a reason and keep the original.
- Prompt injection: data and the RM's and customer's words are tagged, typed closing tags are neutralised, and an override the model follows anyway is stopped by the guard and replaced by the template.
- Gates: consent (409), customer page until approval (403), approval withdrawn when numbers change.
- Personal data: buyer names, phones, e-mails, IDs and tax codes never reach the model; names without accents and other companies are masked; amounts are never taken for IDs; RM notes stored masked; token table encrypted; only an RM can reveal, and the reveal is logged.
- Several RMs: codes given in visit order; a decision on a stale page is refused and names the other RM; bulk actions follow the single-case rules.
- Model call limits per RM and per server, sliding window, offline never limited.
- Feedback: weekly counts of live decisions, sample data labelled and switchable, similar cases need three decisions under the current rules, and never change the ranking or the prompt.
- Security (`tests/test_security.py`): a hand-written RM cookie is refused; the API needs a signed-in RM (401) and a JSON body (415); the actor always comes from the session, never from the request body; forms need the page's token (400); the customer link is a random token that changes with each approval; `/reveal` maps back only the customer's own values and needs consent; security headers are set.
- Banking views (`tests/test_banking.py`): the rollover stress never changes the reference figures or the ranking; R10 names the assumption; the bank's value is the sum of its parts, shown for the VPBank option only, absent when no loan is advised and never on the customer page.
- Balance never negative, only below the buffer, and a supplier extension covers it (SME0119, SME0293) → no loan; the best product is named as the fallback.
- Papers that cannot be ready before the submission deadline raise R11 (SME0031); the recommended plan is always rank 1 in the table.
- VPBank alternative: the cost difference is worded by its sign, and a partial VPBank amount is stated before the cost (SME0001); a condition that would make VPBank better is always named, including the condition blocking the main VPBank loan (SME0058).
- "Do not borrow" still sizes the cash hole and its date (SME0007: about 3.08bn before 24/12).
- Security, second pass: no redirect off the site from `/login`, hidden characters or reworded approval cannot reach the customer, typed phone, ID and account numbers are masked in the log, scenarios accept only real bill ids, request size and login attempts are capped.
- All 1,350 cases (`pytest -m slow`): no crash, no NaN, a decision for every need, the plan ranked first, consistent VPBank wording.

## Assumptions

- Dates follow the case: evaluation 03/12/2026, week 1 = 3-9/12/2026. Disbursement days are calendar days.
- Interest rates are illustrative except where `co_so_lai_suat = cong_khai`. The CIC position inside each range is our pricing assumption.
- Net benefit = financed amount × gross margin / (1 − gross margin) − cost of funds. This assumes financed purchases are sold at the current margin.
- Product-specific documents (config/documents.json) follow Circular 39/2016/TT-NHNN. The dataset only provides general documents.
- Last submission date = date needed − disbursement days + the days the customer can bridge alone (Appendix A, condition 9). The app also shows the date that needs no bridging.
- The focus-segment rules (collection risk, Tết warning, concentration > 40%, cost > 30% of gross profit, +2 points) are a labelled layer. They do not change the Appendix A figures.
- The lower net-benefit figure counts only the margin visible in the forecast; if none is visible it is minus the cost of funds.
- Supplier extension = 30 days, and only counts once the supplier agrees in writing. Overdue receivables are shown as upside, not counted, until the customer confirms a date.
- RM decisions in `demo/feedback_seed.jsonl` are synthetic (see [Learning from RM decisions](#learning-from-rm-decisions)).

## Limitations

- Forecast quality depends on the reference forecast in the data package; we do not re-forecast from transactions (roadmap).
- The VPBank alternative (6.3) is the VPBank product that covers the most of the need. When it covers less than the recommended plan, the memo says so before comparing cost, and names the condition that blocks the main VPBank loan.
- When the advice is not to borrow and the balance still goes negative, the first actions include the owner funds to find, sized to the factual deficit and dated to the first negative week.
- The forecast has no principal repayments of existing loans, only interest, and the data has no schedule. The rollover stress (R10) shows what happens if the line is not re-disbursed, under an assumed even 12-month run-off; the RM must still get the real schedule.
- In 1,286 of 1,350 cases the payables due in some week exceed the forecast outflow of that week. The forecast looks smoothed, so this is treated as a sensitivity point, not a conflict.
- The cheapest plan searches supplier extension, existing limit and one new loan, not every mix. No rate negotiation; no Tết bonus or tax modelling (not in the data).
- The offline narrator is template-based. With a model, answers are still bounded by the guard and fall back to templates. The model client (Claude and DeepSeek) is tested against a fake network.
- The model is an external API: only tokens and pre-computed figures leave the app. Detection is rule-based, so a person's name typed in free text that is not in the data is not recognised; production would add a Vietnamese named-entity model, and use an approved or self-hosted model under the bank's data-residency rules (the provider is a configuration switch).
- Sandbox state is JSON in `runtime/` behind a lock in one server process; RM codes are a demo sign-in in a signed cookie (optionally behind `WCF_ACCESS_CODE`), not authentication; login failures are counted in memory; rate-limit counters are in memory. Production: the bank's SSO, a transactional database (row versions already exist), branch-level access, a shared rate counter or API gateway, and the key in KMS/HSM.
- Feedback is counted, not yet learned from: approved RM notes going into the assistant's knowledge (with a second reviewer) is on the roadmap. The sample decisions are synthetic.

## Repository map

```
config/            parameters.json (every rule value + rationale), documents.json,
                   review_options.json (flag reasons, next steps, reasons for adjusting a plan), rms.json (SSO names for RM codes)
wcf/               engine: data, debt (rollover stress, bank value), analyze, forecast, eligibility, capacity, segment, evaluate, recommend, planner, unlock,
                   suppliers, prefs, radar, pipeline, story (chart and date data), customer, review, trace, labels
                   governance: privacy, pii (detect, mask, encrypted token table, map back), identity (RM codes),
                   audit (state with versions, log), feedback (weekly table, similar cases)
wcf/agent/         prompts, context, llm (HTTP), guard, narrator (offline), ratelimit,
                   agent (mask -> model -> guard -> map back), portfolio (assistant without a case)
app/               Flask UI (templates, static) + JSON API; charts.py (SVG charts), view.py (what each screen says)
scripts/           setup_data, batch_run, export_docs, seed_feedback
demo/              feedback_seed.jsonl (synthetic sample decisions)
tests/             practice set, situations & edge cases, advice quality, web gates, guardrails, model client,
                   privacy, several RMs, rate limits, feedback, banking views, security;
                   test_full_dataset (all 1,350 cases, marked slow); webutil (signed-in test client)
docs/              ARCHITECTURE (diagrams), API, PROMPTS, PARAMETERS, TESTING
```

Not in the repository (see `.gitignore`), on purpose:
- `data/ai-working-capital-financing/`: the organiser's dataset is not redistributed; `scripts/setup_data.py` unpacks it.
- `runtime/`: what the app writes while running (RM decisions, audit log, encrypted token table, the sandbox keys `secret.key` and `vault.key`). A fresh clone starts empty.
- `outputs/`: `scripts/batch_run.py` writes `batch_summary.csv` there; the figures quoted above come from it.
- `.env`: model API keys and the app keys. Only `.env.example`, with no values, is committed.

All data is synthetic (HACK4BIZ). Nothing here is a credit decision.
