# Returns Review Desk Implementation Plan

> **For agentic workers:** Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task by task. Steps use checkbox syntax for tracking.

**Goal:** Turn incoming returns emails into cases that staff can resolve without repeating order lookups or chasing routine evidence.

**Architecture:** A local Flask app stores cases, demo orders, tasks and outbox messages in SQLite. An extraction provider reads messages and supported images. Python rules determine routing, missing evidence and approval requirements.

**Tech stack:** Python, Flask, SQLite, pytest, server-rendered HTML, OpenAI API with an offline fixture provider.

**Spec:** [Approved design](../specs/2026-11-27-returns-review-desk-design.md)

## Global constraints

- “Sending in this prototype means writing to the demo outbox.”
- “Application rules control all transitions and outgoing templates.”
- “Never automatically refuse claims or assign charges.”
- “Refunds, replacements, collections, cancellations and manufacturer contact require an explicit staff action.”
- Label the extraction mode on each result. Keep credentials outside the database and repository.

## Review focus

1. A reply with an existing thread ID but a different sender must go to identity review (task 2).
2. A picture with unreadable text must stay available to staff without creating a guessed product code (task 1).
3. Two workers processing the same message must produce one durable result (task 3).
4. A cancellation approved after packing starts must surface the changed state (task 4).
5. Multiple order lines or an exchange on an international claim must preserve every affected line and route (task 2).

## File and interface map

| File | Responsibility |
|---|---|
| desk/extract.py | extract(message: dict, mode: str) -> dict. Return observations with field, value, source ID and source type, plus attachment issues. |
| desk/rules.py | evaluate(thread: list, orders: list, prior_request: bool) -> dict. Return matched lines, reasons, flags, missing fields, next action and owner. Thread entries carry original messages and validated observations. |
| desk/store.py | ingest(db, message: dict, extraction: dict) -> int and act(db, case_id: int, version: int, action: str, actor: str, note: str) -> dict. Own SQLite transactions and audit history. |
| desk/app.py and desk/templates/ | Local inbox, queues, case review, demo outbox and simulated staff actions. |
| demo/cases.json and demo/images/ | Synthetic orders, dated messages, photos, saved extractions, sequential replies and packing changes. |
| tests/ | Per-task tests below. Use temporary databases and a stub API transport. |
| README.md and requirements.txt | Setup, live and offline operation, demo script and measurement instructions. |

Use native SQLite transactions, unique incoming message IDs, case versions and one automatic-request key per case. Keep original evidence and distinguish order records, customer statements and label observations throughout.

### Task 1 — Extract evidence from a message

- [ ] Write tests/test_extract.py for offline replay, a stubbed live text/image response, unreadable images, unsupported attachments, malformed output and provider failure. Assert each observation references an actual input and an unreadable label produces no code.
- [ ] Run python -m pytest tests/test_extract.py and confirm the missing implementation fails.
- [ ] Implement extract in desk/extract.py and add the first synthetic fixture. Validate structured output and source references. Expose failure for staff review. Never substitute a saved result for a failed live request.
- [ ] Repeat the test command and verify every case passes.
- [ ] Commit the extractor and fixtures.

### Task 2 — Decide the next action across all eight routes

- [ ] Write tests/test_rules.py with a fixture per approved route. Assert required evidence exactly as listed under Follow-up rules in the spec. Cover missing identity, an unrelated email, contradictory codes, ambiguous items, two affected lines, international exchange, optional warranty photo, urgent cancellation and day 29. Assert damage reporting and postage timing appear as distinct policy questions.
- [ ] Run python -m pytest tests/test_rules.py and confirm the rule tests fail.
- [ ] Implement evaluate in desk/rules.py. Resolve identity and lines before routine requests. Aggregate thread evidence. Preserve both policy links, dates and packaging exceptions. Produce a fixed-template request only if the outstanding facts qualify. For a previous request and incomplete reply, return staff review.
- [ ] Repeat the test command and verify all route and precedence cases pass.
- [ ] Commit the policy rules and fixtures.

### Task 3 — Process inbox events exactly once

- [ ] Write tests/test_ingest.py using two connections against a temporary SQLite file. Assert duplicate ingest returns the same case ID and one outbox row. A later photo moves the original case to review. An incomplete reply leaves the request count at one. Inject a failure before commit and verify retry produces one complete result.
- [ ] Run python -m pytest tests/test_ingest.py and confirm failure.
- [ ] Implement ingest and schema creation in desk/store.py. Commit the message, evidence, decision, owner, history and outbox together. Preserve existing cases and tasks on application restart.
- [ ] Repeat the test command and verify concurrency, rollback and thread updates pass.
- [ ] Commit the persistence workflow.

### Task 4 — Complete the staff handoff

- [ ] Write tests/test_actions.py for edit, approve, take over, submit finding and close. Assert a wrong-item case moves from customer service to warehouse and back, and the final simulated reply closes it. Double-clicking approval creates one task. Changing packing state before approval prevents a stale cancellation.
- [ ] Run python -m pytest tests/test_actions.py and confirm failure.
- [ ] Implement act in desk/store.py. Re-read current order state at approval, compare case version, validate allowed actions, persist owner, actor, timestamp, note and simulated effects together. Show the current decision when a stale action is rejected.
- [ ] Repeat the test command and verify each transition and stale approval passes.
- [ ] Commit the staff action workflow.

### Task 5 — Deliver and verify the staff demo

- [ ] Write tests/test_ui.py for queue priority, original email and attachments, separate waiting queue, editable action, takeover and outbox inspection. Exercise the review-to-warehouse-to-closure path through HTTP. Assert fixtures are labelled and loading the next reply updates the original case.
- [ ] Run python -m pytest tests/test_ui.py and confirm failure.
- [ ] Implement desk/app.py and templates. Include a demo inbox that accepts a new sample message and supported photos for live extraction. Use a local demo actor selector. Seed all eight routes and add controls for incoming replies and packing changes.
- [ ] Document environment setup, offline launch and live credentials in README.md and requirements.txt. Provide a manual comparison worksheet with case, method, touches, active seconds and outcome. Time identical tasks from opening the email to completing the same handoff. Record observations only for runs actually performed.
- [ ] Run python -m pytest -q. Launch with python -m flask --app desk.app run. Walk through wrong-item closure, damage follow-up, day-29 review and changed packing state. Inspect the actual queue, history and outbox. Run a separate live smoke check when credentials are available and record its status separately.
- [ ] Commit the verified web demo and walkthrough.
