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
2. Open **Review queue**. Needs review comes first, then the oldest submission within each priority group. Type an item, email, customer description, audit detail or invoice reference into Search. Open Status, Due or Reason in the header to filter. Open Submitted to switch between the default priority order, oldest first and newest first. Both tables display the original UK submission date and time.
3. Open the request, choose the status and assigned action, adjust its due date or record a warehouse finding, then choose **Save**. The changes are recorded together against the signed-in staff account. A stale edit asks you to review the latest record. Select the visible customer email to open your mail app. The audit records the draft request.
4. Completing an eligible cancellation records the invoice-based refund once. Open **Accounts** to review its net, VAT and gross amounts, edit the external credit note and payment details, then choose **Save** at the top right. Corrections require a reason and add a new history entry. **Export CSV** exports the current search and filters, with monetary values in integer pennies and a currency column.

The shop can link to `/request` and prefill the order number with `?order=10482`. Item links use representative catalogue products for synthetic SKUs. Warehouse assignments and findings are tracked in the request itself. Refund approvals, reconciliation and corrections are journalled. Actual payments, credit notes, warehouse dispatch and email delivery require external systems.

## Implementation and verification

Flask serves accessible HTML forms and a SQLite database. JavaScript adds live table filtering and the submission dialog. Request assignments, invoice calculations and refund limits use deterministic rules. An optional staff evidence-extraction endpoint uses `OPENAI_API_KEY` and optionally `OPENAI_MODEL`. Invoking it sends selected customer evidence to the provider. The normal staff review screen works without an AI key.

Run `.\.venv\Scripts\python -m pytest -q`. Tests cover intake, authorisation, status transitions, concurrent edits, search, financial journalling and CSV export. Update this walkthrough and [DESIGN.md](DESIGN.md) when changing the workflow, visual system or demo deadlines.

For a deployed service, define staff roles, retention periods and access to financial records and evidence, and replace the simulated order and payment integrations. The local audit journal supports review and reconciliation. [HMRC VAT record keeping](https://www.gov.uk/charge-reclaim-record-vat/keeping-vat-records)
