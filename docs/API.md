# API Specification

Base URL: `http://127.0.0.1:8000`. JSON in/out, UTF-8. External systems (core banking, CIC, e-invoice) are simulated by the organiser's tables (`wcf/data.py: MOCK_SYSTEMS`). No endpoint disburses, signs or transacts.

| Method | Path | Input | Output | Errors |
|---|---|---|---|---|
| GET | `/api/cases?scope=&q=&limit=` | `scope` = `thi_truong` \| `chi_vpbank`; `q` = id / industry text | `[{sme_id, alias, loai_hinh, nganh, pham_vi_tu_van, doanh_thu_12_thang_vnd, nhom_no_cic}]` | – |
| POST | `/api/cases/{id}/consent` | `{"cic": true, "data_sharing": true, "actor": "RM-01"}` | consent record `{cic, data_sharing, by, ts, note}` | 404 unknown case; 422 if either consent is false |
| GET | `/api/cases/{id}/result` | – | full engine result: `analysis`, `forecast` (26 weeks, buffer, factual deficit, need), `timing`, `options` (products + non-credit), `recommendation` (ranked, decision, plan, combo, vpbank_alt, conditional, benefit), `documents`, `facts` (trace book) | 404; **409 consent not recorded** |
| POST | `/api/cases/{id}/scenario` | `{"moves": [{"direction": "outflow"\|"inflow", "amount": 5779504000, "from_week": 4, "to_week": 10, "label": "NCC giãn 45 ngày"}]}` or `{}` to clear | new `forecast`; resets any RM review | 404; 422 invalid move (week outside 1-26, amount ≤ 0) |
| POST | `/api/cases/{id}/agent/{task}` | task = `rm_brief` \| `data_review` \| `customer_message` \| `qa`; body `{"question": "..."}` for `qa` | `{task, title, text, source: model\|template\|template_fallback, provider, model, temperature, guard: {ok, issues[]}, attempts[], prompt_hash}` | 400 unknown task; 404; 409 no consent. Model failure never errors: falls back to template |
| POST | `/api/cases/{id}/review` | `{"status": "approved"\|"changes_requested"\|"rejected", "note": "...", "message": "...", "actor": "RM-01"}` | review record | 404; 409 no consent; 422 invalid status |
| GET | `/api/cases/{id}/customer-view` | – | `{case, message, approved_by, ts, disclaimer}` | 404; **403 until an RM approves** |
| GET | `/api/audit?case={id}` | – | masked audit events (consent, scenario, agent calls with prompt hash and guard result, reviews) | – |

## Key fields

- `forecast.factual_deficit` = max(0, −min B(k)) with B(0) = `tien_kha_dung_vnd` (Appendix A). `forecast.need` adds the safety buffer. They are always reported separately.
- `recommendation.decision` codes: `khong_can_von`, `chua_can_vay_ngay`, product group codes (`thau_chi`, `bao_thanh_toan`, …), `ket_hop`, `tai_tro_mot_phan_va_von_chu`, `khong_nen_vay_thieu_hut_co_cau`, `khong_nen_vay_hop_dong_lo`, `khong_nen_vay_ngan_han`, `khong_du_dieu_kien_tin_dung`.
- `recommendation.plan.repayment_source`: named receivable / order / export documents / harvest and its date, or the forecast week (flagged for RM verification).
- `recommendation.vpbank_alt`: `{status: eligible | blocked | eligible_not_rankable, product, cost_diff, break_even_rate, what_would_make_it_better[] | blocking}`; only for market cases whose top product is not VPBank.
- `facts[key]` = `{label, value, unit, source, formula, inputs[]}`: every figure in the UI and in AI output traces to one of these.
