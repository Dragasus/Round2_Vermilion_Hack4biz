# Business rules and parameters

_Generated from `config/parameters.json` and `config/documents.json`._

| Parameter | Value | Rationale / source |
|---|---|---|
| `evaluation_date` | 2026-12-03 | Data cut-off date of the dataset (README of the data package). |
| `week1_start` | 2026-12-03 | Case Appendix A: week 1 = 3-9 Dec 2026. |
| `buffer_opex_days` | 14 | Safety buffer = 14 days of operating cost. Dataset guidance (docs/business-context.md, step 3); about two weeks covers one payroll + rent cycle. |
| `buffer_floor_vnd` | 30000000 | Minimum buffer for very small businesses (docs/recommendation-logic.md). |
| `need_rounding_vnd` | 1000000 | Round the financing need up to the nearest million, as banks quote amounts in millions. |
| `min_ticket_vnd` | 50000000 | Below 50 million VND a credit file costs more effort than it saves; owner funds or supplier terms are more suitable (reference logic). |
| `coverage_full` | 0.7 | A product must cover at least 70% of the need to be recommended alone; the remainder can come from owner funds or a second source (reference logic). |
| `coverage_partial` | 0.45 | Between 45% and 70% coverage the advice becomes 'partial financing + owner funds / smaller scope' (reference logic). |
| `cost_score_ceiling` | 0.1 | Total financing cost equal to 10% of the amount is treated as very expensive for one cash cycle (score 0). |
| `weights_normal` | {"coverage": 0.34, "cost": 0.36, "timeliness": 0.16, "tenor": 0.14} | Customer interest first: cost and coverage dominate when there is time to choose (reference logic). |
| `weights_urgent` | {"coverage": 0.3, "cost": 0.16, "timeliness": 0.4, "tenor": 0.14} | When the critical payment is 4 days away or less and the owner cannot self-fund, missing the date costs more than a higher rate. |
| `urgent_days` | 4 | Threshold for urgent weighting; also the cap on days available when the shortage starts in week 1. |
| `late_timeliness_score` | 0.15 | A product that arrives after the critical date is not excluded (it may still help) but scores low. |
| `tenor_penalty_ratio` | 1.25 | Days of use above 1.25x the maximum tenor: -25 points (roll-over risk). |
| `tenor_penalty_points` | 25 | See tenor_penalty_ratio. |
| `tenor_exclude_ratio` | 1.5 | Days of use above 1.5x the maximum tenor: excluded (mismatch with the cash conversion cycle). |
| `min_days_of_use` | 7 | Minimum interest period assumed for any drawdown. |
| `cic_rate_position` | {"1": 0.15, "2": 0.55, "3": 0.85, "4": 1.0, "5": 1.0} | Illustrative pricing: position inside the catalogue rate range by CIC group. Not a bank price list. |
| `young_business_years` | 3 | Businesses younger than 3 years get a higher position in the rate range. |
| `young_business_rate_add` | 0.1 | Added to the CIC position (capped at 1.0) for young businesses. |
| `rev_unsecured_cap_vnd` | 2000000000 | P-VPB-REV approved only on CIC 1 + revenue >= 20bn (no collateral) is capped at 2bn so that a generic unsecured loan does not hide invoice/order-linked channels (reference logic). |
| `structural_margin_gap` | 0.005 | Gross margin below opex/revenue by more than 0.5 pp = structural operating loss. |
| `structural_need_months_opex` | 1.0 | Override to 'do not borrow' when the structural loss case also needs more than one month of opex. |
| `ecom_payout_days` | 14 | Assumed marketplace payout delay when no marketplace receivable date is available. |
| `supplier_extension_days` | 30 | Non-credit option: ask the largest suppliers due inside the shortage window for 30 extra days. Common B2B term; needs supplier agreement. |
| `late_risk_tolerance_days` | 0 | Days by which disbursement may exceed the time available before it counts as late. |
| `combo_min_saving_vnd` | 5000000 | Only propose combining the existing limit with a new product when it saves at least 5 million VND; smaller savings do not justify two drawdowns. |
| `horizon_weeks` | 26 | Forecast horizon in the dataset; 13-week operating window reported separately. |
| `operating_window_weeks` | 13 | Standard 13-week cash-flow window used by treasurers and banks. |

## Ranking and decision method

```text
Recommend: rank, decide (borrow / combine / partial / do not borrow / not eligible / not now),
name the repayment source, the VPBank alternative, conditional advice and net benefit.

Ranking method (documented in docs/PARAMETERS.md):
  1. Hard gates: eligible (Appendix A), amount >= min ticket, days of use <= 1.5 x tenor,
     and no order financing for a loss-making contract (cost > contract value).
  2. Score 0-100 = coverage, cost, timeliness, tenor (weights switch to 'urgent' when the
     critical payment is <= 4 days away and the owner cannot self-fund).
  3. Ties: lower total cost, then faster disbursement.
Decision rules:
  - need = 0                                   -> khong_can_von
  - shortage only in weeks 14-26                 -> chua_can_vay_ngay (plan, re-check)
  - gross margin < opex ratio - 0.5pp and need > 1 month opex -> khong_nen_vay_thieu_hut_co_cau
  - the shortage comes from executing a loss-making signed contract -> khong_nen_vay_hop_dong_lo
  - balance never recovers and is not improving -> khong_nen_vay_ngan_han (no repayment source)
    (if it improves after the low point, recovery is extrapolated beyond week 26 and tenor must fit)
  - best product covers >= 70%                   -> borrow (group code); combine with existing limit if cheaper
  - best covers 45-70% (or two products reach 70%) -> tai_tro_mot_phan_va_von_chu / ket_hop
  - otherwise                                    -> khong_du_dieu_kien_tin_dung (non-credit actions)
```

## Amount, cost and days of use

```text
Evaluate: every in-scope product (eligibility, amount, total cost, disbursement time,
days of use vs tenor, collateral, documents, risk) plus non-credit options.

Amount  = min(need, product cap, funding-source value x advance rate)
Cost    = amount x (annual rate x days of use / 365 + upfront fee)
Days of use run from the date the money is needed to the date the named repayment source
arrives (receivable, order, export documents, harvest) or, for general lines, to the week
in which the forecast balance is back above the buffer.
```

## Document checklist

Separating what the bank can fetch (statements, e-invoices, CIC, tax filings) from what the customer must supply cuts the back-and-forth (Case Appendix C, banking practice notes).

