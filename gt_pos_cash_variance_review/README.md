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

Approval, recount, evidence uploads and notifications remain reserved for later phases. No custom accounting adjustments are created.

## Financial evidence

The native expected closing balance is authoritative. The component adapter reconciles opening balance (including native opening corrections), signed net cash payments, cash-in and cash-out. Refunds and change are already signed in native payment records. Non-cash payments are excluded. Foreign-currency statement movements, other accounting counterparts, missing statements, draft orders, ambiguous counts and post-accounting data are rejected rather than guessed.

Reviews are unique per session; snapshots are immutable and fingerprinted. Equivalent requests return existing evidence. Finalized evidence cannot be revised; conflicting capture data produces an integrity exception. The private Phase 1 preparatory engine retains revision compatibility for unfinalized evidence, with no public recount action. Applied tolerance is frozen in the closing receipt, so delayed recovery and configuration edits do not reclassify history. Session, store, currency and company ownership is protected.

## Access and responsibility

Cashier reviewer, Store supervisor, Variance manager, Read-only auditor and Configuration administrator roles are provided. Explicit POS assignments and company restrictions apply to every financial record. Cashiers see only explicitly verified personal investigations; shared and unknown investigations stay hidden. Multiple native order users or verified employees mean shared participation with one drawer variance, never a sales-based allocation. A single operator remains unknown: this source has no exclusive physical custody ledger. Therefore this integration never automatically declares single responsibility.

The optional Community `pos_hr` module supplies order employee IDs and session logged-employee history. Only existing employees belonging to the source company are retained as historical IDs. Employees are never inferred from the opener, closer or sales ranking. No names/private employee details, HR ACLs or hard HR dependency are added. Archiving employees or changing order/session users does not rewrite captured identities.

Auditors receive custom read permissions without native POS cashier permissions. Their separate Cash Variance Audit entry avoids granting access to unrelated POS records. Other review menus appear under Point of Sale. All review/snapshot public create, write, copy and delete operations are blocked, including sudo and context-flag attempts. Reasons referenced by history must be archived.

Concurrency uses source row locks, review row locks, PostgreSQL unique constraints and Odoo's native whole-transaction retry mechanism. A stale concurrent capture raises ConcurrencyError; external server callers must use the standard Odoo transaction retry boundary. No manual commits occur in the addon.

See `.test/pos_integration_verification.md`, `.test/cashier_attribution_verification.md`, `.test/phase_02_report.md` and `.test/requirements_traceability.md` for exact APIs, executed checks and remaining verification limits.
