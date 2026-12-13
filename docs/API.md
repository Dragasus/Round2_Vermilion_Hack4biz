# API Specification

Base URL: `http://127.0.0.1:8000`. JSON in/out, UTF-8. External systems (core banking, CIC, e-invoice) are simulated by the organiser's tables (`wcf/data.py: MOCK_SYSTEMS`). No endpoint disburses, signs or transacts.

| Method | Path | Input | Output | Errors |
|---|---|---|---|---|
| GET | `/api/cases?scope=&q=&limit=` | `scope` = `thi_truong` \| `chi_vpbank`; `q` = id / industry text | `[{sme_id, alias, loai_hinh, nganh, pham_vi_tu_van}]`. Revenue and CIC are not listed: they need consent | – |
| GET | `/api/radar?segment=&group=&industry=&limit=` | `segment=focus`; `group` = `goi_ngay` \| `hen_lich` \| `xac_minh` \| `theo_doi` \| `khong_can`; `industry` = industry code | `{total, with_need, need, matched, summary[], rows[{sme_id, alias, nganh, group, need, first_week, first_date, reason}], by_week[26]{week, start, count, need, groups}}`. VPBank customers only; no CIC, no product | – |
| POST | `/api/cases/{id}/consent` | `{"cic": true, "data_sharing": true, "actor": "RM-01"}` | consent record `{cic, data_sharing, by, ts, note}` | 404 unknown case; 422 if either consent is false |
| GET | `/api/cases/{id}/result` | – | full engine result: `analysis`, `forecast` (26 weeks, buffer, factual deficit, need), `timing`, `options` (products + non-credit), `recommendation` (ranked, decision, plan, combo, vpbank_alt, conditional, benefit), `gap_plan`, `unlocks`, `documents`, `facts` (trace book) | 404; **409 consent not recorded** |
| POST | `/api/cases/{id}/scenario` | `{"moves": [{"direction": "outflow"\|"inflow", "amount": 5779504000, "from_week": 4, "to_week": 10, "label": "NCC giãn 45 ngày"}], "as_of": "2026-12-16", "prefs": {"no_collateral": true}}` (all optional) or `{}` to clear | new `forecast`; resets any RM review | 404; 409 no consent; 422 invalid move (week outside 1-26, amount ≤ 0) or `as_of` outside the horizon |
| POST | `/api/cases/{id}/constraints` | `{"text": "không muốn thế chấp, cần tiền trong 9 ngày"}` | `{constraints, text[], source: rules\|model, applied, decision, label, product}`; `applied: false` when nothing was understood | 404; 409 no consent |
| POST | `/api/cases/{id}/agent/{task}` | task = `rm_brief` \| `credit_memo` \| `owner_explain` \| `data_review` \| `negotiation` \| `customer_message` \| `qa`; body `{"question": "..."}` for `qa` | `{task, title, text, source: model\|template\|template_fallback\|template_error\|blocked, provider, model, temperature, guard: {ok, issues[]}, attempts[], prompt_hash}` | 400 unknown task; 404; 409 no consent. Model failure never errors: falls back to template |
| POST | `/api/cases/{id}/review` | `{"status": "approved"}` or `{"status": "flagged", "reason": "nguon_tra_no", "next_step": "xac_nhan_nguoi_mua", "note": "..."}`; optional `actor`. Codes are in `config/review_options.json`; `note` is required when `reason` = `khac` | review record | 404; 409 no consent; 422 `{error, issues[]}` when the status, reason or next step is missing or unknown, or the customer page fails the guard |
| GET | `/api/flags?reason=&next_step=&state=` | `state` = `open` \| `closed` | `{open, total, summary[{code, label, count}], rows[{alias, reason, reason_label, next_step, next_label, note, ts, closed_ts, snapshot}]}`. CSV: `/flags.csv` | – |
| GET | `/api/cases/{id}/customer-view` | – | `{case, page, text, approved_by, ts, disclaimer}`; `page` = the plain-language content frozen at approval (`headline`, `situation`, `chart`, `gap`, `advice`, `facts`, `costs`, `milestones`, `notes`, `todo`, …; `v` = layout version, an approval from an older layout must be given again) | 404; 409 no consent; **403 until an RM approves** |
| GET | `/api/audit?case={id}` | – | masked audit events (consent, scenario, agent calls with prompt hash and guard result, reviews) | – |

## Key fields

- `forecast.factual_deficit` = max(0, −min B(k)) with B(0) = `tien_kha_dung_vnd` (Appendix A). `forecast.need` adds the safety buffer. They are always reported separately.
- `recommendation.decision` codes: `khong_can_von`, `chua_can_vay_ngay`, product group codes (`thau_chi`, `bao_thanh_toan`, …), `ket_hop`, `tai_tro_mot_phan_va_von_chu`, `khong_nen_vay_thieu_hut_co_cau`, `khong_nen_vay_hop_dong_lo`, `khong_nen_vay_ngan_han`, `can_xac_minh_kha_nang_tra_no`, `khong_du_dieu_kien_tin_dung`.
- `recommendation.plan.repayment_source`: named receivable / order / export documents / harvest and its date, or the forecast week (flagged for RM verification).
- `recommendation.plan.submit_by`: last filing date, counting the days the customer can bridge alone (`bridge_days`, Appendix A condition 9). `on_time_by`: last filing date for the money to arrive by the payment date itself. `recommendation.tipping`: the product to switch to once `submit_by` has passed.
- `recommendation.after`: balances after drawing and repaying the loan (`status` = `an_toan` | `duoi_dem` | `am`).
- `recommendation.warnings[]` = `{code R01-R09, level, text}`; `recommendation.actions[]` = `{kind: lam_ngay | tranh_duoc | dieu_kien, title, amount, per, detail}` when the advice is not to borrow.
- `gap_plan`: cheapest dated combination of supplier extension, existing limit and one loan: `steps[]`, `total_cost`, `saving`, `needs_confirm`, `fallback`, `after[26]`.
- `unlocks[]`: what one more document would open, with `value` = cost saved and `verdict`.
- `recommendation.vpbank_alt`: `{status: eligible | blocked | eligible_not_rankable, product, cost_diff, break_even_rate, what_would_make_it_better[] | blocking}`; only for market cases whose top product is not VPBank.
- `facts[key]` = `{label, value, unit, source, formula, inputs[]}`: every figure in the UI and in AI output traces to one of these.
