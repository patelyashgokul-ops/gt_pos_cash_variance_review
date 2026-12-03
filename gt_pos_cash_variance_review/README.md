# POS Cash Variance Review

Golok Technology | Odoo 20 Community | 20.0.4.0.0 | OPL-1
Support: patelyash.gokul@gmail.com | Store price: USD 99

Review POS cash shortages and overages without replacing native closing or accounting.
Install with `-i gt_pos_cash_variance_review`. Enable the feature on the POS configuration, set a non-negative currency tolerance, and assign authorized variance users. Configuration edits require both the custom Configuration administrator role and the applicable native POS configuration permission. Feature defaults to disabled.

## Native closing and recovery

The server-only service is `env['gt.pos.cash.variance']._capture(session, payment_method_closing)`.
`payment_method_closing` has the exact native `close_session_from_ui` shape, keyed by payment method ID with explicit numeric counts. A missing cash key is unavailable; explicit zero is valid. Expected cash and all calculated financial values come from native POS data. The service returns a structured unsupported result for ambiguous data; supported results include review, snapshot and created. Underscore methods cannot be called through RPC. A trusted server caller must supply the native closing payload before accounting begins.

The inherited `pos.session.close_session_from_ui(payment_method_closing)` captures source data before native accounting and creates/finalizes the review only after successful native closing. It returns the original native result. Ordinary POS closers need no investigation permissions. The disabled feature creates no capture records.

The native backend Close Session button uses the same method without a count. Such a closing remains valid but produces a count-unavailable diagnostic, not a fabricated zero-count snapshot. Native daily accounting before the final count also makes original balances unsupported. Supported MVP scope is one native cash method, journal, statement and compatible currency per session, before accounting starts.

If review persistence fails, the protected pre-accounting receipt remains on the session. A Variance manager explicitly assigned to that store and active company may use Recover Cash Variance. Recovery accepts no amounts, uses only that receipt and is idempotent. Missing original evidence is refused, including historical sessions closed before integration. Capture Issues in the session search locates failed/missing captures. Safe diagnostics are visible only in authorized stores; detailed exception traces stay in server logs.

Phase 3 adds controlled explanation, evidence preparation, independent manager decisions, recount observations and an append-only investigation audit history. No custom accounting adjustments are created.

## Financial evidence

The native expected closing balance is authoritative. The component adapter reconciles opening balance (including native opening corrections), signed net cash payments, cash-in and cash-out. Refunds and change are already signed in native payment records. Non-cash payments are excluded. Foreign-currency statement movements, other accounting counterparts, missing statements, draft orders, ambiguous counts and post-accounting data are rejected rather than guessed.

Reviews are unique per session; snapshots are immutable and fingerprinted. Equivalent requests return existing evidence. Finalized evidence cannot be revised; conflicting capture data produces an integrity exception. Recounts record separate observations and custody status; they never replace native amounts. Applied tolerance is frozen in the closing receipt, so delayed recovery and configuration edits do not reclassify history. Session, store, currency and company ownership is protected.

## Access and responsibility

Cashier reviewer, Store supervisor, Variance manager, Read-only auditor and Configuration administrator roles are provided. Explicit POS assignments and company restrictions apply to every financial record. Cashiers see only explicitly verified personal investigations; shared and unknown investigations stay hidden. Multiple native order users or verified employees mean shared participation with one drawer variance, never a sales-based allocation. A single operator remains unknown: this source has no exclusive physical custody ledger. Therefore this integration never automatically declares single responsibility.

The optional Community `pos_hr` module supplies order employee IDs and session logged-employee history. Only existing employees belonging to the source company are retained as historical IDs. Employees are never inferred from the opener, closer or sales ranking. No names/private employee details, HR ACLs or hard HR dependency are added. Archiving employees or changing order/session users does not rewrite captured identities.

New captures also freeze the linked system-user IDs of participating employees inside immutable source provenance. Changing an employee's linked user later cannot remove that approval exclusion. Legacy Phase 2 snapshots preserve their original operator/employee IDs; the first workflow action records the then-current employee-to-user resolution in a labelled protected event. This resolution is workflow-time evidence and is not represented as an original closing-time fact. Approval excludes both preserved and currently linked users.

Auditors receive read permissions without native POS cashier group membership. Phase 4 permits reading explicitly authorized store configurations and capture-source sessions for capture health monitoring; accounting and private HR permissions are not granted. Their separate Cash Variance Audit entry opens investigations. Other review menus appear under Point of Sale. All review/snapshot public create, write, copy and delete operations are blocked, including sudo and context-flag attempts. Reasons referenced by history must be archived.

Concurrency uses source row locks, review row locks, PostgreSQL unique constraints and Odoo's native whole-transaction retry mechanism. A stale concurrent capture raises ConcurrencyError; external server callers must use the standard Odoo transaction retry boundary. No manual commits occur in the addon.

See `.test/pos_integration_verification.md`, `.test/cashier_attribution_verification.md`, `.test/phase_02_report.md` and `.test/requirements_traceability.md` for exact APIs, executed checks and remaining verification limits.

## Investigation workflow

The established database codes remain compatible with Phase 2: `none` (No Review Required), `explanation` (Pending Explanation), `review` (Pending Review), `recount` (Recount Requested), `approved` and `rejected`. Capture issues are separate session diagnostics.

An eligible store investigator prepares evidence through Prepare Evidence, then submits a reason and meaningful explanation. Unknown causes are acceptable: select Unexplained Shortage or Other and state what is known without admitting misconduct. Shared and unknown drawers require a supervisor or manager. Investigation ownership is separate from captured cashier identities. Assignment requires active, qualified users explicitly authorized for the company and register.

Each submission freezes the reason label, code, evidence requirement, explanation, author, timestamp, snapshot reference and evidence references. Return for Explanation preserves that revision and permits a new one. Referenced reasons can be archived, while historical labels remain readable. Ordinary users cannot delete reviews or history.

The assigned manager can approve, reject, return for explanation or request a recount. Every decision requires meaningful notes and targets an exact submission, snapshot and workflow version. Only an authorized manager can reopen a rejection with a reason. Approved records cannot be reopened through ordinary workflow actions. Authors, verified responsible cashiers and reliably linked drawer participants cannot approve their own investigation, even when they have manager permissions.

Approval accepts the documented investigation conclusion. It does not establish misconduct or liability, authorize wage deductions, indicate recovered cash or change accounting. A missing independent manager leaves the case pending review.

Recounts distinguish original cash with verified custody, original count-document review, later counts with uncertain custody and unavailable outcomes. An explicit zero is valid; missing amounts are not zero. Physical/document counts require evidence; original cash verification also requires meaningful custody notes. Expected 1000 and original actual 950 always retain the official -50 variance, even if a separate recount observes 975 and a -25 observed difference. No POS session is reopened.

Evidence uses standard private Odoo attachments and immutable metadata. Use the controlled upload action; generic upload/reassignment, public links, access-token bypass, replacement and deletion are refused for investigation attachments. The narrow attachment extension leaves unrelated Odoo documents under their native behavior. Uploads are limited to 20 MB each. Submitted revisions reference existing evidence without duplicating attachment binaries.

Dedicated activities request explanation, review, recount or capture-issue investigation. Assignments stay within eligible store/company users; obsolete module activities are cancelled without closing unrelated tasks. No automatic email campaign or scheduled escalation is provided.

Workflow transitions lock the review row, re-read state and revision, and atomically persist decisions and audit events. Stale dialogs and duplicate submissions are rejected. Odoo's standard request transaction retry handles database serialization conflicts; the addon never manually commits. Audit history is append-only through application APIs, not cryptographically tamper-proof. Administrators with direct database/filesystem access can alter underlying records or evidence. Historical Phase 2 captures predate workflow events; their original financial snapshots remain the evidence of capture.

Current Phase 3 validation results and limitations are recorded in `.test/phase_03_report.md`; do not infer release readiness from the presence of workflow buttons alone.


## Dashboard and reporting (Phase 4)

The dependency is Community `point_of_sale` only, including its standard web/mail/account dependencies. Use an Odoo 20 Community server matching the locally verified APIs (this checkout uses `ir.access`). Copy the addon into a configured custom addons path, restart Odoo, update the apps list and install POS Cash Variance Review. Upgrade existing installations with `-u gt_pos_cash_variance_review` after backing up the database and filestore. This code does not support Odoo 19 or Enterprise-only APIs. Do not install development fixtures in production.

Under Point of Sale > Cash Variance Review, use Dashboard, Investigations, Capture Issues, Reports and Configuration. A Configuration administrator configures stores/reasons; that role alone cannot read financial analytics. Store supervisors, Variance managers and auditors can open analytics only for explicitly assigned stores within their active allowed companies. Add a user to the store's Authorized variance users and assign the appropriate custom role. Company selection narrows the current company context; it cannot add authorization. Native POS configuration permissions may also be needed to configure the register. Cashier reviewers submit verified personal investigations, rather than viewing peer comparisons.

The default dashboard period is This Month through today. All date ranges use actual POS session `stop_at`, persisted as the review closing date, converted from complete selected local days in the native request timezone, then the user's profile timezone, falling back to UTC. The upper bound is exclusive midnight after the last local day. Weeks follow the week-start setting of the user's Odoo language; months follow the local calendar. Review creation/approval dates are not substituted. Apply filters commits the visible reporting scope; reset restores the current month; refresh re-queries current committed state. An error removes the previous totals and offers retry. Options include archived authorized stores, so existing history remains discoverable.

Reporting grain is one finalized captured POS session, linked to its immutable snapshot frozen by successful native closing. Explanation revisions, evidence, recounts, decisions and events do not add financial rows. Only valid available original counts contribute monetary values. Pending, approved and rejected metrics reflect current workflow state. Financial discrepancies remain in totals after approval/rejection. This is a read-only SQL view queried using the normal ORM and the same global company/store boundaries; analytics use no elevated `sudo()`.

Metric definitions:

- Captured sessions: distinct valid captured sessions. Matched: currency-rounded original variance is zero. Negative means shortage, positive means overage.
- Total shortage: sum of absolute negative original variances. Total overage: sum of positive original variances. Net: overage minus shortage. Absolute variance: shortage plus overage.
- Within tolerance includes exact matches and amounts at the historical applied tolerance. Outside tolerance uses the original tolerance, rather than current POS settings.
- Pending investigations: explanation, review or recount requested. Awaiting manager: pending review. Approved/rejected: current workflow state.
- Exact match rate: matched / captured * 100; N/A without captures.
- Cash Accuracy Indicator: max(0, 100 - absolute variance / sum(abs(original expected cash)) * 100). This is a weighted monetary indicator, not the percentage of discrepancy-free sessions. Zero/unavailable expected denominator returns N/A. The unclamped absolute variance rate remains visible.
- Average absolute variance per session: absolute variance / captured sessions for the same group and currency.
- Capture issues: distinct authorized source sessions with unresolved capture receipts. Their scope uses closing dates, company, store and currency; cashier, attribution and investigation states cannot be known for missing captures and do not apply. Capture coverage is N/A because historical eligibility cannot be reliably reconstructed. Disabled sessions outside scope are not zero-variance captures.

Monetary values are separated by currency, with no exchange conversions. Dashboard counts may span currencies. Each chart uses one explicit/labeled currency. Native monetary pivot/graph totals spanning currencies are rejected server-side; select one currency in the search panel or open the native report from that currency's KPI card. A currency column does not make a cross-currency grand total meaningful. Native lists and CSV/XLSX exports retain the currency field. Export is provided by Odoo's standard controller; no additional spreadsheet library or custom download endpoint is introduced.

Store analysis groups currency, company and register. Cashier analysis groups by a stable captured employee/user key and historical label, together with company/store/currency. Shared drawers and unknown attribution appear as separate categories and are never allocated among individuals. Individual attribution requires a trusted source that proves exclusive drawer custody, immutable identity and source evidence at closing. Native opener/closer, one order employee, sales shares and investigator assignment are insufficient. This installed native POS source does not provide that proof, so automatic captures remain shared or unknown. No production workflow fabricates verified cashier histories. Tests of reserved single-attribution behavior must be labeled trusted fixtures.

Repeated Cash Variances provides minimum shortage count, outside-tolerance count and accumulated shortage filters, alongside captured session volume. These thresholds only select descriptive groups and never score employee misconduct or liability. They do not change overall dashboard financial KPIs. Reason analysis uses each current submitted revision; approved cases use the revision referenced by the latest approval decision. Frozen reason codes/labels survive renaming and archiving. Recorded explanations are not verified causes.

The queue shows the oldest 40 filtered pending cases; the full native report provides the complete list. Open age uses completed 24-hour periods since original capture, floored and clamped at zero. Bands are [0,2), [2,4), [4,8), and [8,infinity) completed days. It is not elapsed manager-review time. Queue dates and reporting groups use the user's reporting timezone; native export retains its standard date formatting. Group tables show up to 500 groups, with a notice and full native report access. No attachment binaries are loaded by analytics.

The Print menu offers POS Cash Variance Investigation. It includes the original financial snapshot, submitted explanation, separate recount observations, manager decisions and concise audit history. Direct report rendering checks record access server-side, including direct URLs. Standard company external layout supplies the logo. PDF generation requires the renderer supported by the local Odoo installation; HTML rendering uses the same authorized template. Supporting evidence binaries are excluded. Approval does not represent cash recovery or an accounting adjustment.

Capture Health provides filters for failed captures, missing reliable counts, pending recovery, unsupported sources and resolved diagnostics. Last diagnostic and latest committed successful recovery time are visible only to authorized store/company users. Failed recovery transactions roll back, so unsuccessful attempts remain in authorized server logs. Historical captures without recovery metadata show no invented date or category. Recovery is offered only when the protected original closing receipt exists.

Troubleshooting: an empty dashboard can mean no finalized captures in the selected closing period, missing store assignments or inactive companies. Check Capture Issues before concluding that cash monitoring is complete. For missing counts, retain original documents and investigate; never reconstruct the original native count from adjusted balances. For persistence failures, authorized managers can recover only the protected original pre-accounting receipt. A mixed-currency pivot message requires selecting one currency. If no independent manager is eligible, assign an authorized independent reviewer; do not weaken approval restrictions. Archived users may need an active replacement assignee while history remains unchanged.

No fraud scoring, wage deductions, employee liability, recovered-cash accounting, automatic journal adjustments, card/bank settlement reconciliation, external BI/messaging, hardware, CCTV or multi-drawer allocation is provided. Release packaging and commercial publication belong to Phase 5. Actual Phase 4 execution evidence and any outstanding blockers are recorded under `.test/phase_04_report.md`; feature descriptions do not imply all release checks have passed.
