# VERMILION · AI Working Capital Financing Agent (HACK4BIZ Round 2, Topic 1)

An MVP that helps a bank relationship manager (RM) spot an SME's working-capital gap early, size it, compare every eligible financing route (including not borrowing), and prepare a transparent, human-approved recommendation.

**Design principle: rules compute, AI explains, humans decide.**
- A deterministic engine produces every figure and the decision. It reproduces the organiser's practice set exactly (50/50 cash positions, 684/684 eligibility results).
- The language model only explains, asks verification questions and drafts letters from a masked CONTEXT: names, tax codes, accounts, phone numbers, e-mails and IDs are replaced by tokens (`[KH_01]`, `[SĐT_01]`, `DN-SME1091`) before anything leaves the app, and put back for the RM after the answer passes the guard. Every answer is checked for implied approval, untraceable numbers and identity leaks before it is shown.
- Every RM decision is stored as structured feedback (agreed with the engine or not, what changed, why, under which rules version), so the bank can measure and learn from it.
- The RM approves before anything reaches the customer. The app never disburses, signs or transacts.

> Submission commit: `<fill in: git rev-parse HEAD>` · Video: `<link>`

## Quick start

```bash
python -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python scripts/setup_data.py path/to/H4B_S1_Round_2_Topic_1_dataset.zip
cp .env.example .env                                     # offline by default, no key needed; set WCF_VAULT_KEY (see below)
python -m app.server                                     # http://127.0.0.1:8000
pytest                                                   # 168 tests: practice set, 4 situations, advice quality, web gates, guardrails, model client, privacy, several RMs
```

To use a language model instead of the offline template narrator, set in `.env`:
`WCF_LLM_PROVIDER=deepseek` + `DEEPSEEK_API_KEY=...` (default model `deepseek-flash`, OpenAI-compatible endpoint `https://api.deepseek.com`), `WCF_LLM_PROVIDER=anthropic` + `ANTHROPIC_API_KEY=...` (default model `claude-sonnet-5-5`), or `WCF_LLM_PROVIDER=openai` + `OPENAI_API_KEY` (+ `OPENAI_BASE_URL` for any OpenAI-compatible endpoint). With Claude, no temperature is sent and `WCF_LLM_EFFORT` (default `low`) sets the thinking. Model, parameters and prompts are documented in [docs/PROMPTS.md](docs/PROMPTS.md), generated from the code.

Personal-data key: the token table (which token stands for which name, phone, account) is encrypted with AES-256-GCM. Put a key in `.env` on the machine that runs the server, made with
`python -c "import os,base64;print(base64.urlsafe_b64encode(os.urandom(32)).decode())"` → `WCF_VAULT_KEY=...`. Without it a sandbox key is created in `runtime/vault.key`. Never commit the key and do not change it once data is stored (old tokens could no longer be mapped back). In production the key lives in the bank's KMS/HSM.

Other scripts:
- `python scripts/batch_run.py` runs all 1,350 cases and writes `outputs/batch_summary.csv` (about 2 minutes; 0 errors).
- `python scripts/export_docs.py` regenerates PROMPTS.md, PARAMETERS.md and TESTING.md after any change.

## The journey (what the demo shows)

Navigation is decision-first, data on demand (patterns from nCino's deal workspace, Backbase's next best action and Moody's credit memo): every case has one compact header row (case, industry, CIC group, advisory scope, data cut-off date; status lives in the bottom bar, the "advice, not a credit decision" line on the memo) and **four tabs**: Tổng quan (overview: analyze + forecast), Phương án tài trợ (financing: evaluate), Hồ sơ & dữ liệu (customer data) and Tư vấn & duyệt (advisory memo + RM review + history). Old links (`#analyze`, `#forecast`, `#evaluate`, `#recommend`, `#approve`) land on the tab that now holds them. Detail opens in place (expandable rows and sections) instead of extra screens.

The customer data tab (`/case/<id>/profile`) puts what is missing or conflicting first (data-quality exceptions, passed checks folded, questions for the customer), then the key figures (revenue, margin, interest cover, debt and limits, CIC, 26-week forecast), identity, business and finances, credit and obligations, buyers, suppliers, bank accounts, documents (customer supplies vs bank already has) and data sources. Money in tables is in millions of dong with the unit in the header, right-aligned; a dash means no data, 0 means zero. Colour marks a state only. Ownership and management are not in the data set, and the page says so instead of filling them in.

| Step | Screen | What happens |
|---|---|---|
| – | Morning radar | A chart of how many customers run short in each week, then who to call first. VPBank customers are sorted into call today / schedule / verify first / no need, with the date and size of the gap. Uses VPBank account data only: no CIC, no product before consent. Filters by industry and by the team's focus segment (consumer-goods and pharmacy distribution). |
| 0 | Consent | RM records CIC + data-use consent (assumed given in the sandbox, logged with time and actor). Every screen and API that reads one case returns HTTP 409 before it. |
| – | Overview tab | The answer in one sentence, four tiles (factual deficit, week it starts, need including the buffer, days of financing), one 26-week chart (do nothing / after the loan, buffer line, shaded deficit, big payment and repayment markers), the scenario simulator folded under it, the proposed option, a short **next-actions** list (data contradictions, questions for the customer, missing documents, then review the memo) and one AI assessment. Gap drivers, temporary-vs-structural tests, health ratios, weekly flows and formulas open on demand. |
| – | Decision summary | Top of the case: the answer in one sentence and four tiles (factual deficit, week it starts, need including the buffer, days of financing or weeks short), then the assistant's assessment (temporary timing gap vs structural loss) with links to the evidence and the points to verify. The 26-week chart marks the zero line, buffer, shaded deficit, low point, the big supplier payment and the week the repayment source arrives. |
| 1 | Data quality gate | Before the analysis: cash on hand reconciled across sources, receivables checked for duplicates and mismatched totals, overdue invoices not counted as collected on time (one-click "treat as 120 days late" that re-runs the forecast), existing debt service included in the forecast, profile vs bank data (D01-D17). Each check shows its status, the fields it read and what to do. SME1319 is the conflicting-data case. |
| 1 | Temporary or structural | A table of tests (operating margin, cause of the gap, repayment source, profit vs interest, recovery) each marked "temporary" or "structural", with the verdict and the assistant's role: optimise financing (SME0009, SME1091) or stop an unsuitable loan (SME0007, SME0011, SME1319). |
| 1 | Analyze | Cash on hand, 12-month bank flows, gross margin vs opex, EBITDA trend, receivables (overdue / confirmed / concentration), payables due in 13 weeks, recurring costs, debt and unused limits, collateral. Liquidity-risk drivers mapped to the shared pain-point catalogue (P01-P16). Interest cover (12-month EBITDA / interest paid), cash-conversion cycle and collection risk on separate lines. Data-conflict checks (D01-D17). |
| 2 | Forecast | 26-week B(k) per Appendix A; **factual deficit shown separately from the safety buffer**; first negative week, low point, recovery week, 13-week view; bank-method cross-check; what-if (supplier extension, customer paying late/early) that also moves the date needed. The chart shows three lines: do nothing, after the recommended loan, after the cheapest plan. |
| 2 | Scenario analysis | Three sliders: buyers pay 0-30 days later, revenue falls 0-40%, safety buffer 0-500m. The engine recomputes from the weekly table (nothing saved); the panel shows the stressed balance line against the base, a before/after table and the assistant's explanation of what changed, with warnings when the advice flips, the tenor no longer fits, the repayment source moves later or disbursement is too late. "Áp dụng vào hồ sơ" saves the assumptions to the case (logged; withdraws any approval). |
| 3 | Financing table | One table with a row per alternative: every eligible product, the closest VPBank product, the best non-credit action and "do nothing". Each row shows how much of the need it covers (full / partial / not borrowing), total cost and the filing date that gets the money in **on the payment day** (with the later date that only works if the owner bridges some days alone). A row opens its conditions, available amount, cost formula split into interest and fee, collateral, missing documents and risk. Under it: the cheaper dated plan, the VPBank alternative (section 6.3), why #1 beats #2, blocked products with their condition, and the value of one more document. |
| 3 | Evaluate | Every in-scope product screened on the 10 binding conditions (blocking condition shown), then amount, coverage, rate, total cost, disbursement days vs date needed, days of use vs tenor, collateral, documents, risk. Non-credit options sized by re-running the forecast, in the same table. Last filing date per product; balance after the loan is repaid. |
| 4 | Recommend | Borrow or not; amount and timing; product or other action; **named repayment source and date**; risks; rationale; documents (bank fetches vs customer supplies); net benefit; VPBank alternative and what would make it better; the cheapest dated plan (supplier extension + existing limit + one loan) with its fallback; the value of one more document; cost if the money arrives 2-6 weeks late; actions with amounts when the advice is not to borrow. |
| 4 | Evidence & reasoning | Four linked steps: 01 supplier obligations, 02 receivables and repayment source, 03 forecast (B(k) formula), 04 conclusion. Each lists the records it used (invoice ids, amounts, dates, tables) and is marked "xác minh" when it rests on an inference the RM should check. |
| 4-5 | Advisory memo and RM review | One memo the RM reads, edits and approves: recommendation, total cost (interest + fee), timing, **named repayment source marked confirmed or not** (a forecast-based source makes the advice conditional), alternative, risks, net benefit, evidence chain and documents. Beside it: the pre-approval checklist, the edit form (each change needs a reason and must pass the guard; the diff is kept), the five-step flow and the case history. Approve and flag sit in the bottom bar on this tab only. **A data contradiction blocks approval** until the RM confirms it was verified and writes how (`ack_blockers` in the API, logged). |
| Any time | Customer constraints | The RM types what the customer said ("không muốn thế chấp, cần tiền trong 9 ngày"); the engine recomputes and shows before / after. "Xem như hôm nay là" moves the date and shows when the product changes. |
| – | Portfolio assistant | On the portfolio page the assistant answers without opening a case: summary, who to call first, which industries and which weeks run short, or one customer code ("SME1234 cần bao nhiêu?", with a link to the case). It reads only the radar figures already on the page: customer codes, never names, no CIC or product. Same guard and template fallback as on a case. The assistant window can be dragged anywhere on the screen, resized from its corner, and double-clicked to dock again; the browser remembers where it was. |
| – | Several customers at once | Tick customers in the call list; a bar shows how many are selected, select all / clear, and **Gắn cờ** or **Duyệt**. Flagging uses the same reason and next-step lists as one case; customers without consent are flagged from the portfolio figures only. Approval needs the RM to confirm having read each customer's advice, and only approves customers with consent, no open data contradiction and a plan the engine proposed; the others are skipped and listed with the reason and a link. |
| AI | Assistant (one drawer) | On case pages the assistant is a drawer on the right, opened by the header button "Hỏi trợ lý AI" or by a question chip next to a chart or table ("vì sao thiếu?", "vì sao không chọn rẻ nhất?"); elsewhere a water-drop character in the corner. On a case it offers RM brief, the same case in two voices (credit memo and plain version for the owner), data-verification questions, supplier negotiation points, customer letter, free Q&A. Each answer shows model, prompt hash and guard status and is labelled a draft for the RM to read. On the customer's page the same character only offers set questions (am I short, why, what to do, what it costs, what to do when); each answer is lines of the page the RM approved, with a link to where they sit, and anything else is sent to the RM. |
| 5 | RM decision | Two views of the case: **Bản cho RM** (all figures) and **Bản cho khách hàng** (a plain-language page the RM previews: will I run short, why, what to do, what it costs, what to prepare and when). The RM approves, or does not approve and flags the case with a reason and a next step from two dropdowns (`config/review_options.json`). Flagged cases are listed and counted at `/flags`, with a CSV export. When the RM approves a plan different from the engine's first proposal (after customer constraints, a what-if or a scenario), the form shows engine plan → approved plan and asks why (`adjust_reasons` in `config/review_options.json`). Each decision keeps structured feedback: `{agreed, engine, final, adjust_reason or flag_reason, rules}`, where `rules` fingerprints the parameters in force. The customer page `/khach/<id>` returns HTTP 403 until approved; changing the numbers withdraws the approval. |
| – | Who acts, and two RMs on one customer | Demo sign-in: the first browser that opens the web is RM001, the next RM002, kept in a cookie and shown in the top bar; every decision and log line records it. `config/rms.json` maps codes to SSO names once SSO is connected. Each customer's state has a version; if another RM changed the customer after this page was opened, a decision is refused with "Hồ sơ vừa được RM002 cập nhật lúc …" instead of overwriting (also in bulk). |
| – | Personal data | Detected by column (company, buyers, suppliers, tax code, accounts), by pattern in typed text (phone, e-mail, citizen ID, tax code, account) and by known names written without accents or in another case, including other companies in the portfolio. The model, the logs and the CSV see tokens only; RM notes are stored as tokens. The log page shows who acted, and an RM can press "Hiện thông tin thật" on a line; the reveal is itself logged. Each AI card says how many values were masked and shows the question as sent. |

Point at a key figure to see its source column or formula (`wcf/trace.py`). Charts use three colour families only: blues for money and neutral amounts (darker = more urgent on the call list), greens for what we propose (dashed dark green = the cheaper plan), red only for a shortfall or a loss. Every balance chart says which data and which cut-off date it is computed from. The palette and shapes follow the public site vpbank.com.vn (blue `#1d4289` to green `#00b74f`, navy text `#2e3a5b`, pill controls); no VPBank logo, photo or font is used. vpbank.com.vn sets its text in SVN-Gilroy, a paid font, so the app uses Plus Jakarta Sans, a free geometric sans close to it with full Vietnamese support (SIL Open Font License, `app/static/fonts/OFL-PlusJakartaSans.txt`), served from the app so the demo works offline. Type follows the same site: 15 to 16px body text, semibold headings, 12px card corners and pill buttons. The owner's page addresses the reader as "Quý khách", as VPBank does.

## Method (summary; values and rationale in [docs/PARAMETERS.md](docs/PARAMETERS.md))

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
- **Decisions:**
  - No need → `khong_can_von`.
  - Gap only after week 13 → `chua_can_vay_ngay`.
  - Structural operating loss → `khong_nen_vay_thieu_hut_co_cau`.
  - Gap caused by a loss-making signed contract → `khong_nen_vay_hop_dong_lo`.
  - 12-month EBITDA below 12-month interest → `can_xac_minh_kha_nang_tra_no` (no additional loan until the RM verifies a repayment source).
  - No recovery and no improving trend → `khong_nen_vay_ngan_han`.
  - Best product covers ≥ 70% → borrow. The existing limit is combined first if this saves ≥ 5 million.
  - 45-70% coverage → partial + owner funds, or a combination.
  - Otherwise → `khong_du_dieu_kien_tin_dung` with non-credit actions.

Distribution over all 1,350 cases (outputs/batch_summary.csv):
- 159 overdraft, 137 working-capital loan, 150 factoring, 130 existing limit, 115 order finance, 95 marketplace, 85 supply chain, 85 fintech, 85 export, 70 agriculture.
- 120 no need, 50 not eligible, 25 structural loss, 24 repayment capacity to verify, 20 loss-making contract (no borrowing advised in any of these).
- Simulated after the loan: 1,097 of 1,111 stay above the safety buffer, 11 fall below it, 3 go negative again and carry a red warning (R05).

## Testing (four required situations)

Full input / output / reasoning: [docs/TESTING.md](docs/TESTING.md) (generated from the running engine). Automated: `tests/`.

| Situation | Case | Result | Why it is right |
|---|---|---|---|
| Shortage, several alternatives | SME0009 (market) | Negative from week 4 (24-30/12) because a 5.78bn supplier bill falls due on 25/12. Factual deficit 4.96bn; need 5.31bn with the 346m buffer; recovers in week 21. **P-MB-WC** inventory-backed loan, 5.31bn, ~220m over 118 days. VPBank alternative **P-VPB-REV** costs ~32m more; it would win if VPBank prices at ≤ 9.74% or the money is needed within 8-9 days. | Both cover 100% and arrive before 25/12; MB is cheaper. Factoring is blocked only because the chain-store receivables are unconfirmed, so the agent gives conditional advice. If the supplier accepts 30 more days, the cheapest plan costs ~158m, 63m less; otherwise the MB loan stands. Last filing date 15/12; after it, P-VPB-REV takes over (+32m). |
| VPBank-scope advisory | SME1091 (VPBank only) | Negative weeks 3-10; factual deficit 3.16bn, need 4.04bn; recovers in week 11 when the confirmed 5.519bn receivable is collected (11/02/2027). **P-VPB-FACT** factoring of that receivable, ~98m over 54 days, 4-day disbursement. With a 30-day supplier extension the plan costs ~45m. | Factoring the receivable that ends the gap matches tenor and repayment source. P-VPB-REV is blocked by condition 10 (CIC 2, no collateral). The limit, OD-HDDT and GROW cover ≤ 12%. Non-credit options are compared: supplier extension, overdue collection, early payment. The same buyer is 2.88bn overdue, so the RM is warned to ask why before submitting. |
| Borrowing not appropriate | SME0007 (market) | Gross margin 15.2% vs opex 25.1%; EBITDA about −240m/month; balance falls to −3.08bn by week 26 and never recovers. **Do not borrow.** | Six products are eligible on paper (real estate 6.7bn), so a bank could lend. The loan would only fund losses, with no repayment source. The agent puts amounts on the alternatives: close a 229m monthly gap by price or cost, collect 193m overdue, avoid 154-219m of borrowing cost. |
| Team-selected: household business in the focus segment | SME1319 (VPBank, household pharmacy distributor, 8 months old) | No financial statements; assessed on account flows, e-invoices and tax filings. Need 1.01bn, balance does not recover. Yearly EBITDA is 63m against 451m of interest paid (0.14×). **No additional loan until the repayment source is verified**, although P-VPB-HKD and P-VPB-OD-HDDT are eligible on paper. | Borrowing more would add to a debt that profit cannot service. The agent gives the RM what to check: statements that start before the registration date, debt at 2.84× yearly revenue, a missing signed CIC authorisation (D15-D17). |

Edge cases covered by tests:
- Loss-making contract (SME0011 → do not finance).
- Overdue debt (SME0006 → no credit option).
- No shortage (SME0003).
- Marketplace revenue pending blocks unsecured credit (SME0018).
- What-if reduces the need and moves the date needed.
- A loan repaid before the cash returns is reported; a one-off receipt is not read as a trend.
- Guard blocks approval language, invented numbers, right numbers under the wrong name, and identity leaks.
- Consent required (409) and customer view locked until approval (403).
- Scenario analysis: late payment and lower revenue only make the gap worse; the buffer changes the need but never the factual deficit; a 20% revenue drop turns SME0009 into "do not borrow short-term", and the explanation says so (`tests/test_workspace.py`).
- Temporary vs structural verdict for six cases; evidence chain records and verify flags; data-quality gate (SME1319 conflicts, SME1091 overdue invoice fix).
- Decision matrix always includes the VPBank product, a non-credit option and "do nothing"; for SME0007 "do nothing" is the proposal.
- RM edits: a reason is required, approval language and invented figures are rejected, the edit reaches the customer page only after approval, and the audit log keeps the original.

## Assumptions

- Dates follow the case: evaluation 03/12/2026, week 1 = 3-9/12/2026. Disbursement days are calendar days.
- Interest rates are illustrative except where `co_so_lai_suat = cong_khai`. The CIC position inside each range is our pricing assumption.
- Net benefit = financed amount × gross margin / (1 − gross margin) − cost of funds. This assumes financed purchases are sold at the current margin.
- Product-specific documents (config/documents.json) follow Circular 39/2016/TT-NHNN. The dataset only provides general documents.
- Last filing date = date needed − disbursement days + the days the customer can bridge alone (Appendix A, condition 9). The app also shows the date that needs no bridging.
- The focus-segment rules (collection risk, Tết warning, concentration > 40%, cost > 30% of gross profit, +2 points) are a labelled layer. They do not change the Appendix A figures.
- The lower net-benefit figure counts only the margin visible in the forecast; if none is visible it is minus the cost of funds.
- Supplier extension = 30 days, and only counts once the supplier agrees in writing. Overdue receivables are shown as upside, not counted, until the customer confirms a date.

## Limitations

- Forecast quality depends on the reference forecast in the data package. We do not re-forecast from transactions (roadmap).
- The forecast has no principal repayments of existing loans, only interest. The RM must ask for the schedule.
- In 1,286 of 1,350 cases the payables due in some week exceed the forecast outflow of that week. The forecast looks smoothed, so this is treated as a sensitivity point, not as a conflict.
- The cheapest plan searches supplier extension, existing limit and one new loan, not every possible mix. No rate negotiation; no Tết bonus or tax modelling (not in the data).
- The model client is tested with a fake network. Run one live call with your own key before a demo.
- The offline narrator is template-based. With an API key, model answers are still bounded by the guard and fall back to templates.
- The language model is an external API. Only tokens and pre-computed figures leave the app (`wcf/pii.py`). Detection is rule-based (columns, patterns, known names): a person's name typed in free text that is not in the data is not recognised; production would add a Vietnamese named-entity model. In production a bank would use an approved or self-hosted model under its data-residency rules and an NDA with the provider; the provider is a configuration switch.
- Sandbox state in `runtime/` (JSON files with a lock): safe for a small group of RMs on one server process. RM codes are a demo sign-in kept in a cookie, not authentication. Production would use the bank's SSO, a transactional database (row versions already exist in the state), branch-level access and the key in KMS/HSM.
- Structured feedback is stored and logged but not yet shown back to RMs or the model (roadmap: similar cases and approved notes in the assistant, override reasons per week on `/flags`).

## Repository map

```
config/            parameters.json (every rule value + rationale), documents.json,
                   review_options.json (flag reasons, next steps, reasons for adjusting a plan), rms.json (SSO names for RM codes)
wcf/               engine: data, analyze, forecast, eligibility, capacity, segment, evaluate, recommend, planner, unlock,
                   suppliers, prefs, radar, pipeline, story (chart and date data), customer, review, trace, privacy, pii (detect, mask,
                   encrypted token table, map back), identity (RM codes), audit (state with versions, log), labels
wcf/agent/         prompts, context, llm (HTTP), guard, narrator (offline), agent (mask -> model -> guard -> map back), portfolio (assistant without a case)
app/               Flask UI (templates, static) + JSON API; charts.py (SVG charts), view.py (what each screen says)
scripts/           setup_data, batch_run, export_docs
tests/             practice set, situations & edge cases, advice quality, web gates & model client, guardrails
docs/              ARCHITECTURE (diagrams), API, PROMPTS, PARAMETERS, TESTING
```

Deliverable mapping:
- API Specification → docs/API.md
- Sequence diagram → docs/ARCHITECTURE.md
- Prompt Engineering Document → docs/PROMPTS.md
- Business rules for the BRD → docs/PARAMETERS.md
- README Testing → docs/TESTING.md + the table above

All data is synthetic (HACK4BIZ). Nothing here is a credit decision.
