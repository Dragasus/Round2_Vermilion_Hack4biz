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
    CTX[context.py<br/>masked CONTEXT]
    LLM[llm.py<br/>Anthropic / OpenAI-compatible / offline]
    G[guard.py<br/>no approval language,<br/>traceable and correctly named numbers,<br/>no identity leak]
    NR[narrator.py<br/>template fallback]
    CN[prefs.py<br/>customer constraints<br/>from free text]
  end
  UI[Flask UI + JSON API<br/>app/server.py]
  AU[(audit.py<br/>consent, review,<br/>masked log)]
  Data --> AN & FC & EL
  FC --> EV --> RC --> PL
  FC --> RD
  CN --> EV
  EL --> EV
  AN --> RC
  AN & FC & EV & RC --> TB
  PL --> TB
  RC --> CTX --> LLM --> G
  G -- fail x2 --> NR
  UI --> AU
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
    RM->>UI: "khách không muốn thế chấp"
    UI->>AG: read constraints (rules, then model, known keys only)
    UI->>ENG: recompute, show before / after
  end
  RM->>UI: "Tóm tắt" / "Câu hỏi xác minh" / "Soạn thư"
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

## As-Is and To-Be (summary; full diagrams in the Business Flow deliverable)

| Stage (Appendix C) | As-Is | To-Be (this MVP) | Who acts |
|---|---|---|---|
| 1 Trigger | Gap noticed close to the payment date | Morning radar ranks VPBank customers whose balance will fall below the safety level (26-week view) | Agent |
| 2 Need sizing | Manual estimate | B(k) forecast, factual deficit vs buffer, timing, duration, bank-method cross-check | Engine |
| 3 Option search | Scattered, hard to compare | All in-scope products screened on Appendix A + non-credit options, with cost, speed, tenor | Engine |
| 4 Recommendation | RM proposes products at hand, collateral first | Ranked by documented method, "do not borrow" when appropriate, VPBank alternative, AI brief and questions | Engine + AI, **RM reviews** |
| 5 Credit file | Back-and-forth on documents | Checklist split into "bank fetches" vs "customer supplies", conditional advice | Engine, **RM approves** |
| 6-9 | Appraisal, disbursement, monitoring | Out of MVP scope (roadmap: early-warning on falling inflows / late buyers) | Bank |
