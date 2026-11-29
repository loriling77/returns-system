# Returns overview implementation plan

Implement the approved [rankings-first design](../specs/2026-11-29-returns-overview.md) within the Flask staff desk.

1. Test the authenticated overview, case-count reconciliation and UK week boundaries.
2. Aggregate submitted cases by SKU, contact email and week. Share exact case selection with the queue and preserve its existing search controls.
3. Add the navigation, two ranked tables and keyboard-accessible weekly bars. Document the filters and run the full suite.
