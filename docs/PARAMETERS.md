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
| `interest_cover_min` | 1.0 | Repayment-capacity gate: when 12-month EBITDA is below 12-month interest paid, the business cannot carry its current debt, so no additional loan is recommended until the RM verifies the repayment source. This is EBITDA / interest, not a full DSCR (principal schedules are not in the data). Team assumption. |
| `interest_cover_warn` | 1.2 | EBITDA / interest between 1.0 and 1.2: lending can be considered but is shown with a warning (team assumption, CHON_NGANH section 4). |
| `existing_debt_term_months` | 12 | Rollover stress only (wcf/debt.py). The reference forecast has interest but no principal of existing loans, and the data has no repayment schedule. Base case: the working-capital line revolves and is renewed at the annual limit review (case Appendix C, stage 9), so principal nets to zero. Stress: the line is not renewed and the outstanding falls due evenly over 12 months, the annual review cycle and the longest short-term tenor (Circular 39/2016/TT-NHNN, Art. 2: short-term loans up to 1 year). Warning R10 is 'cao' only when the balance turns negative AND the customer would likely fail a renewal (CIC group 2 or worse, or EBITDA below 1.2x interest, the same thresholds as interest_cover_warn); otherwise 'trung bình'. Never changes the factual deficit, the need or the decision. Replace with the real schedule when the RM has it. Team assumption. |
| `bank_cost_of_funds` | 0.0477 | VPBank average cost of funds (lãi suất đầu vào bình quân) in 4Q2025 = 4.77%, actual figure from the company report (KBSV, 'VPBank (VPB) - Duy trì tăng trưởng tín dụng cao trong năm 2026', 26/02/2026, table of 4Q2025 results: 4.42% 4Q2024, 4.56% 3Q2025, 4.77% 4Q2025; https://kbsec.com.vn/pic/Service/KBSV_Baocaocapnhat_VPB_20260226.pdf). Latest dated actual. Sensitivity for the business case: KBSV forecasts 5.49% for 2026 (base) and uses 5.7% in its negative scenario. Average, not marginal transfer price. Shown to the RM only, never used in the ranking. |
| `pd_by_cic` | {"1": 0.033, "2": 0.1, "3": 0.3, "4": 0.6, "5": 1.0} | One-year probability of default by CIC debt group, for PD x LGD x EAD. Group 1 = 3.3%: VPBank consolidated NPL ratio 4Q2025 = 3.33% (actual, KBSV 26/02/2026, same table as bank_cost_of_funds) used as a conservative proxy (an NPL stock ratio, and the consolidated book includes consumer finance, so it overstates the default rate of a performing SME). Groups 2-5: team assumption ordered as Circular 11/2021/TT-NHNN (group 2 = special mention; groups 3-5 = bad debt); no dated public source gives PD by CIC group. Replace with VPBank internal PD. Shown to the RM only, never used in the ranking. |
| `lgd_by_security` | {"tin_chap": 0.4, "phai_thu": 0.2, "bat_dong_san": 0.2, "tai_san_khac": 0.25} | Loss given default by security: Basel Committee, 'Basel III: Finalising post-crisis reforms' (12/2017), foundation IRB supervisory LGD: 40% senior unsecured claims on non-financial corporates; 20% secured by receivables; 20% commercial or residential real estate; 25% other physical collateral (inventory, machinery). Haircuts and over-collateralisation are ignored (simplification). |
| `bank_hours_per_file` | 8 | Staff hours the bank spends on one working-capital file today (RM need sizing and option search, credit file, appraisal, disbursement check; Appendix C stages 2-7). Team assumption: use the same hours as the FTE-hours line of the business case. |
| `bank_staff_cost_per_hour_vnd` | 280700 | VPBank average income per employee 2025 = VND 41.17 million per month (2025 financial statements: VND 8,042 billion paid to staff, 16,279 average headcount; reported by Người Quan Sát / Kiến thức Đầu tư, 20/04/2026, https://nguoiquansat.vn/thu-nhap-nhan-vien-vpbank-mua-duoc-hon-2-chi-vang-thang-287166.html) x 12 / 1,760 productive hours per FTE (case Appendix B) = VND 280,700 per hour. Cost of one file = bank_hours_per_file x this rate. |
| `debt_to_revenue_warn` | 1.5 | Data check: debt above 1.5x annual revenue is unusual for working-capital borrowers, so the RM should ask about its purpose (team assumption). |
| `trend_min_weeks` | 4 | Recovery beyond week 26 is extrapolated only when at least 4 weeks follow the low point, after removing the single largest inflow week (a one-off receipt is not a trend). |
| `doc_prep_days` | 3 | Days the customer needs to prepare missing papers (in parallel) before a file can be submitted; 0 when nothing is missing from the customer. Papers the bank fetches itself count as 0. Team assumption. |
| `stress_delay_weeks` | [2, 4, 6] | Stress test: the repayment inflow arrives 2, 4 or 6 weeks late. |
| `plan_extension_days` | [15, 30] | Supplier extensions tried by the cash-gap closing plan; never longer than supplier_extension_days. |
| `spike_multiple` | 3.0 | A forecast inflow week counts as a one-off receipt when it is at least 3x the median weekly inflow. |
| `concentration_warn` | 0.4 | Warn when one customer holds more than 40% of open receivables (team assumption, CHON_NGANH section 4). |
| `cost_to_gross_profit_warn` | 0.3 | Warn when the cost of funds exceeds 30% of the gross profit on the financed purchases. Thin-margin distribution cannot absorb more (team assumption, CHON_NGANH section 4). |
| `focus_industries` | ["phan_phoi_fmcg", "duoc_phan_phoi"] | Segment chosen by the team: B2B distribution of consumer goods and pharmaceuticals. |
| `tet_date` | 2027-02-06 | Lunar New Year 2027 (first day). |
| `tet_warn_weeks` | 8 | Seasonal flag for the focus segment: shortages in the 8 weeks before Tet, when stock is paid for before it is sold (team assumption: 6-8 weeks). |
| `self_liquidating_bonus` | 2 | Focus segment only: +2 points for products repaid directly by the financed receivable or order (factoring, supply chain, order finance). Small on purpose: it breaks near-ties, it does not override cost (team assumption). |
| `inventory_days` | {"default": 30, "logistics": 0, "dich_vu_b2b": 0} | Assumed days inventory outstanding for the bank-method cross-check, because stock levels are not in the dataset. The RM should replace it with the customer's figure. |
| `unlock_advance_rate` | 0.6 | Assumed loan-to-value when pricing a hypothetical real-estate collateral: the lowest advance rate among secured products, so the required value is not understated. |
| `turnaround_start_week` | 5 | Pricing or cost changes are assumed to start about one month after the review. |
| `radar_urgent_weeks` | 2 | Morning radar: balance falls below the buffer within 2 weeks = call today. |
| `radar_plan_weeks` | 8 | Morning radar: weeks 3-8 = schedule a consultation; later = monitor. |

## Ranking and decision method

```text
Recommend: rank, decide (borrow / combine / partial / do not borrow / not eligible / not now),
name the repayment source, the VPBank alternative, conditional advice and net benefit.

Ranking method (documented in docs/PARAMETERS.md):
  1. Hard gates: eligible (Appendix A), amount >= min ticket, days of use <= 1.5 x tenor,
     no order financing for a loss-making contract (cost > contract value), and the customer's
     own constraints (wcf/prefs.py).
  2. Score 0-100 = coverage, cost, timeliness, tenor (weights switch to 'urgent' when the
     critical payment is <= 4 days away and the owner cannot self-fund). Focus segment: +2 points
     for self-liquidating products.
  3. A product ranks behind the others when the plan is simulated and (a) the balance is negative
     again after the loan is repaid, or (b) the money arrives after the date needed.
  4. Ties: lower total cost, then faster disbursement.
Decision rules:
  - need = 0                                   -> khong_can_von
  - shortage only in weeks 14-26                 -> chua_can_vay_ngay (plan, re-check)
  - gross margin < opex ratio - 0.5pp and need > 1 month opex -> khong_nen_vay_thieu_hut_co_cau
  - the shortage comes from executing a loss-making signed contract -> khong_nen_vay_hop_dong_lo
  - 12-month EBITDA below 12-month interest       -> can_xac_minh_kha_nang_tra_no (no additional loan)
  - balance never recovers and is not improving -> khong_nen_vay_ngan_han (no repayment source)
    (recovery beyond week 26 is extrapolated only from the trend WITHOUT the largest inflow week,
    and the tenor must fit)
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

