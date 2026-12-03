# POS Cash Variance Review

Golok Technology | Odoo 20 Community | 20.0.2.0.0 | OPL-1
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

Auditors receive custom read permissions without native POS cashier permissions. Their separate Cash Variance Audit entry avoids granting access to unrelated POS records. Other review menus appear under Point of Sale. All review/snapshot public create, write, copy and delete operations are blocked, including sudo and context-flag attempts. Reasons referenced by history must be archived.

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
