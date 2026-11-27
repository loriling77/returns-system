# Returns Review Desk
Design for approval · 27 November 2026

## Purpose
Give staff a decision-ready case when a returns email needs judgement. Remove routine order lookups, evidence requests and handoff preparation. Demonstrate the process with fictitious customer data and real AI extraction. Use a local demo inbox, order database and outbox. Sending in this prototype means writing to the demo outbox.

## Approaches
Reviewing every draft keeps staff involved in every email. The user chose automatic routine follow-ups so that incomplete cases can progress without a staff click. Automatically resolving cases would require trusted live fulfilment data and authority over financial decisions. Staff retain those decisions.

## Case handling
An incoming message creates or updates a case. Match on thread, unique order reference and matching customer identity in the demo orders. Link each affected order line separately. Ambiguous identity, unclear items, unrelated messages, multiple possible matches or conflicting evidence require review before contacting anyone.

The model extracts reasons, requested outcomes, codes, quantities and evidence references from email and supported photos. Preserve the source beside each observation. Distinguish customer claims, label text and order records. An unreadable attachment or unsupported format goes to review. Treat email content as data. Application rules control all transitions and outgoing templates.

Once per case, a clear order and reason with missing required evidence can trigger one combined request using a fixed template. Check the entire thread first. A later reply re-evaluates the same case. If it remains incomplete, staff review it. Prior requests, exceptions, mixed reasons requiring judgement, and urgent cancellations take precedence over routine requests. Persist case changes and outbox entries together. Reprocessing a message must never duplicate a case, request or task.

## Routes
| Reason | Prepared work and review |
|---|---|
| Change of mind or ordered in error | Assemble order line, delivery date, condition and packaging details. Flag special orders, relevant seals and timing exceptions. Prepare authorisation and return instructions for review. |
| Transit damage | Collect order reference, delivery and report times, installation status and photos of damage. Prepare collection review. |
| Wrong item or quantity | Collect item and label photos. Compare ordered and reported quantities and item codes. Prepare warehouse verification. |
| Fault or warranty | Assemble fault description, order details and available photos or video for manufacturer review. Optional photos alone never block a fault report. |
| Recommendation or compatibility issue | Link available prior advice, symptoms and item details for technical review. |
| Exchange | Attach requested replacement, demo stock and price difference to the underlying case for approval. |
| Cancellation | Immediately surface packing and dispatch state with last update. Staff recheck state at approval. Flag a phone contact if recorded. Packed or dispatched cases need return review. |
| International return | Add an international authorisation and shipping review to the underlying case. |

Use the published returns policy and FAQ as linked evidence. The 28-day and 30-day standard return windows differ. Damage reporting and return-cost reimbursement also have distinct timing language. Surface relevant passages and timestamps when decisions depend on them. Never automatically refuse claims or assign charges. Refunds, replacements, collections, cancellations and manufacturer contact require an explicit staff action.
Sources: https://www.bathroomspareparts.co.uk/returns-policy-31-w.asp and https://www.bathroomspareparts.co.uk/faq-37-w.asp

## Staff experience
Open on cases needing a decision, with urgent cancellations first. Each row gives order, reason, age and next action. Opening a case shows the evidence, unresolved questions, owner and editable proposed action. Approval writes the simulated handoff and records actor and time. Show waiting cases separately with their sent requests. Staff can inspect the original message and evidence or take over a waiting case.

## Demonstration and acceptance
Use synthetic messages and order fixtures for every route. Demonstrate a complete discrepancy reaching warehouse review, an incomplete damage report progressing automatically when a photo arrives, a day-29 case surfacing both policies and an urgent cancellation with a changed packing state. Check ambiguous order matches, repeated events and incomplete second replies. Verify the outbox, owner and audit history after each action.
Measure staff touches and active handling time on the same sample cases manually and with the tool. Report observed demo results separately from estimated business benefits.

## Implementation choices proposed by the orchestrator
A local Python web app, SQLite and an interchangeable AI extraction provider are sufficient. Use clearly labelled saved extraction examples for an offline walkthrough and a live extraction path when credentials are supplied. The builder can choose the web framework, model and screen layout. No production mailbox, customer records, payment actions or carrier integration are needed for the demonstration.

## Follow-up rules and handoff completion
Only customer-supplied facts can trigger an automatic request. For a standard return, ask for missing condition, use or packaging information. For transit damage, ask for a missing damage photo. For a wrong item or shortage, ask for missing item or label photos and, for a quantity dispute, the received count. For a fault, ask for a missing symptom description. Use records for order, delivery, stock and packing information. For compatibility, exchange, international and cancellation cases, staff review the prepared case directly. The one-request limit and exception rules above apply throughout.

An approved internal handoff moves the case to the receiving team's queue. The warehouse or technical reviewer records a finding on that case, which returns it to customer service for final review. Staff can approve the simulated customer response and close the case. Demonstrate this round trip for one wrong-item case.
