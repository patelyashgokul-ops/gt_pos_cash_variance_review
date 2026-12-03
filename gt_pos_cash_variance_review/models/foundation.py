import math
import hashlib
import json
from psycopg2.errors import UniqueViolation
from odoo import api, fields, models
from odoo.exceptions import AccessError, ValidationError, ConcurrencyError

PREFIX = 'gt_pos_cash_variance_review.'

class Config(models.Model):
    _inherit = 'pos.config'
    variance_enabled = fields.Boolean(string='Enable Cash Variance Review', default=False)
    variance_tolerance = fields.Monetary(string='Allowed Cash Variance', currency_field='currency_id')
    variance_user_ids = fields.Many2many('res.users', string='Authorized variance users', copy=False)

    def _check_variance_config(self, vals):
        protected = {'variance_enabled', 'variance_tolerance', 'variance_user_ids'}
        if set(vals) & protected or any('default_' + name in self.env.context for name in protected):
            if not self.env.su and not self.env.user.has_group(PREFIX + 'group_config'):
                raise AccessError('Variance configuration administrator required.')

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            self._check_variance_config(vals)
        return super().create(vals_list)

    def write(self, vals):
        self._check_variance_config(vals)
        if set(vals) & {'company_id', 'currency_id'}:
            self.check_access('write')
            if self.env['gt.pos.cash.variance'].sudo().search_count([('config_id', 'in', self.ids)]):
                raise ValidationError('Historical review company and currency cannot be changed.')
        return super().write(vals)

    @api.constrains('variance_user_ids', 'company_id')
    def _check_variance_users(self):
        for rec in self:
            if any(rec.company_id not in user.company_ids for user in rec.variance_user_ids):
                raise ValidationError('Authorized store users must belong to the store company.')

    @api.constrains('variance_tolerance')
    def _check_tolerance(self):
        for rec in self:
            if not math.isfinite(rec.variance_tolerance) or rec.variance_tolerance < 0:
                raise ValidationError('Tolerance must be finite and non-negative.')

class Reason(models.Model):
    _name = 'gt.pos.cash.variance.reason'
    _description = 'Cash variance reason'
    _order = 'sequence, id'
    name = fields.Char(required=True, translate=True)
    code = fields.Char(required=True, index=True)
    company_id = fields.Many2one('res.company', ondelete='restrict')
    active = fields.Boolean(default=True)
    description = fields.Text()
    sequence = fields.Integer(default=10)
    evidence_required = fields.Boolean()

    def write(self, vals):
        self.check_access('write')
        if 'company_id' in vals and self.env['gt.pos.cash.variance'].sudo().search_count([('reason_id', 'in', self.ids)]):
            if any(reason.company_id.id != vals['company_id'] for reason in self):
                raise ValidationError('Historical reason scope cannot be changed.')
        return super().write(vals)

    def unlink(self):
        self.check_access('unlink')
        if self.env['gt.pos.cash.variance'].sudo().search_count([('reason_id', 'in', self.ids)]):
            raise ValidationError('Archive reasons referenced by reviews.')
        return super().unlink()

class Review(models.Model):
    _name = 'gt.pos.cash.variance'
    _description = 'POS cash variance review'
    _order = 'id desc'
    _check_company_auto = True
    _reference_unique = models.Constraint('unique(name)', 'Review reference must be unique.')
    _session_unique = models.Constraint('unique(session_id)', 'Only one review per session.')
    name = fields.Char(required=True, readonly=True, copy=False)
    session_id = fields.Many2one('pos.session', required=True, ondelete='restrict', check_company=True)
    config_id = fields.Many2one('pos.config', required=True, readonly=True, ondelete='restrict', check_company=True)
    company_id = fields.Many2one('res.company', required=True, readonly=True, ondelete='restrict')
    currency_id = fields.Many2one('res.currency', required=True, readonly=True, ondelete='restrict')
    closing_at = fields.Datetime(readonly=True)
    finalized = fields.Boolean(readonly=True, copy=False)
    attribution_evidence = fields.Text(readonly=True)
    attribution_source = fields.Char(readonly=True)
    participant_employee_ids = fields.Json(readonly=True, help='Verified native employee record IDs at capture; no private HR data copied.')
    responsible_user_id = fields.Many2one('res.users', readonly=True)
    cashier_identity = fields.Char(readonly=True, help='Verified identity only; never inferred from session ownership.')
    cashier_user_id = fields.Many2one('res.users', readonly=True)
    attribution = fields.Selection([('single','Verified single cashier'),('shared','Shared cash drawer'),('unknown','Unknown attribution')], required=True, default='unknown')
    snapshot_id = fields.Many2one('gt.pos.cash.variance.snapshot', string='Current Snapshot', readonly=True, ondelete='restrict', copy=False)
    snapshot_ids = fields.One2many('gt.pos.cash.variance.snapshot','review_id', string='Snapshot History')
    reason_id = fields.Many2one('gt.pos.cash.variance.reason', ondelete='restrict', check_company=True)
    explanation = fields.Text()
    reviewer_id = fields.Many2one('res.users')
    approved_by_id = fields.Many2one('res.users', readonly=True)
    approved_at = fields.Datetime(readonly=True)
    state = fields.Selection([('none','No Review Required'),('explanation','Pending Explanation'),('review','Pending Review'),('recount','Recount Requested'),('approved','Approved'),('rejected','Rejected')], readonly=True)
    classification = fields.Selection([('matched','Matched'),('within','Within tolerance'),('required','Review required')], readonly=True)
    direction = fields.Selection([('matched','Matched'),('shortage','Shortage'),('overage','Overage')], readonly=True)
    opening = fields.Monetary(related='snapshot_id.opening')
    net_cash_payments = fields.Monetary(related='snapshot_id.net_cash_payments')
    cash_in = fields.Monetary(related='snapshot_id.cash_in')
    cash_out = fields.Monetary(related='snapshot_id.cash_out')
    provenance = fields.Text(related='snapshot_id.provenance')
    expected = fields.Monetary(related='snapshot_id.expected')
    actual = fields.Monetary(related='snapshot_id.actual')
    variance = fields.Monetary(related='snapshot_id.variance')
    absolute_variance = fields.Monetary(related='snapshot_id.absolute_variance')
    tolerance = fields.Monetary(related='snapshot_id.tolerance')

    @api.model_create_multi
    def create(self, vals_list):
        raise AccessError('Reviews require the private capture service.')

    def write(self, vals):
        raise AccessError('Use controlled investigation actions. Financial and identity history cannot be edited.')

    def unlink(self):
        raise AccessError('Review history cannot be deleted.')

    def copy(self, default=None):
        raise AccessError('Review history cannot be duplicated.')

    @api.model
    def _classify(self, currency, expected, actual, tolerance):
        if not all(math.isfinite(v) for v in (expected, actual, tolerance)) or tolerance < 0:
            raise ValidationError('Invalid financial input.')
        variance = currency.round(actual - expected)
        sign = currency.compare_amounts(variance, 0)
        classification = 'matched' if sign == 0 else ('within' if currency.compare_amounts(abs(variance), tolerance) <= 0 else 'required')
        return dict(variance=variance, absolute_variance=abs(variance), classification=classification,
                    direction='shortage' if sign < 0 else 'overage' if sign > 0 else 'matched',
                    state='explanation' if classification == 'required' else 'none')

    @api.model
    def _authorize_capture(self, session):
        session.ensure_one()
        session.check_access('read')
        if self.env.su:
            return
        if session.company_id not in self.env.companies or self.env.user not in session.config_id.variance_user_ids:
            raise AccessError('Company and explicit store authorization required.')
        if not self.env.user.has_group(PREFIX + 'group_manager'):
            raise AccessError('Variance manager required for capture.')

    @api.model
    def _attribution_data(self, session, orders):
        """Participation proves sharing, never exclusive physical custody."""
        operators = orders.user_id.ids
        employees = orders.mapped('employee_id') if 'employee_id' in orders._fields else None
        if employees is not None:
            if 'logged_employee_ids' in session._fields:
                employees |= session.sudo().logged_employee_ids
            employees = employees.sudo().exists().filtered(lambda e: e.company_id == session.company_id)
        employee_ids = employees.ids if employees is not None else []
        return dict(operators=sorted(operators), employees=sorted(employee_ids),
                    attribution='shared' if len(operators) > 1 or len(employee_ids) > 1 else 'unknown')

    @api.model
    def _source_data(self, session, payment_method_closing=None):
        """Private adapter for the exact native closing RPC mapping; never an RPC endpoint.

        The native closing adapter calls this before accounting. The count is the operator's
        native closing input, not a computed balance or a client-supplied expected amount.
        Adjusted closing balances are never used to reconstruct this payload.
        """
        self._authorize_capture(session)
        if not session.config_id.variance_enabled:
            return {'supported': False, 'code': 'disabled'}
        if session.state not in ('opened', 'closing_control'):
            return {'supported': False, 'code': 'unsupported_session_state'}
        methods = session.payment_method_ids.filtered(lambda m: m.type == 'cash')
        if len(methods) != 1 or not session.bank_statement_id:
            return {'supported': False, 'code': 'ambiguous_cash_source'}
        if session.order_ids.filtered(lambda o: o.state == 'draft'):
            return {'supported': False, 'code': 'draft_orders'}
        counts = payment_method_closing if isinstance(payment_method_closing, dict) else {}
        keys = [key for key in (methods.id, str(methods.id)) if key in counts]
        if not keys:
            return {'supported': False, 'code': 'count_unavailable', 'count_available': False}
        values = [counts[key] for key in keys]
        if any(isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or v < 0 for v in values):
            return {'supported': False, 'code': 'invalid_count'}
        if len(keys) == 2 and session.currency_id.compare_amounts(values[0], values[1]):
            return {'supported': False, 'code': 'ambiguous_count'}
        native = session.get_closing_control_data()['default_cash_details']
        currency = session.currency_id
        # Native opening differences hit profit/loss; operator movements hit
        # suspense. Reject other accounting entries instead of calling them cash-in.
        # Narrow sudo read after company/store/role authorization, never a new ACL.
        journal = methods.sudo().journal_id
        if (journal.company_id != session.company_id or
                (journal.currency_id or journal.company_id.currency_id) != session.currency_id):
            return {'supported': False, 'code': 'incompatible_cash_currency'}
        lines = session.sudo().bank_statement_line_ids
        if session.sudo().sale_move_ids or session.sudo().refund_move_ids or session.sudo().correction_move_ids:
            return {'supported': False, 'code': 'accounting_already_started'}
        if journal.suspense_account_id in (journal.profit_account_id | journal.loss_account_id):
            return {'supported': False, 'code': 'ambiguous_movement_accounts'}
        opening = session.opening_balance
        cash_in = cash_out = 0.0
        opening_adjustments = []
        for line in lines:
            if line.pos_session_id != session.sudo() or line.company_id != session.company_id or line.foreign_currency_id:
                return {'supported': False, 'code': 'ambiguous_statement_line'}
            counterpart = line.move_id.line_ids.account_id - journal.default_account_id
            if counterpart == journal.suspense_account_id:
                if line.amount > 0:
                    cash_in += line.amount
                else:
                    cash_out -= line.amount
            elif len(counterpart) == 1 and counterpart in (journal.profit_account_id | journal.loss_account_id):
                opening += line.amount
                opening_adjustments.append(line.id)
            else:
                return {'supported': False, 'code': 'unsupported_statement_counterpart'}
        expected = native['amount']
        if currency.compare_amounts(opening + native['payment_amount'] + cash_in - cash_out, expected):
            return {'supported': False, 'code': 'unreconciled_components'}
        orders = session._get_order_for_session_closing()
        identity = self._attribution_data(session, orders)
        operators, employee_ids, attribution = identity['operators'], identity['employees'], identity['attribution']
        return dict(supported=True, opening=currency.round(opening),
                    net_cash_payments=currency.round(native['payment_amount']),
                    cash_in=currency.round(cash_in), cash_out=currency.round(cash_out),
                    expected=currency.round(expected), actual=currency.round(values[0]),
                    count_available=True, attribution=attribution,
                    source=dict(session=session.id, config=session.config_id.id, company=session.company_id.id,
                                currency=session.currency_id.id, lifecycle_state=session.state,
                                started_at=str(session.start_at), statement=session.bank_statement_id.id,
                                cash_method=methods.id, opening_adjustments=opening_adjustments, orders=sorted(orders.ids),
                                payments=[dict(id=p.id, order=p.pos_order_id.id, method=p.payment_method_id.id, amount=p.amount) for p in orders.payment_ids.sorted('id')],
                                operators=sorted(operators), employees=sorted(employee_ids),
                                **({'custody': identity['custody']} if identity.get('custody') else {}),
                                moves=[{key: move[key] for key in ('id', 'amount', 'date') if key in move} for move in native['moves']]),
                    provenance='Native get_closing_control_data before accounting; explicit native closing payload count')

    @api.model
    def _capture(self, session, payment_method_closing=None, _data=None):
        try:
            with self.env.cr.savepoint():
                return self._capture_locked(session, payment_method_closing, _data=_data)
        except UniqueViolation as error:
            if error.diag.constraint_name in (
                    'gt_pos_cash_variance_session_unique',
                    'gt_pos_cash_variance_snapshot_revision_unique',
                    'gt_pos_cash_variance_snapshot_fingerprint_unique'):
                # A repeatable-read transaction may predate the winning capture.
                # Odoo's outer request retry obtains a fresh snapshot. Returning
                # success or searching again in this old snapshot would be wrong.
                raise ConcurrencyError('Concurrent cash capture requires a transaction retry.') from error
            raise

    @api.model
    def _capture_locked(self, session, payment_method_closing=None, _data=None):
        """Controlled server-only service. Never accepts financial snapshot values.

        A session lock serializes review/revision creation. SQL constraints remain
        authoritative. No exception is swallowed and no transaction is committed.
        Caller must serialize native closing inputs (the live hook is Phase 2).
        """
        self._authorize_capture(session)
        self.env.flush_all()
        self.env.cr.execute('SELECT id FROM pos_session WHERE id = %s FOR UPDATE', [session.id])
        self.env.cr.execute('SELECT id FROM pos_config WHERE id = %s FOR UPDATE', [session.config_id.id])
        self.env.cr.execute('SELECT id FROM pos_order WHERE session_id = %s ORDER BY id FOR UPDATE', [session.id])
        self.env.cr.execute('SELECT id FROM pos_payment WHERE session_id = %s ORDER BY id FOR UPDATE', [session.id])
        if session.bank_statement_id:
            self.env.cr.execute('SELECT id FROM account_bank_statement WHERE id = %s FOR UPDATE', [session.bank_statement_id.id])
            self.env.cr.execute('SELECT id FROM account_bank_statement_line WHERE statement_id = %s ORDER BY id FOR UPDATE', [session.bank_statement_id.id])
        # Flush and invalidate source caches while retaining the original access environment.
        self.env['pos.order'].invalidate_model()
        self.env['pos.payment'].invalidate_model()
        self.env['account.bank.statement'].invalidate_model()
        self.env['account.bank.statement.line'].invalidate_model()
        session.invalidate_recordset()
        session.config_id.invalidate_recordset()
        data = _data if _data is not None else self._source_data(session, payment_method_closing)
        if not data['supported']:
            return data
        # Caller defaults must never supply case ownership or historical metadata.
        service = self.sudo().with_context({})
        review = service.search([('session_id', '=', session.id)], limit=1)
        if review:
            self.env.cr.execute('SELECT id FROM gt_pos_cash_variance WHERE id = %s FOR UPDATE', [review.id])
            review.invalidate_recordset()
        tolerance = review.snapshot_id.tolerance if review else data.get('tolerance', session.config_id.variance_tolerance)
        calculation = self._classify(session.currency_id, data['expected'], data['actual'], tolerance)
        financial = {k: data[k] for k in ('opening', 'net_cash_payments', 'cash_in', 'cash_out', 'expected', 'actual', 'count_available')}
        financial.update(tolerance=tolerance, variance=calculation['variance'], absolute_variance=calculation['absolute_variance'])
        attribution_values = dict(attribution=data['attribution'], participant_employee_ids=data['source']['employees'],
            attribution_source='Native order operators and optional POS employee login history; no exclusive custody ledger',
            attribution_evidence=('Multiple native operators participated in one drawer; no individual allocation.' if data['attribution'] == 'shared' else 'Exclusive drawer custody cannot be established from native order operators, opening user or closing user.'))
        custody = data['source'].get('custody', {})
        review_identity = dict(cashier_user_id=False, responsible_user_id=False, cashier_identity=False)
        if custody and not custody.get('verified'):
            attribution_values.update(attribution_source='Recorded custody statements were incomplete, interrupted or inconsistent with native closing evidence',
                attribution_evidence='Exclusive individual custody could not be verified. Native shared/unknown participation is retained; no individual financial allocation.')
        if custody.get('verified') and data['attribution'] == 'single':
            attribution_values.update(attribution_source='Independent opening/closing custody witnesses and named-cashier acceptance; native source consistency verified',
                attribution_evidence='Documented exclusive drawer custody. Authenticated operational attestations and immutable supporting documents; no liability or hardware guarantee.')
            review_identity = dict(cashier_user_id=custody['custodian'], responsible_user_id=custody['custodian'], cashier_identity=custody['cashier_label'])
        fingerprint = hashlib.sha256(json.dumps(dict(financial, source=data['source'], attribution=data['attribution']), sort_keys=True, default=str).encode()).hexdigest()
        if review:
            existing = review.snapshot_ids.filtered(lambda snap: snap.fingerprint == fingerprint)
            if existing:
                return dict(supported=True, review=review, snapshot=existing, created=False)
            if review.finalized:
                session._variance_write({'variance_capture_status': 'issue',
                                         'variance_capture_issue': 'finalized_source_integrity_exception'})
                return dict(supported=False, code='finalized_source_integrity_exception')
        with self.env.cr.savepoint():
            if not review:
                review = super(Review, service).create(dict(
                    name=self.env.ref(PREFIX + 'sequence_review').sudo().next_by_id(),
                    session_id=session.id, config_id=session.config_id.id, company_id=session.company_id.id, currency_id=session.currency_id.id,
                    closing_at=fields.Datetime.now(), **attribution_values, **review_identity,
                    **{k: calculation[k] for k in ('state', 'classification', 'direction')}))
            snapshots = self.env['gt.pos.cash.variance.snapshot'].sudo().with_context({})
            snapshot = super(Snapshot, snapshots).create(dict(financial, **attribution_values,
                review_id=review.id, revision=max(review.snapshot_ids.mapped('revision'), default=0) + 1,
                session_id=session.id, company_id=session.company_id.id, currency_id=session.currency_id.id,
                captured_at=data['source'].get('captured_at') or fields.Datetime.now(),
                captured_by_id=data['source'].get('closing_user') or self.env.uid,
                provenance=json.dumps(dict(adapter=data['provenance'], source=data['source']), default=str, sort_keys=True),
                fingerprint=fingerprint))
            super(Review, review).write(dict(snapshot_id=snapshot.id, **attribution_values, **review_identity,
                **{k: calculation[k] for k in ('state', 'classification', 'direction')}))
        return dict(supported=True, review=review, snapshot=snapshot, created=True)

    @api.constrains('session_id', 'config_id', 'company_id', 'currency_id', 'snapshot_id', 'reason_id', 'reviewer_id', 'responsible_user_id', 'cashier_user_id')
    def _check_relations(self):
        for rec in self:
            if rec.session_id.config_id != rec.config_id or rec.config_id.company_id != rec.company_id or rec.session_id.currency_id != rec.currency_id:
                raise ValidationError('Review source, store, company and currency must agree.')
            if rec.snapshot_id and rec.snapshot_id.review_id != rec:
                raise ValidationError('Current snapshot must belong to this review.')
            for user in rec.reviewer_id | rec.responsible_user_id | rec.cashier_user_id:
                if rec.company_id not in user.company_ids:
                    raise ValidationError('User must belong to review company.')


class Snapshot(models.Model):
    _name = 'gt.pos.cash.variance.snapshot'
    _description = 'Immutable cash evidence'
    _check_company_auto = True
    _revision_unique = models.Constraint('unique(review_id, revision)', 'Revision already exists.')
    _fingerprint_unique = models.Constraint('unique(review_id, fingerprint)', 'Equivalent evidence already exists.')
    review_id = fields.Many2one('gt.pos.cash.variance', required=True, ondelete='restrict', check_company=True)
    revision = fields.Integer(required=True)
    session_id = fields.Many2one('pos.session', required=True, ondelete='restrict', check_company=True)
    company_id = fields.Many2one('res.company', required=True, ondelete='restrict')
    currency_id = fields.Many2one('res.currency', required=True, ondelete='restrict')
    opening = fields.Monetary(required=True)
    net_cash_payments = fields.Monetary(required=True)
    cash_in = fields.Monetary(required=True)
    cash_out = fields.Monetary(required=True)
    expected = fields.Monetary(required=True)
    actual = fields.Monetary(required=True)
    count_available = fields.Boolean(required=True)
    variance = fields.Monetary(required=True)
    absolute_variance = fields.Monetary(required=True)
    tolerance = fields.Monetary(required=True)
    captured_at = fields.Datetime(required=True)
    captured_by_id = fields.Many2one('res.users', required=True, ondelete='restrict')
    provenance = fields.Text(required=True)
    fingerprint = fields.Char(required=True, index=True)
    attribution = fields.Selection([('single', 'Verified single cashier'), ('shared', 'Shared cash drawer'), ('unknown', 'Unknown attribution')], readonly=True)
    participant_employee_ids = fields.Json(readonly=True)
    attribution_source = fields.Char(readonly=True)
    attribution_evidence = fields.Text(readonly=True)

    @api.model_create_multi
    def create(self, vals_list):
        raise AccessError('Snapshots require the private native capture service.')

    def write(self, vals):
        raise AccessError('Snapshots are immutable.')

    def unlink(self):
        raise AccessError('Snapshots cannot be deleted.')

    def copy(self, default=None):
        raise AccessError('Snapshots cannot be duplicated.')

    @api.constrains('review_id', 'session_id', 'company_id', 'currency_id', 'revision', 'count_available')
    def _check_source_relations(self):
        for rec in self:
            if (rec.review_id.session_id != rec.session_id or rec.session_id.company_id != rec.company_id
                    or rec.review_id.currency_id != rec.currency_id or rec.session_id.currency_id != rec.currency_id
                    or rec.revision < 1 or not rec.count_available):
                raise ValidationError('Snapshot requires consistent source, currency, company and an explicit count.')


class PosSession(models.Model):
    _inherit = 'pos.session'

    def write(self, vals):
        if set(vals) & {'config_id', 'currency_id'}:
            self.check_access('write')
            if self.env['gt.pos.cash.variance'].sudo().search_count([('session_id', 'in', self.ids)]):
                raise ValidationError('A captured session cannot be reassigned to another store or currency.')
        return super().write(vals)
