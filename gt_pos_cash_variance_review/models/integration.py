"""Native closing adapter. No accounting overrides and no client capture endpoint."""
import json
import logging

from odoo import api, fields, models
from odoo.exceptions import AccessError, ConcurrencyError, UserError
from psycopg2 import OperationalError

from .foundation import PREFIX, Review

_logger = logging.getLogger(__name__)
READERS = ','.join(PREFIX + 'group_' + role for role in ('manager', 'supervisor', 'auditor'))
PROTECTED = {'variance_source', 'variance_capture_status', 'variance_capture_issue',
             'variance_status_receipt', 'variance_issue_receipt', 'variance_recovery_at', 'variance_last_issue',
             'variance_recovery_receipt_at', 'variance_last_issue_receipt', 'variance_health_state', 'variance_recovery_available'}


class Session(models.Model):
    _inherit = 'pos.session'

    # Recovery evidence never has a public write path, including sudo/import.
    variance_source = fields.Text(readonly=True, copy=False, groups='base.group_no_one')
    variance_status_receipt = fields.Selection([('complete', 'Captured'), ('issue', 'Capture Issue')], readonly=True, copy=False, groups='base.group_no_one')
    variance_issue_receipt = fields.Char(readonly=True, copy=False, groups='base.group_no_one')
    variance_recovery_receipt_at = fields.Datetime(readonly=True, copy=False, groups='base.group_no_one')
    variance_last_issue_receipt = fields.Char(readonly=True, copy=False, groups='base.group_no_one')
    variance_recovery_at = fields.Datetime(string='Latest Committed Recovery Attempt', compute='_compute_variance_issue', search='_search_variance_recovery', groups=READERS,
        help='Successful committed recovery only. Failed requests roll back; consult authorized server logs for unsuccessful attempts.')
    variance_last_issue = fields.Char(string='Last Recorded Capture Diagnostic', compute='_compute_variance_issue', groups=READERS,
        help='Preserved diagnostic category after successful recovery. Older resolved captures without this evidence remain unavailable.')
    variance_recovery_available = fields.Boolean(compute='_compute_variance_issue', groups=READERS)
    variance_health_state = fields.Selection([('captured','Captured'),('resolved','Resolved diagnostic'),
        ('missing','Missing reliable count'),('pending','Pending recovery'),('failed','Source capture failed'),
        ('unsupported','Unsupported or unreliable source')], string='Capture / Recovery Status', compute='_compute_variance_issue', groups=READERS)
    variance_capture_status = fields.Selection([
        ('complete', 'Captured'), ('issue', 'Capture Issue')], compute='_compute_variance_issue', search='_search_variance_issue', groups=READERS)
    variance_capture_issue = fields.Char(compute='_compute_variance_issue', search='_search_variance_issue_code', groups=READERS)
    variance_review_ids = fields.One2many('gt.pos.cash.variance', 'session_id', groups=READERS)

    @api.depends_context('uid', 'company', 'allowed_company_ids')
    def _compute_variance_issue(self):
        for session in self:
            allowed = self.env.su or (session.company_id in self.env.companies and self.env.user in session.config_id.variance_user_ids)
            receipt = session.sudo()
            status = receipt.variance_status_receipt if allowed else False
            code = receipt.variance_issue_receipt if allowed else False
            recovery = receipt.variance_recovery_receipt_at if allowed else False
            available = bool(receipt.variance_source) if allowed else False
            session.variance_capture_status = status
            session.variance_capture_issue = code
            session.variance_recovery_at = recovery
            session.variance_last_issue = receipt.variance_last_issue_receipt if allowed else False
            session.variance_recovery_available = available
            health = False
            if status == 'complete':
                health = 'resolved' if recovery else 'captured'
            elif status == 'issue':
                health = ('missing' if code in ('count_unavailable','invalid_count','ambiguous_count') else
                          'pending' if available else 'failed' if code == 'source_capture_failed' else 'unsupported')
            session.variance_health_state = health

    def _auto_init(self):
        result = super()._auto_init()
        # Preserve known Phase 4 development metadata while moving it behind
        # scoped computed projections. No amounts/history are reconstructed.
        self.env.cr.execute("SELECT column_name FROM information_schema.columns WHERE table_name='pos_session' AND column_name IN ('variance_recovery_at','variance_last_issue')")
        legacy = {row[0] for row in self.env.cr.fetchall()}
        if 'variance_recovery_at' in legacy:
            self.env.cr.execute('UPDATE pos_session SET variance_recovery_receipt_at=variance_recovery_at WHERE variance_recovery_receipt_at IS NULL AND variance_recovery_at IS NOT NULL')
        if 'variance_last_issue' in legacy:
            self.env.cr.execute('UPDATE pos_session SET variance_last_issue_receipt=variance_last_issue WHERE variance_last_issue_receipt IS NULL AND variance_last_issue IS NOT NULL')
        return result

    def _search_variance_issue(self, operator, value):
        # Search the private receipt only within the caller's explicit scope.
        # Returning IDs keeps the outer native session record rules effective.
        return self._search_variance_receipt('variance_status_receipt', operator, value)

    def _search_variance_issue_code(self, operator, value):
        return self._search_variance_receipt('variance_issue_receipt', operator, value)

    def _search_variance_recovery(self, operator, value):
        return self._search_variance_receipt('variance_recovery_receipt_at', operator, value)

    def _search_variance_receipt(self, field, operator, value):
        matches = self.sudo().search([(field, operator, value),
            ('config_id.variance_user_ids', 'in', [self.env.uid]), ('company_id', 'in', self.env.companies.ids)])
        return [('id', 'in', matches.ids)]

    @api.model_create_multi
    def create(self, vals_list):
        if (any(PROTECTED.intersection(vals) for vals in vals_list)
                or any('default_' + name in self.env.context for name in PROTECTED)):
            raise AccessError('Capture metadata is generated by native closing only.')
        return super().create(vals_list)

    def write(self, vals):
        if PROTECTED.intersection(vals):
            raise AccessError('Capture metadata cannot be edited.')
        if {'config_id', 'currency_id'}.intersection(vals):
            self.check_access('write')
            if any(session.sudo().variance_source for session in self):
                raise UserError('Sessions with preserved cash evidence cannot be reassigned.')
        return super().write(vals)

    def _variance_write(self, vals):
        vals = {({'variance_capture_status': 'variance_status_receipt', 'variance_capture_issue': 'variance_issue_receipt',
                  'variance_recovery_at': 'variance_recovery_receipt_at', 'variance_last_issue': 'variance_last_issue_receipt'}.get(key, key)): value for key, value in vals.items()}
        result = super(Session, self.sudo()).write(vals)
        self.invalidate_recordset(['variance_capture_status', 'variance_capture_issue', 'variance_recovery_at',
                                  'variance_last_issue', 'variance_health_state', 'variance_recovery_available'])
        return result

    def _variance_scope(self, manager=False):
        self.ensure_one()
        self.check_access('read')
        if self.company_id not in self.env.companies:
            raise AccessError('Active company access is required.')
        if manager:
            self.env['gt.pos.cash.variance']._authorize_capture(self)

    def _variance_finalize(self, data):
        result = self.env['gt.pos.cash.variance'].sudo()._capture(self.sudo(), _data=data)
        if not result['supported']:
            self._variance_write({'variance_capture_status': 'issue', 'variance_capture_issue': result['code']})
            return False
        review = result['review']
        super(Review, review).write({'finalized': True, 'closing_at': self.stop_at})
        self._variance_write({'variance_capture_status': 'complete', 'variance_capture_issue': False})
        return True

    def close_session_from_ui(self, payment_method_closing=None):
        self.ensure_one()
        counts = {} if payment_method_closing is None else payment_method_closing
        if not self.config_id.variance_enabled or self.state == 'closed':
            return super().close_session_from_ui(counts)
        self._variance_scope()
        # Serialize capture and native accounting in the same request transaction.
        # A native exception propagates and rolls back everything with that request.
        self.env.cr.execute('SELECT id FROM pos_session WHERE id = %s FOR UPDATE', [self.id])
        self.env.cr.execute('SELECT id FROM pos_config WHERE id = %s FOR UPDATE', [self.config_id.id])
        self.env.cr.execute('SELECT id FROM pos_order WHERE session_id = %s ORDER BY id FOR UPDATE', [self.id])
        self.env.cr.execute('SELECT id FROM pos_payment WHERE session_id = %s ORDER BY id FOR UPDATE', [self.id])
        if self.bank_statement_id:
            self.env.cr.execute('SELECT id FROM account_bank_statement WHERE id = %s FOR UPDATE', [self.bank_statement_id.id])
        self.invalidate_recordset()
        if self.state == 'closed':
            return super().close_session_from_ui(counts)
        data = None
        issue = 'source_capture_failed'
        try:
            with self.env.cr.savepoint():
                data = self.env['gt.pos.cash.variance'].sudo()._source_data(self.sudo(), counts)
                if data['supported']:
                    data['tolerance'] = self.config_id.variance_tolerance
                    data['source']['captured_at'] = str(fields.Datetime.now())
                    data['source']['closing_user'] = self.env.uid
                else:
                    issue = data['code']
        except (ConcurrencyError, OperationalError):
            raise
        except Exception:
            data = None
            _logger.exception('Cash variance source capture failed for POS session %s', self.id)
        result = super().close_session_from_ui(counts)
        if not result.get('status') or self.state != 'closed':
            return result
        # Durable recovery evidence is saved separately from review persistence.
        # Both are still inside the native request transaction; never commit here.
        self._variance_write({'variance_source': json.dumps(data, sort_keys=True, default=str) if data and data['supported'] else False,
                              'variance_capture_status': 'issue', 'variance_capture_issue': issue})
        if data and data['supported']:
            try:
                with self.env.cr.savepoint():
                    self._variance_finalize(data)
            except (ConcurrencyError, OperationalError):
                raise
            except Exception:
                _logger.exception('Cash variance persistence failed for POS session %s', self.id)
                self._variance_write({'variance_capture_status': 'issue', 'variance_capture_issue': 'review_persistence_failed'})
        if self.sudo().variance_status_receipt == 'issue':
            self._variance_write({'variance_last_issue': self.sudo().variance_issue_receipt})
        return result

    def action_retry_variance_capture(self):
        self._variance_scope(manager=True)
        if self.state != 'closed' or not self.sudo().variance_source:
            raise UserError('Original pre-accounting evidence is unavailable. Financial reconstruction is refused.')
        data = json.loads(self.sudo().variance_source)
        source = data['source']
        if (source['session'] != self.id or source['config'] != self.config_id.id or
                source['company'] != self.company_id.id or source['currency'] != self.currency_id.id or not data['supported']):
            raise UserError('Source evidence is incomplete.')
        # Eligibility is the protected capture receipt, never current feature settings
        # or an arbitrary historical closed session selected by the caller.
        with self.env.cr.savepoint():
            if self.sudo().variance_status_receipt == 'issue':
                self._variance_write({'variance_last_issue': self.sudo().variance_issue_receipt})
            if not self._variance_finalize(data):
                return False
            self._variance_write({'variance_recovery_at': fields.Datetime.now()})
        return self.action_open_cash_variance()

    def action_open_cash_variance(self):
        self.ensure_one()
        self.check_access('read')
        reviews = self.env['gt.pos.cash.variance'].search([('session_id', '=', self.id)], limit=1)
        if not reviews:
            raise AccessError('No accessible cash variance review for this session.')
        reviews.check_access('read')
        return {'type': 'ir.actions.act_window', 'name': 'Cash Variance',
                'res_model': reviews._name, 'res_id': reviews.id, 'view_mode': 'form', 'context': {}}
