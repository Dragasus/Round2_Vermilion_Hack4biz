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
    FC[forecast.py<br/>B(k), buffer, deficit,<br/>what-if]
    EL[eligibility.py<br/>Appendix A 1-10]
    EV[evaluate.py<br/>amount, cost, timing,<br/>repayment source,<br/>non-credit options]
    RC[recommend.py<br/>rank, decide,<br/>VPBank alternative]
    TB[(trace.py<br/>fact book)]
  end
  subgraph AI["AI layer (wcf/agent)"]
    CTX[context.py<br/>masked CONTEXT]
    LLM[llm.py<br/>Anthropic / OpenAI-compatible / offline]
    G[guard.py<br/>no approval language,<br/>traceable numbers,<br/>no identity leak]
    NR[narrator.py<br/>template fallback]
  end
  UI[Flask UI + JSON API<br/>app/server.py]
  AU[(audit.py<br/>consent, review,<br/>masked log)]
  Data --> AN & FC & EL
  FC --> EV --> RC
  EL --> EV
  AN --> RC
  AN & FC & EV & RC --> TB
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

  RM->>UI: open case DN-SMExxxx
  UI->>AU: consent recorded?
  AU-->>UI: no
  UI-->>RM: consent screen (CIC + data use)
  RM->>UI: confirm consent
  UI->>AU: record consent (who, when)
  UI->>ENG: run_case(id, scenario)
  ENG->>DATA: case, 26-week forecast, AR/AP, transactions, P&L, products
  DATA-->>ENG: rows
  ENG->>ENG: analyze → forecast (B(k), buffer, deficit) → Appendix A → amount/cost/timing → rank → decide
  ENG-->>UI: result + fact book (every figure with source/formula)
  UI-->>RM: Analyze / Forecast / Evaluate / Recommend screens
  opt what-if
    RM->>UI: supplier +45 days / customer pays late
    UI->>AU: save scenario, reset review
    UI->>ENG: recompute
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
  RM->>UI: edit letter, approve / request changes / reject
  UI->>AU: record review + snapshot
  alt approved
    UI-->>C: customer view (letter + disclaimer, no approval claim)
  else not approved
    UI-->>C: nothing (HTTP 403)
  end
```

## As-Is and To-Be (summary; full diagrams in the Business Flow deliverable)

| Stage (Appendix C) | As-Is | To-Be (this MVP) | Who acts |
|---|---|---|---|
| 1 Trigger | Gap noticed close to the payment date | Agent flags the coming gap from account flows, invoices and payables (26-week view) | Agent |
| 2 Need sizing | Manual estimate | B(k) forecast, factual deficit vs buffer, timing, duration, bank-method cross-check | Engine |
| 3 Option search | Scattered, hard to compare | All in-scope products screened on Appendix A + non-credit options, with cost, speed, tenor | Engine |
| 4 Recommendation | RM proposes products at hand, collateral first | Ranked by documented method, "do not borrow" when appropriate, VPBank alternative, AI brief and questions | Engine + AI, **RM reviews** |
| 5 Credit file | Back-and-forth on documents | Checklist split into "bank fetches" vs "customer supplies", conditional advice | Engine, **RM approves** |
| 6-9 | Appraisal, disbursement, monitoring | Out of MVP scope (roadmap: early-warning on falling inflows / late buyers) | Bank |
