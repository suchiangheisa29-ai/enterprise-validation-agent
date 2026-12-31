# Demo script (3 minutes)

## Before you start

- Set `LLM_PROVIDER=mock` in `.env`, so the demo needs no network or quota.
- Run `.venv\Scripts\python -m streamlit run app.py`.
- Check that the blue banner says **Mode: mock**.

## 0:00 - The problem (20 s)

**Show:** the title and the Validate tab.

**Say:** "Purchase-order data is messy, and a reviewer needs to know which rows
are wrong and why. I split that in two: Python rules decide, and an LLM only
explains."

## 0:20 - Run it (30 s)

**Click:** **Use sample data**.

**Say:** "This is 150 synthetic purchase orders with defects I injected. The
rules found 61 violations, 10 of them critical. Five checks could not run
because a value was missing, and those are listed, not silently passed."

**Point at:** the four cards: 150, 61, 5, 10.

## 0:50 - One row in detail (45 s)

**Click:** the expander **ROW-002 | R1 | high**.

**Say:** "This PO number, PO-1001, was already used by ROW-001. The evidence is
the raw value from the file. The explanation and fix sit beside it, and 'Source'
says whether a model or a template wrote them. Here it is a template, because we
are in mock mode."

**Click:** the expander **ROW-002 | R3 | medium**.

**Say:** "The same row also has a GSTIN that is one character short. One row can
break more than one rule."

## 1:35 - Filter and export (25 s)

**Click:** in **Severity**, remove `high` and `medium`.

**Say:** "A reviewer can start with the critical ones: large orders with no
approver."

**Click:** **Download audit report (CSV)**.

**Say:** "The report includes the violations and the checks that could not run,
and it guards against spreadsheet formula injection."

## 2:00 - Evals (45 s)

**Click:** the **Evals** tab.

**Say:** "The rules score 1.000 against ground truth, 61 out of 61. I want to be
clear about what that means: I wrote the data and the rules from the same spec,
so it shows the code matches the spec, not that it works on real data."

**Scroll to:** the prompt comparison.

**Say:** "For explanations I compare two prompts on 20 cases, one pinned model.
Both scored 100% on schema, IDs and required mentions, judge 5 out of 5. I read
that as the eval being too easy to separate the prompts, and the judge is the
same model that wrote the replies, so I am not claiming more than that."

## 2:45 - Close (15 s)

**Say:** "The point of the design is that the model can fail without changing a
single pass or fail result. Next is harder eval cases and a human-checked judge."

## If asked about live mode

Live mode explains at most 10 violations per run and uses templates for the
rest, with a warning showing the count. Do not switch providers mid-demo.
