# Returns Review Desk

A local staff tool for the Bathroom Spare Parts AI challenge. It assembles return cases, requests missing evidence once, and prepares a decision for staff. All orders, messages and images in the walkthrough are synthetic. Actions stay inside SQLite.

## Run on Windows

From this folder in PowerShell:

~~~powershell
py -m venv .venv
.\.venv\Scripts\python -m pip install -r requirements.txt
.\.venv\Scripts\python -m flask --app desk.app run --port 5055
~~~

Open http://127.0.0.1:5055/. The first run seeds a local database under instance/. To start another independent demo, set RETURNS_DESK_DB to a fresh database path before starting Flask.

## Two-minute staff walkthrough

1. Open order 10482. Inspect the order, customer report, illustrated evidence and extracted label code. Approve the warehouse handoff. Enter a finding, return it to customer service and approve an edited response. Inspect the history and simulated outbox.
2. Open Waiting for customer. Order 10483 already has a single request for a damage photo. Choose Demo inbox → Load customer reply. The original case is ready for review. Loading the reply twice should leave one incoming reply and one evidence request.
3. Open 10484. Compare the two published windows on a standard return reported on day 29. Staff resolve the exception.
4. Inspect 10485, then choose Demo inbox → Update packing state. Attempt approval and check the updated decision before proceeding.

Seeded examples also cover a shortage, a fault, compatibility, an exchange and an international return. The queue uses fixed sample dates so comparisons remain repeatable.

## Extraction modes

The seeded walkthrough uses saved, labelled extraction examples. For a live run, supply OPENAI_API_KEY in the process environment and restart. Use Demo inbox → Live AI extraction with a fictitious order, matching email and a new message. This sends the sample content and supported images to the model provider and may incur API charges. The live form is intended for synthetic examples only.

## Verification

~~~powershell
python -m pytest -q
~~~

To compare effort, have the same operator process the same scenario manually and through the desk. Start when opening the email, stop at the same completed handoff, and count each staff lookup, copy, outgoing request or approval. Use a fresh demo database for each run.

| Case | Method | Staff touches | Active seconds | Outcome |
| --- | --- | ---: | ---: | --- |
| Damage, photo initially missing | Manual | | | |
| Damage, photo initially missing | Desk | | | |
| Wrong item, warehouse finding | Manual | | | |
| Wrong item, warehouse finding | Desk | | | |

These fields are for measured observations. Savings in a real team require evaluation with that team's cases and existing tools.

## Policy sources

The rules use the company's [returns policy](https://www.bathroomspareparts.co.uk/returns-policy-31-w.asp) and [FAQs](https://www.bathroomspareparts.co.uk/faq-37-w.asp). Staff decide exceptions, refunds, cancellations, collections and manufacturer referrals. This prototype has no connection to the company's systems.
