# Architecture

## Principle

**Rules compute, AI explains, humans decide.** Every figure and the decision come from a deterministic, tested engine. The language model works only on a masked copy of those results (explain, question, draft), and its output is checked before anyone sees it. The RM approves before anything reaches the customer.

## Components

```mermaid
flowchart LR
  subgraph Data["Data layer (wcf/data.py) - simulated systems"]
    CB[(Core banking:<br/>accounts, transactions, limits)]
    CIC[(CIC: group, overdue)]
    EI[(E-invoice / AR)]
    ERP[(AP, recurring costs,<br/>monthly P&L, orders)]
    CAT[(Product catalogue)]
  end
  subgraph Engine["Deterministic engine"]
    AN[analyze.py<br/>position, drivers,<br/>data conflicts]
    FC["forecast.py<br/>B(k), buffer, deficit,<br/>what-if"]
    EL[eligibility.py<br/>Appendix A 1-10]
    EV[evaluate.py<br/>amount, cost, timing,<br/>repayment source,<br/>non-credit options]
    RC[recommend.py<br/>rank, decide, repayment capacity,<br/>warnings, VPBank alternative]
    PL[planner.py + unlock.py<br/>cheapest dated plan,<br/>price of a document]
    RD[radar.py<br/>portfolio scan,<br/>no CIC, no product]
    TB[(trace.py<br/>fact book)]
  end
  subgraph AI["AI layer (wcf/agent)"]
    CTX[context.py<br/>CONTEXT from engine results]
    PII[pii.py<br/>detect, mask, map back,<br/>encrypted token table]
    PQ[portfolio.py<br/>assistant without a case]
    LLM[llm.py<br/>Anthropic / OpenAI-compatible / offline]
    G[guard.py<br/>no approval language,<br/>traceable and correctly named numbers,<br/>no identity leak]
    NR[narrator.py<br/>template fallback]
    CN[prefs.py<br/>customer constraints<br/>from free text]
  end
  UI[Flask UI + JSON API<br/>app/server.py]
  AU[(audit.py<br/>consent, review with feedback,<br/>versions, masked log)]
  ID[identity.py<br/>RM code per browser,<br/>SSO name later]
  Data --> AN & FC & EL
  FC --> EV --> RC --> PL
  FC --> RD
  CN --> EV
  EL --> EV
  AN --> RC
  AN & FC & EV & RC --> TB
  PL --> TB
  RC --> CTX --> PII --> LLM --> G
  G -- passed --> PII
  RD --> PQ --> PII
  G -- fail x2 --> NR
  UI --> AU
  UI --> ID
  UI --> Engine
  UI --> AI
```

## Sequence: one advisory session

```mermaid
sequenceDiagram
  actor RM
  participant UI as UI / API
  participant AU as Audit & state
  participant DATA as Data (mock core banking, CIC, e-invoice)
  participant ENG as Rule engine
  participant AG as Agent (context + guard)
  participant LLM as Language model
  actor C as SME owner

  RM->>UI: open the morning radar, choose a customer
  RM->>UI: open case DN-SMExxxx
  UI->>AU: consent recorded?
  AU-->>UI: no
  UI-->>RM: consent screen (CIC + data use)
  RM->>UI: confirm consent
  UI->>AU: record consent (who, when)
  UI->>ENG: run_case(id, scenario)
  ENG->>DATA: case, 26-week forecast, AR/AP, transactions, P&L, products
  DATA-->>ENG: rows
  ENG->>ENG: analyze → forecast (B(k), buffer, deficit) → Appendix A → amount/cost/timing → rank → decide → simulate after the loan → cheapest plan → price of documents
  ENG-->>UI: result + fact book (every figure with source/formula)
  UI-->>RM: Analyze / Forecast / Evaluate / Recommend screens
  opt what-if
    RM->>UI: supplier +45 days / customer pays late
    UI->>AU: save scenario, reset review
    UI->>ENG: recompute
  end
  opt customer constraint
    RM->>UI: "no collateral"
    UI->>AG: read constraints (rules, then model, known keys only)
    UI->>ENG: recompute, show before / after
  end
  RM->>UI: "Case summary" / "What to ask the customer" / "Draft a customer message"
  UI->>AG: run_task(task, result)
  AG->>AG: build masked CONTEXT
  AG->>LLM: system prompt + few-shot + CONTEXT
  LLM-->>AG: draft
  AG->>AG: guard: banned phrases, every number in CONTEXT, no identity
  alt guard fails
    AG->>LLM: retry with issues listed
    LLM-->>AG: draft 2
    AG->>AG: guard again, else template narrator
  end
  AG->>AU: log (model, prompt hash, guard result)
  AG-->>UI: text + source + guard status
  RM->>UI: preview the customer page
  alt approve
    RM->>UI: approve
    UI->>AG: guard checks the customer page
    UI->>AU: record approval, freeze the page
    UI-->>C: customer page (plain language, disclaimer, no approval claim)
  else do not approve
    RM->>UI: flag with reason and next step (dropdowns)
    UI->>AU: record flag for follow-up and later classification
    UI-->>C: nothing (HTTP 403)
  end
```

## Personal data: detect, mask, map back

Asked by the bank at the second workshop: when an external model API is used, find personal data, hide it, and map it back.

```mermaid
sequenceDiagram
  participant RM
  participant APP as App (wcf/agent)
  participant PII as pii.py + encrypted token table
  participant LLM as External model
  participant G as Guard
  RM->>APP: question ("When does SUPERMARKET CHAIN BUYER 01 pay? call 0912…")
  APP->>PII: mask CONTEXT (known values) + question (values and patterns)
  PII-->>APP: "When does [KH_01] pay? call [PHONE_01]" (new tokens saved, encrypted)
  APP->>LLM: tokens and pre-computed figures only
  LLM-->>APP: answer with tokens
  APP->>G: approval language, traceable figures, no real value
  G-->>APP: ok (else retry once, then template)
  APP->>PII: map tokens back
  APP-->>RM: answer with real names + "Masked N identifying detail(s)"
  APP->>APP: log question and answer as tokens
```

- Detection: by column (company, buyers, suppliers, tax code, accounts), by pattern in typed text (phone, e-mail, 12-digit citizen ID, tax code, account) and by known names written without accents or in another case, including other companies in the portfolio. Patterns run only on typed text, so engine amounts are never taken for IDs.
- Storage: RM notes are stored as tokens; the token table is AES-256-GCM encrypted (`WCF_VAULT_KEY`; KMS/HSM in production). Logs and CSV never hold real values.
- Map back: on RM pages, and on the log page through `/api/cases/{id}/reveal` for a signed-in RM; every reveal is logged.
- Portfolio assistant: one prompt may list several customers, but only by code with the figures already on the portfolio page (no names, no CIC, no product).

## Several RMs

- Identity: each browser gets the next RM code on its first visit (RM001, RM002…, `wcf/identity.py`), in a cookie signed with `WCF_SECRET_KEY` (a hand-written code is refused). With `WCF_ACCESS_CODE` set, a new browser first types the shared code at `/login`. Every state change and log line records the RM of the session; the API ignores any `actor` sent in the body. With SSO, only the lookup changes; `config/rms.json` maps codes to SSO names.
- Forged requests: page forms carry a token bound to the RM's cookie; the JSON API needs the cookie (not sent cross-site) and a JSON body. Responses carry `Content-Security-Policy`, `X-Frame-Options: DENY`, `X-Content-Type-Options`, `Referrer-Policy: no-referrer`.
- The customer's page lives at `/khach/{token}`: a random token made at each approval, so the case code cannot be used to read another customer's advice.
- Revealing masked values (`/reveal`, RM notes) puts back only the customer's own values, after consent: another company's code stays a code.
- Conflicts: each customer's state has a version and the last change (who, when, what). Page forms carry the version they were drawn with; a decision on a stale page is refused and names who changed it, instead of overwriting. Bulk actions skip such customers.
- Limits of the sandbox: state is a JSON file guarded by a lock in one server process. Production: a transactional database with the same row version, SSO, branch-level access.

## Model call limits

Non-functional requirement from the first workshop. `wcf/agent/ratelimit.py` keeps two sliding one-minute windows (per RM, and for the server). A question reserves one call before the model is asked; past a limit the model is not called and the offline template answers, marked as rate-limited with the wait time. The offline provider is never limited. Production: a shared counter or the API gateway, with the limits agreed with the provider contract.

## Feedback from RM decisions

Every decision stores `feedback = {agreed, engine plan, final plan, adjust_reason | flag_reason, rules}` and is appended to the customer's decision history. `rules` fingerprints `config/*.json`, so a later rule change can be told apart from a change of mind. Approving a plan different from the engine's proposal requires a reason from `adjust_reasons`.

`wcf/feedback.py` gives it back, reading the structured fields only (never notes):

```mermaid
flowchart LR
  D[RM decides<br/>approve / adjust / flag] --> F[(decision history<br/>structured feedback)]
  S[(demo/feedback_seed.jsonl<br/>synthetic, labelled)] -.-> W
  F --> W[Weekly table on /flags<br/>kept share, reasons,<br/>proposals changed most]
  F --> M[Similar cases line<br/>in the case assistant]
  W --> P[Policy owner reviews<br/>config/*.json]
  P -- new rules fingerprint --> F
  M -. reference only .-> RM[RM]
```

- Similar cases: same industry and same proposal, under the rules in force now (sample data always shown as such), widened to any industry below three decisions, never the customer itself. Shown with counts and "reference only"; not used by the ranking or put in the model's prompt, so one RM's choice does not steer the next.
- The AI never changes a rule. Roadmap: approved RM notes into the assistant's knowledge, after a second reviewer.

## As-Is and To-Be (summary; full diagrams in the Business Flow deliverable)

| Stage (Appendix C) | As-Is | To-Be (this MVP) | Who acts |
|---|---|---|---|
| 1 Trigger | Gap noticed close to the payment date | Morning radar ranks VPBank customers whose balance will fall below the safety buffer (26-week view) | Agent |
| 2 Need sizing | Manual estimate | B(k) forecast, factual deficit vs buffer, timing, duration, bank-method cross-check | Engine |
| 3 Option search | Scattered, hard to compare | All in-scope products screened on Appendix A + non-credit options, with cost, speed, tenor | Engine |
| 4 Recommendation | RM proposes products at hand, collateral first | Ranked by documented method, "do not borrow" when appropriate, VPBank alternative, AI brief and questions | Engine + AI, **RM reviews** |
| 5 Credit file | Back-and-forth on documents | Checklist split into "bank fetches" vs "customer supplies", conditional advice | Engine, **RM approves** |
| 6-9 | Appraisal, disbursement, monitoring | Out of MVP scope (roadmap: early-warning on falling inflows / late buyers) | Bank |
