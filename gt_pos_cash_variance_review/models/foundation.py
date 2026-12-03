import math
from odoo import api, fields, models
from odoo.exceptions import AccessError, ValidationError

PREFIX = 'gt_pos_cash_variance_review.'

class Config(models.Model):
    _inherit = 'pos.config'
    variance_enabled = fields.Boolean(string='Enable Cash Variance Review', default=False)
    variance_tolerance = fields.Monetary(string='Allowed Cash Variance', currency_field='currency_id')
    variance_user_ids = fields.Many2many('res.users', string='Authorized variance users', copy=False)

    def _check_variance_config(self, vals):
        if set(vals) & {'variance_enabled', 'variance_tolerance', 'variance_user_ids'}:
            if not self.env.su and not self.env.user.has_group(PREFIX + 'group_config'):
                raise AccessError('Variance configuration administrator required.')

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            self._check_variance_config(vals)
        return super().create(vals_list)

    def write(self, vals):
        self._check_variance_config(vals)
        return super().write(vals)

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

    def unlink(self):
        if self.env['gt.pos.cash.variance'].sudo().search_count([('reason_id', 'in', self.ids)]):
            raise ValidationError('Archive reasons referenced by reviews.')
        return super().unlink()

class Review(models.Model):
    _name = 'gt.pos.cash.variance'
    _description = 'POS cash variance review'
    _order = 'id desc'
    _check_company_auto = True
    _session_unique = models.Constraint('unique(session_id)', 'Only one review per session.')
    name = fields.Char(required=True, readonly=True, copy=False)
    session_id = fields.Many2one('pos.session', required=True, ondelete='restrict', check_company=True)
    config_id = fields.Many2one('pos.config', related='session_id.config_id', store=True)
    company_id = fields.Many2one('res.company', related='config_id.company_id', store=True)
    currency_id = fields.Many2one('res.currency', related='config_id.currency_id')
    closing_at = fields.Datetime(readonly=True)
    responsible_user_id = fields.Many2one('res.users', readonly=True)
    cashier_user_id = fields.Many2one('res.users', readonly=True)
    attribution = fields.Selection([('single','Verified single cashier'),('shared','Shared cash drawer'),('unknown','Unknown attribution')], required=True, default='unknown')
    snapshot_id = fields.Many2one('gt.pos.cash.variance.snapshot', readonly=True, ondelete='restrict', copy=False)
    snapshot_ids = fields.One2many('gt.pos.cash.variance.snapshot','review_id')
    reason_id = fields.Many2one('gt.pos.cash.variance.reason', ondelete='restrict', check_company=True)
    explanation = fields.Text()
    reviewer_id = fields.Many2one('res.users')
    approved_by_id = fields.Many2one('res.users', readonly=True)
    approved_at = fields.Datetime(readonly=True)
    state = fields.Selection([('none','No Review Required'),('explanation','Pending Explanation'),('review','Pending Review'),('recount','Recount Requested'),('approved','Approved'),('rejected','Rejected')], readonly=True)
    classification = fields.Selection([('matched','Matched'),('within','Within tolerance'),('required','Review required')], readonly=True)
    direction = fields.Selection([('matched','Matched'),('shortage','Shortage'),('overage','Overage')], readonly=True)
    opening = fields.Monetary(related='snapshot_id.opening')
    expected = fields.Monetary(related='snapshot_id.expected')
    actual = fields.Monetary(related='snapshot_id.actual')
    variance = fields.Monetary(related='snapshot_id.variance')
    absolute_variance = fields.Monetary(related='snapshot_id.absolute_variance')
    tolerance = fields.Monetary(related='snapshot_id.tolerance')

    @api.model_create_multi
    def create(self, vals_list):
        raise AccessError('Reviews require the private capture service.')

    def write(self, vals):
        raise AccessError('Phase 1 reviews are immutable; workflow is not enabled.')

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
    def _source_data(self, session):
        session.ensure_one()
        session.check_access('read')
        if session.company_id not in self.env.companies or self.env.user not in session.config_id.variance_user_ids:
            raise AccessError('Company and explicit store authorization required.')
        if not self.env.user.has_group(PREFIX + 'group_manager'):
            raise AccessError('Variance manager required for capture.')
        if not session.config_id.variance_enabled:
            return {'supported': False, 'code': 'disabled'}
        if session.state == 'closed':
            return {'supported': False, 'code': 'post_adjustment_balances'}
        methods = session.payment_method_ids.filtered(lambda m: m.type == 'cash')
        if len(methods) != 1 or not session.bank_statement_id:
            return {'supported': False, 'code': 'ambiguous_cash_source'}
        native = session.get_closing_control_data()['default_cash_details']
        # Native count exists only in the closing RPC payload, not in persisted pre-close data.
        return {'supported': False, 'code': 'count_unavailable', 'expected': native['amount'],
                'opening': native['opening'], 'net_cash_payments': native['payment_amount'],
                'cash_in': sum(m['amount'] for m in native['moves'] if m['amount'] > 0),
                'cash_out': -sum(m['amount'] for m in native['moves'] if m['amount'] < 0),
                'count_available': False, 'provenance': 'pos.session.get_closing_control_data'}

    @api.model
    def _capture(self, session):
        # Serialize future append-only capture against the native session row.
        session.check_access('read')
        self.env.cr.execute('SELECT id FROM pos_session WHERE id = %s FOR UPDATE', [session.id])
        return self._source_data(session)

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

    @api.model_create_multi
    def create(self, vals_list):
        raise AccessError('Snapshot capture unavailable until verified count provenance is integrated.')

    def write(self, vals):
        raise AccessError('Snapshots are immutable.')

    def unlink(self):
        raise AccessError('Snapshots cannot be deleted.')

    def copy(self, default=None):
        raise AccessError('Snapshots cannot be duplicated.')
