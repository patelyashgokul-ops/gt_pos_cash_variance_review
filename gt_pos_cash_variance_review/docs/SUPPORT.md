# Support and troubleshooting

Contact Golok Technology: patelyash.gokul@gmail.com.

| Symptom | Check / action |
|---|---|
| Module does not install | Check one top-level addon directory, configured addons path, Odoo 20 APIs, native POS dependencies and first server traceback |
| Menu not visible | Assign the appropriate custom role; auditors have a separate Cash Variance Audit entry; refresh login |
| No review created | Confirm feature was enabled before closing, native closing completed, explicit count supplied and Capture Issues checked |
| Feature disabled | Configuration administrator with native rights must enable it per register; default is disabled |
| Missing actual count | Backend closing may omit counts; original cash cannot be reconstructed from adjusted balances |
| Unsupported drawer | Use one compatible native cash method/journal/statement before accounting starts; multiple/foreign/pre-accounted sources are refused |
| Unknown attribution | Check optional custody mode, opening-before-activity acceptance, both witness documents, same named closer, unchanged operations and no interruption; one operator alone remains unknown |
| Shared classification | Multiple native participants identify one drawer; no arbitrary personal allocation |
| Manager cannot approve | Check role, active company, explicit register, assigned reviewer, latest submission/version and finalized reliable capture |
| Self-approval refused | Use an independent manager who did not author/participate; do not remove safeguards |
| Missing evidence | Prepare Evidence first, then select it; configured reasons and physical/document recounts require evidence |
| Recovery unavailable | No protected pre-accounting receipt means recovery is refused; missing original values cannot be guessed |
| Dashboard differs | Check closing date/timezone, applied filters, currency, authorized stores, finalized original snapshot and separate capture issues; approval never removes variance |
| Currency filter required | Select one currency before monetary pivot/graph totals; no automatic conversion |
| Evidence access denied | Check record company/register/role; public/token links do not bypass evidence authorization |
| Archived employee | Captured IDs remain historical; change active investigator assignment rather than rewriting identity |
| Archived register | Historical records remain available via authorized archived-store filters |
| Archived assignee | Authorized manager reassigns to an active qualified user; retain old history |
| Stale wizard | Reload the record and inspect the latest revision before deciding |
| PDF fails | Check the PDF renderer supported by the native Odoo installation; test authorized HTML printing |

Provide module version, Odoo source/build, sanitized error timestamp and first
traceback, enabled register configuration, role names, selected companies/currency/
period/timezone, capture diagnostic code, reproducible steps and an anonymized
screenshot if necessary. State whether it occurs on a clean staging database and
whether POS/accounting behavior changed. Provide only minimum necessary synthetic
amounts/identifiers. Never send passwords, API keys, database dumps, full receipts,
employee identity documents or unrelated financial records. Redact hostnames and
customer/employee details. Support hours and response times are not guaranteed.

For custody issues, provide only the sanitized declaration reference, stage and diagnostic context. Keep passwords and unnecessary employee/cash-count documents private. Complete native POS accounting journal setup with an authorized administrator before restricted cashiers close their first session.
