# POS Cash Variance Review

Golok Technology | Odoo 20 Community only | 20.0.1.0.0 | OPL-1 | USD 99

Preserve original POS cash differences, investigate shortages and overages,
record recount observations and obtain independent manager decisions.
Native POS closing and accounting remain the financial source of truth.

Verified individual attribution is available only through the optional documented
exclusive-custody workflow: a named cashier accepts before the first order or cash
movement, with independent opening and closing witnesses and immutable supporting
documents. Ordinary native sessions remain shared or unknown. These operational
attestations do not guarantee physical access control or establish liability.

## Installation and first use

Back up the database and filestore. Extract the archive so a configured addons
directory contains exactly `gt_pos_cash_variance_review/__manifest__.py`.
Restart Odoo, update the Apps list and install **POS Cash Variance Review**.
Server installation: `odoo-bin -d YOUR_DATABASE -i gt_pos_cash_variance_review --stop-after-init`.
Use an Odoo 20 Community build with the native APIs described below. Other Odoo
major versions and Enterprise configurations are unsupported.

The only direct dependency is Community `point_of_sale`; Odoo installs its native
web, mail and accounting dependencies. No additional production Python or browser
library is required. Optional Community `pos_hr` enriches participation history;
it does not establish exclusive custody. No application demo records are shipped.
The isolated verification checkout was Community commit
`296f75f32e96875088f17b95bc6ae31032cef3b1`; this development branch uses
`ir.access` and OWL 3. Confirm compatible native APIs before deployment.

1. Give an administrator the Configuration administrator role and the applicable
   native POS configuration permission.
2. Open the POS configuration, enable Cash Variance Review and set a finite,
   non-negative tolerance in the POS currency. The feature is disabled by default.
3. Add each authorized user to that register's Authorized variance users.
4. Assign a supervisor and a separate Variance manager. Both must belong to the
   store company. Assign an independent manager who did not participate in the drawer.
5. Close a test POS session normally with an explicit native cash count.
6. Open Point of Sale > Cash Variance Review > Investigations or Dashboard.
7. Check Capture Issues, submit an explanation, review independently and print
   the investigation summary. See [First-use checklist](docs/FIRST_USE.md).

## Supported cash source and closing behavior

Supported scope is one native cash payment method, compatible cash journal and
statement in the session currency, with original balances available before
accounting begins. Cash refunds and change are already signed in native payments.
Non-cash payments are excluded. Opening corrections, cash in and cash out are
reconciled against native expected cash; unsupported counterparts are refused.

`Variance = currency.round(actual counted cash - native expected cash)`.
Negative means shortage, positive means overage. Exact matches and discrepancies
at or within historical tolerance require no investigation. The tolerance is
frozen at closing. Configuration edits do not reclassify historical sessions.
An explicit zero count is valid. Missing counts remain unavailable.

The inherited native `close_session_from_ui(payment_method_closing)` captures
original evidence before native accounting and finalizes only after successful
closing. Native permissions and accounting adjustments remain in effect. The
module does not introduce a custom count or bypass native closing controls.
The backend Close Session action may supply no count; this produces a diagnostic,
not an invented zero-count snapshot. Daily accounting before the final count,
ambiguous cash methods, incompatible currencies or unreliable source data are
unsupported. Native closing remains authoritative when custom capture fails.

## Roles and store assignments

| Role | Purpose |
|---|---|
| Configuration administrator | Configure feature, tolerance, authorized users and reasons; native POS configuration rights also apply |
| Cashier reviewer | Investigate reliably documented own cases; shared/unknown cases are hidden |
| Store supervisor | Investigate shared/unknown drawers and use authorized store analytics |
| Variance manager | Assign investigations, decide, reopen rejection and recover reliable captures |
| Read-only auditor | Read authorized stores, analytics, evidence and reports without POS cashier membership |

Roles alone do not grant store access. Every company and explicit register
assignment must match. Selecting additional companies or forged store IDs cannot
grant membership. Configuration administration alone grants no financial analytics.
Native export permission is included for supervisor, manager and auditor roles.

## Attribution and historical identities

Multiple native order users or employee participants identify a shared drawer.
Without a complete witnessed custody declaration, a single or absent operator
remains unknown because participation does not prove exclusive custody. Session owner, closer, last order and sales proportions never
establish individual responsibility. Shared differences are never allocated.
Employee IDs and linked participant users are preserved at capture where available.
Archiving an employee does not rewrite captured history. Earlier private phase
checkpoints without frozen links preserve the first workflow-time resolution in
a labelled event; this is not represented as original closing-time evidence.

## Optional verified named-cashier custody

1. Complete native accounting setup first, including the standard POS sales and
   closing journals. A cashier is not granted accounting-administrator rights by
   this addon. Enable Document Exclusive Drawer Custody per POS.
2. Use separate named accounts and a drawer under one cashier's exclusive control.
   Open the native session and count the opening float normally.
3. Before any order (including cancelled orders) or cash movement, an authorized
   supervisor/manager opens Drawer Custody from the session and witnesses opening.
   Select the named cashier, identify the drawer/seal and upload the opening document.
4. The named cashier signs Accept Exclusive Custody using their own authenticated
   account before any order/cash movement. Opening facts must still match.
5. Process sales/refunds and cash movements normally under that cashier's account.
   Native cash-in/out permissions remain in effect: a lead cashier who performs
   movements needs the corresponding native POS authority. A movement recorded
   by another user cannot establish exclusive single-cashier custody.
   Record any handover, sharing or uncertainty with Record Interruption. An
   interrupted declaration cannot be restarted or converted into single custody.
6. After completing the transactions, the cashier signs Declare Closing Custody
   with a supporting document. An independent supervisor signs Witness Closing
   with a separate document and checks the drawer/seal and retained count record.
7. The same named cashier submits the explicit native closing count. The addon
   verifies the authenticated statements, document hashes, native participants,
   unchanged operations since declaration, company/store and closing identity.
8. A complete consistent declaration captures Verified single cashier and grants
   the cashier access to their own investigation. The cashier submits explanation
   and evidence. A manager who neither handled the drawer nor signed the custody
   statements independently approves. The original financial variance remains.

Incomplete declarations, a different closer/operator, unlinked or multiple POS
employees, operations changed after witnessing, interruptions or conflicting
cash-movement actors cannot establish a single cashier. They fall back to shared
or unknown without blocking native closing. Custody documents, statements and
timestamps are protected through application APIs; the original declaration is
linked from the review and retained in its immutable financial provenance.

The process verifies documented operational custody under the stated conditions.
Shared credentials, unrecorded physical access or false attestations cannot be
detected by software alone. Do not claim hardware certification, misconduct,
employee liability or salary deductions. No historical custody is reconstructed.

## Investigation, evidence and decisions

Outside-tolerance cases start Pending Explanation. A supervisor/manager assigns
an eligible investigator and independent reviewer. Prepare Evidence uploads a
private file (up to 20 MB each) with a meaningful description. Choose an active
reason and meaningful explanation, select supporting evidence, then Submit
Explanation. Evidence is mandatory for reasons configured to require it.
Unknown causes may be documented as unknown; an explanation is not an admission.

Submitted revisions freeze reason label/code, explanation, author, time, original
snapshot and evidence references. History and evidence cannot be edited or deleted
through the application, including generic attachment reassignment, token/public
downloads and replacement. Incorrect draft uploads remain in history; select the
appropriate documents in the next revision. Upload only necessary business evidence.

The assigned manager approves, rejects, returns for explanation or requests a
recount using meaningful notes. Stale dialogs fail and must be reloaded. Approval
excludes submission authors, responsible cashiers and recorded drawer participants,
including preserved employee-user links. Rejection can be reopened by an authorized
manager with a reason. Approved records cannot be reopened through ordinary actions.
Without an eligible independent manager, the case remains pending review.

Approval records an investigation decision. It does not mean cash recovery,
employee liability, misconduct, salary deduction or accounting correction.

## Recounts and protected history

The manager requests a recount with instructions and an authorized investigator.
Record original cash with documented custody, count-document review, later cash
with uncertain custody, or unavailable. Physical/document observations require
supporting evidence. Original-cash verification also requires custody notes.
Zero must be explicitly provided; missing is not zero. This is an investigator
attestation, not hardware or forensic certification of physical custody.

Example: expected 1000, original actual 950, original variance -50. A recount of
975 records a separate observed difference of -25; the original -50 remains in
reports and accounting stays unchanged. Revision, recount and decision history
is application-protected and append-only. Unrestricted database/filesystem
administrators are outside these protections.

## Dashboard formulas and reports

Reporting grain is one finalized original closing snapshot per captured session.
Recounts, evidence and audit events cannot multiply financial totals. Refresh and
Apply filters query current data; the dashboard is not pushed live automatically.

| Metric | Formula / definition |
|---|---|
| Captured / matched | Reliable original counts / currency-rounded variance equals zero |
| Shortage / overage | Sum of absolute negative / positive original variances |
| Net / absolute variance | Overage minus shortage / shortage plus overage |
| Within / outside tolerance | Original absolute variance compared with frozen tolerance; matches are within |
| Exact match rate | Matched / captured × 100; N/A without captures |
| Cash accuracy indicator | max(0, 100 − absolute variance / sum(abs(expected cash)) × 100); N/A for zero denominator |
| Pending / awaiting | Explanation, review or recount / pending manager review |
| Approved / rejected | Current investigation state, retaining original discrepancies |
| Capture issues | Unresolved authorized source-session diagnostics, separate from valid money |

The accuracy indicator is monetary weighted, not the fraction of matching sessions.
Coverage is N/A because historical eligibility cannot be reconstructed reliably.
Select period, company, register, attribution, state and currency. Closing dates
use native session `stop_at` and whole local days in request/profile timezone,
falling back to UTC; the next midnight is exclusive. Default is this month to today.
Weeks follow the native language setting. Investigation/approval dates are not
substituted for closing dates. Queue aging is completed 24-hour days since capture.

Monetary groups remain separate by currency, without conversion. Native pivots
and graphs reject cross-currency monetary grand totals; select one currency.
Counts may span currencies. Keep currency columns in exports. Store/cashier/reason,
trend, status, repeated-variance and capture-health reports use the same authorized
scope. Shared and unknown groups remain separate. Individual cashier reporting uses the reliable named-user identities captured by
the complete witnessed custody workflow; other sessions remain separate.
The open queue is limited to 40 cases and grouped tables to 500 groups; use the
full native report for more. Repeated-variance thresholds are descriptive filters,
not employee risk or misconduct scores.

Use native list Actions > Export for authorized CSV/XLSX downloads. Print > POS
Cash Variance Investigation produces an authorized original snapshot, explanations,
separate recounts, decisions and audit summary; evidence binaries are excluded.
PDF requires the renderer supported by the Odoo installation. HTML uses the same
authorized template. Direct report URLs also check access.

## Capture issues and recovery

Open Capture Issues before assuming an empty dashboard means no differences.
An assigned Variance manager in the active company can recover only the protected
pre-accounting receipt retained after a persistence failure. Recovery accepts no
amounts and is idempotent. A missing original count or unavailable source cannot be
reconstructed from adjusted balances. Keep original count documentation for a
separate investigation; never write a guessed historical snapshot.
Latest Committed Recovery Attempt means successful committed recovery; failed
requests roll back and remain in authorized server logs.

## Upgrade, uninstall and support

Back up database and filestore together, test a restored staging copy, stop workers,
replace the complete addon and run `odoo-bin -d YOUR_DATABASE -u
gt_pos_cash_variance_review --stop-after-init` before restarting. Check original
snapshot/revision/attachment counts and scoped access. No earlier commercial
release exists: 20.0.2/3/4 were private phase checkpoints. The initial public
candidate is 20.0.1.0.0; tested checkpoint schema updates use explicit `-u`.
Do not install a private checkpoint on customer systems.

Uninstalling can permanently remove custom investigations, evidence and history.
Retain authorized exports plus database/filestore backups first. Do not expect
custom history to survive uninstall/reinstall. Native POS/accounting remains native.
See [Support and troubleshooting](docs/SUPPORT.md) and [Release notes](docs/RELEASE_NOTES.md).

No automatic salary deductions, fraud classification, cash recovery accounting,
shared-drawer allocation, historical reconstruction, replacement accounting,
card settlement, external messaging or guarantee of individual attribution is
included. Support: patelyash.gokul@gmail.com. No response-time guarantee is offered.
