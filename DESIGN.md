# BathroomSpareParts Returns Portal

## Retailer identity

The retailer uses deep blue, bright cyan, white surfaces and sans-serif type. The portal uses the retailer's navy for navigation and buttons, dark text on white for dense records, and cyan for accents. The header pairs BathroomSpareParts with the service name Returns Portal. [Bathroom Spare Parts website](https://www.bathroomspareparts.co.uk/)

| Retailer reference | Portal use |
| --- | --- |
| Navy #002E72 and dark navy #00194A | Header, primary actions and link hierarchy |
| Cyan #45BFF0 | Accent on navy and brand divider |
| White and charcoal #333333 | Surfaces and readable body copy |
| Coral #FF2E4D | Retailer accent reference. Operational warnings use labelled badges with darker text. |

Use DM Sans where installed, with Segoe UI and Arial fallbacks. Keep the layout usable without external fonts or images.

## Operational screens

- Returns overview puts reported damage by product and requests by customer above a weekly stacked bar chart. Both rankings use horizontal bars and share the date filter. Expanded rankings retain the same scale. Week selection and queue links work with a keyboard and with JavaScript disabled.

- The review queue opens with Needs review first. Within each priority group, the oldest submitted request appears first. Each row starts with Open and the reference. The assigned action is plain text. Item codes link to representative retailer products.
- Keep a single global search above the table. Place categorical filter and submission-order callouts directly in column headings. Keep the order number beside its request ID and reserve space for the reason. Keep the search label available to assistive technology and preserve keyboard focus during live updates. Use a named, keyboard-scrollable table region on small screens.
- The request page puts status, assigned action, due date and warehouse finding in one form. Save stays at the upper right. Customer evidence and a chronological record of staff actions follow the editor. Customer contact is directly accessible.
- Accounts uses the same table pattern. The spreadsheet icon accompanies the Export CSV label. The export reflects the active filters.
- Keep policy links in the footer. Use asterisks and native required attributes, descriptive field labels, visible keyboard focus, a skip link and text in every status or deadline badge. The confirmation dialog identifies the customer reference and returns to a clean form.

## Status and due dates

Use amber for Needs review, blue for Progressing and green for Completed. Overdue, Due today, Upcoming and Closed carry explicit labels so urgency is readable without colour.

The prototype sets cancellations due on the UK submission date and other requests on the next weekday. The default reconciliation target is the next weekday after refund approval. Weekdays mean Monday to Friday, without a bank-holiday calendar. These are demo assumptions. Staff may adjust a request deadline and the change is audited.

When changing these patterns, check keyboard navigation, required and conditional field names, announcements after search or submission, table overflow at mobile widths and agreement between filtered records and the export.


## Responsive layouts

On phones, put staff access alongside the two-line brand and staff navigation below it. Stack form fields and refund details vertically. Allow long references, email addresses and status indicators to wrap. On phones and tablets, scroll wide registers inside their labelled table regions and keep the Open column visible. Maintain larger touch targets for table actions, header filters and Save.
