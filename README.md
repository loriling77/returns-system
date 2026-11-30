# BathroomSpareParts Returns Portal

Customers submit returns from a shop link. Staff use one review queue to decide the next action, record warehouse findings and authorise eligible refunds. Accounts reconciles those authorisations to external credit notes and payment references.

## Run locally

From this directory in PowerShell:

```powershell
py -m venv .venv
.\.venv\Scripts\python -m pip install -r requirements.txt
.\.venv\Scripts\python -m flask --app desk.app create-staff staff.name@bathroomspareparts.co.uk
.\.venv\Scripts\python -m flask --app desk.app run --host 127.0.0.1 --port 5055
```

Choose a local password when prompted. Open the [customer form](http://127.0.0.1:5055/) or [staff login](http://127.0.0.1:5055/staff/login). Staff access is restricted to the local machine. Seed orders are fictitious. Data persists in `instance/desk.sqlite`. Set `RETURNS_DESK_DB` before starting to use a separate demo database.

## Walk through a return

1. On the home page, enter order **10482**, access code **DEMO-10482**, a contact email and the affected item **A104**. Choose a reason and optionally attach evidence. The confirmation popup gives the saved request reference. OK clears the form. The prototype simulates the confirmation email.
2. Open **Review queue**. Needs review comes first, then the oldest submission within each priority group. Type an item, email, customer description, audit detail or invoice reference into Search. Matches in request details and history show a labelled excerpt. A single digit finds the exact request number or an order number containing that digit. Use R-5 for request 5 only. Open Status, Due or Reason in the header to filter. Open Submitted to switch between the default priority order, oldest first and newest first. Both tables display the original UK submission date and time.
3. Open the request, choose the status and assigned action, adjust its due date or record a warehouse finding, then choose **Save**. The optional multiline staff comment is saved in the internal activity history with its author and time. The changes are recorded together against the signed-in staff account. A stale edit asks you to review the latest record. Select the visible customer email to open your mail app. The audit records the draft request.
4. Completing a cancellation with **Issue refund** records the invoice-based refund once if fulfilment permits it. **Resolve without refund** closes the request without an Accounts entry, including after dispatch. Shortage claims are limited to the units missing, both at submission and at refund approval. For an exchange described in words, select the **Replacement SKU** on the request. Saving the selection records it in the audit history. Completing with **Issue refund** credits the price difference using that SKU. Open **Accounts** to review its net, VAT and gross amounts, edit the external credit note and payment details, then choose **Save** at the top right. Corrections require a reason and add a new history entry. **Export CSV** exports the current search and filters, with monetary values in integer pennies and a currency column.

The shop can link to `/request` and prefill the order number with `?order=10482`. Item links use representative catalogue products for synthetic SKUs. Warehouse assignments and findings are tracked in the request itself. Refund approvals, reconciliation and corrections are journalled. Actual payments, credit notes, warehouse dispatch and email delivery require external systems.

## Implementation and verification

Run `python -m flask --app desk.app seed-return-history` to add fictitious orders and submissions across the current twelve UK calendar weeks. Repeating the command fills newly elapsed dates and skips existing demo orders.

Open **Returns overview** in the staff navigation to rank damaged products by reports or units and customers by request count. Select a chart week to filter both rankings, then open a product or email to review its matching requests. Weeks start on Monday in UK time and include the current week to date. Use the period and cancellation controls above the charts to adjust the scope.

Flask serves accessible HTML forms and a SQLite database. JavaScript adds live table filtering and the submission dialog. Request assignments, invoice calculations and refund limits use deterministic rules. An optional staff evidence-extraction endpoint uses `OPENAI_API_KEY` and optionally `OPENAI_MODEL`. Invoking it sends selected customer evidence to the provider. Opening a staff request immediately shows a local summary. When an AI key is configured, the page also sends the item, return details, activity notes and attachment counts to the configured provider for a short summary and outstanding follow-up details. The desk reuses the result until the summary inputs change. The local summary remains available if AI is offline.

Run `.\.venv\Scripts\python -m pytest -q`. Tests cover intake, authorisation, status transitions, concurrent edits, search, financial journalling and CSV export. Update this walkthrough and [DESIGN.md](DESIGN.md) when changing the workflow, visual system or demo deadlines.

For a deployed service, define staff roles, retention periods and access to financial records and evidence, and replace the simulated order and payment integrations. The local audit journal supports review and reconciliation. [HMRC VAT record keeping](https://www.gov.uk/charge-reclaim-record-vat/keeping-vat-records)
