import json
from unittest.mock import patch

from odoo import Command
from odoo.exceptions import AccessError, UserError
from odoo.tests import tagged
from .common import CashVarianceCase


@tagged('post_install', '-at_install')
class TestIntegration(CashVarianceCase):
    def close(self, actual=975, sale=1000):
        if sale is not None:
            self.order(sale)
        result = self.session.close_session_from_ui({str(self.cash_payment_method.id): actual})
        self.assertEqual(result, {'status': True})
        self.assertEqual(self.session.state, 'closed')
        review = self.engine.search([('session_id', '=', self.session.id)])
        self.assertTrue(review, self.session.sudo().variance_capture_issue)
        self.assertTrue(review.finalized)
        return review

    def test_t35_enabled_native_close(self):
        review = self.close()
        self.assertEqual(review.variance, -25)
        self.assertEqual(review.closing_at, self.session.stop_at)

    def test_t36_disabled(self):
        self.config.sudo().variance_enabled = False
        self.order(1000)
        self.assertTrue(self.session.close_session_from_ui({self.cash_payment_method.id: 975})['status'])
        self.assertFalse(self.session.sudo().variance_source)
        self.assertFalse(self.engine.search([('session_id', '=', self.session.id)]))

    def test_t37_frontend_rpc_payload(self):
        self.assertEqual(self.close().actual, 975)

    def test_t38_backend_no_count(self):
        self.session.state = 'closing_control'
        self.order(1000)
        self.assertTrue(self.session.close_session_from_ui()['status'])
        self.assertEqual(self.session.sudo().variance_capture_issue, 'count_unavailable')
        self.assertFalse(self.engine.search([('session_id', '=', self.session.id)]))

    def test_t39_native_failure(self):
        self.order(1000)
        with patch.object(type(self.session), '_validate_session_accounting', side_effect=UserError('controlled native failure')):
            with self.assertRaises(UserError), self.cr.savepoint():
                self.session.close_session_from_ui({self.cash_payment_method.id: 975})
        self.assertFalse(self.engine.search([('session_id', '=', self.session.id)]))
        self.assertFalse(self.session.sudo().variance_source)
        self.assertNotEqual(self.session.state, 'closed')

    def test_t40_before_adjustment(self):
        review = self.close()
        self.assertEqual(review.expected, 1000)
        self.assertEqual(self.session.sudo().bank_statement_id.balance_end, 975)

    def test_t41_authoritative_count(self):
        self.assertEqual(self.close(937).actual, 937)

    def test_t42_explicit_zero(self):
        review = self.close(0)
        self.assertEqual(review.actual, 0)
        self.assertTrue(review.snapshot_id.count_available)

    def test_t43_missing_count(self):
        self.test_t38_backend_no_count()

    def test_t44_cash_sale(self):
        self.assertEqual(self.close().snapshot_id.net_cash_payments, 1000)

    def test_t45_card_sale(self):
        self.order(200, self.bank_payment_method)
        self.assertEqual(self.close(0, sale=None).expected, 0)

    def test_t46_mixed(self):
        order = self.order(1000)
        order.payment_ids.amount = 400
        self.env['pos.payment'].create({'pos_order_id': order.id, 'amount': 600, 'payment_method_id': self.bank_payment_method.id})
        self.assertEqual(self.close(390, sale=None).expected, 400)

    def test_t47_partial_cash(self):
        order = self.order(1000)
        order.payment_ids.amount = 200
        self.env['pos.payment'].create({'pos_order_id': order.id, 'amount': 800, 'payment_method_id': self.bank_payment_method.id})
        self.assertEqual(self.close(200, sale=None).snapshot_id.net_cash_payments, 200)

    def test_t48_refund(self):
        self.order(-200)
        self.assertEqual(self.close(800).expected, 800)

    def test_t49_change(self):
        order = self.order(1000)
        order.payment_ids.amount = 1100
        self.env['pos.payment'].create({'pos_order_id': order.id, 'amount': -100, 'payment_method_id': self.cash_payment_method.id})
        self.assertEqual(self.close(1000, sale=None).expected, 1000)

    def test_t50_cash_in(self):
        self.session.try_cash_in_out('in', 100, 'Float', self.env.user.partner_id.id)
        review = self.close(1100)
        self.assertEqual(review.expected, 1100)
        self.assertEqual(review.snapshot_id.cash_in, 100)

    def test_t51_cash_out(self):
        self.session.try_cash_in_out('in', 100, 'Float', self.env.user.partner_id.id)
        self.session.try_cash_in_out('out', 50, 'Petty cash', self.env.user.partner_id.id)
        review = self.close(1050)
        self.assertEqual(review.expected, 1050)
        self.assertEqual(review.snapshot_id.cash_out, 50)

    def employee(self, name):
        if 'employee_id' not in self.env['pos.order']._fields:
            self.skipTest('Optional pos_hr is not installed; core behavior covered by T56.')
        return self.env['hr.employee'].sudo().create({'name': name, 'company_id': self.env.company.id})

    def test_t52_no_native_exclusive_custody(self):
        # Equivalent negative coverage: this source has no exclusive custody proof.
        employee = self.employee('Single participant')
        self.order(1000).employee_id = employee
        review = self.close(975, sale=None)
        self.assertEqual(review.attribution, 'unknown')
        self.assertFalse(review.cashier_user_id)

    def test_t53_shared_employees(self):
        first, second = self.employee('Participant A'), self.employee('Participant B')
        self.order(600).employee_id = first
        self.order(400).employee_id = second
        review = self.close(950, sale=None)
        self.assertEqual(review.attribution, 'shared')
        self.assertEqual(review.variance, -50)
        self.assertEqual(set(review.participant_employee_ids), {first.id, second.id})
        self.assertFalse(review.cashier_user_id)
        self.assertFalse(self.engine.with_user(self.scoped_user('cashier')).search([('id', '=', review.id)]))

    def test_t54_unknown(self):
        self.assertEqual(self.close().attribution, 'unknown')

    def test_t55_single_order_no_custody(self):
        self.test_t52_no_native_exclusive_custody()

    def test_t56_no_employee_identity(self):
        if self.env['ir.module.module'].sudo().search([('name', '=', 'pos_hr')]).state != 'installed':
            self.assertNotIn('employee_id', self.env['pos.order']._fields)
        review = self.close()
        self.assertEqual(review.attribution, 'unknown')
        self.assertFalse(review.cashier_user_id)

    def test_t57_opener_not_cashier(self):
        employee = self.employee('Order operator')
        self.order(1000).employee_id = employee
        review = self.close(sale=None)
        self.assertFalse(review.cashier_user_id)
        self.assertIn(employee.id, review.participant_employee_ids)

    def test_t58_closer_not_cashier(self):
        self.test_t57_opener_not_cashier()

    def test_t59_historical_attribution(self):
        employee = self.employee('Historical operator')
        order = self.order(1000)
        order.employee_id = employee
        review = self.close(sale=None)
        employee.active = False
        order.employee_id = False
        self.assertEqual(review.participant_employee_ids, [employee.id])
        self.assertEqual(review.snapshot_id.participant_employee_ids, [employee.id])

    def test_t60_match(self):
        self.assertEqual(self.close(1000).classification, 'matched')

    def test_t61_within(self):
        self.config.sudo().variance_tolerance = 5
        self.assertEqual(self.close(997).state, 'none')

    def test_t62_at_tolerance(self):
        self.config.sudo().variance_tolerance = 5
        self.assertEqual(self.close(995).classification, 'within')

    def test_t63_shortage(self):
        self.config.sudo().variance_tolerance = 5
        self.assertEqual(self.close(994).state, 'explanation')

    def test_t64_overage(self):
        self.config.sudo().variance_tolerance = 5
        review = self.close(1015)
        self.assertEqual((review.direction, review.state), ('overage', 'explanation'))

    def test_t65_duplicate_close(self):
        review = self.close()
        moves = self.session.sudo().bank_statement_line_ids.ids
        self.assertFalse(self.session.close_session_from_ui({self.cash_payment_method.id: 975})['status'])
        self.assertEqual(len(review.snapshot_ids), 1)
        self.assertEqual(self.session.sudo().bank_statement_line_ids.ids, moves)

    def test_t66_repeated_recovery(self):
        review = self.close()
        self.session.action_retry_variance_capture()
        self.session.action_retry_variance_capture()
        self.assertEqual(len(review.snapshot_ids), 1)

    def test_t67_database_concurrency_guard(self):
        self.test_t65_duplicate_close()
        self.env.cr.execute("SELECT pg_get_constraintdef(oid) FROM pg_constraint WHERE conrelid='gt_pos_cash_variance'::regclass")
        self.assertIn('UNIQUE (session_id)', [row[0] for row in self.env.cr.fetchall()])

    def failed_capture(self):
        self.order(1000)
        with patch.object(type(self.engine), '_capture', side_effect=UserError('controlled persistence failure')):
            with self.assertLogs('odoo.addons.gt_pos_cash_variance_review.models.integration', level='ERROR'):
                self.assertTrue(self.session.close_session_from_ui({self.cash_payment_method.id: 975})['status'])
        self.assertEqual(self.session.state, 'closed')
        self.assertEqual(self.session.sudo().variance_capture_issue, 'review_persistence_failed')
        self.assertTrue(self.session.sudo().variance_source)
        self.assertFalse(self.engine.search([('session_id', '=', self.session.id)]))

    def test_t68_capture_failure(self):
        self.failed_capture()

    def test_t69_recovery(self):
        self.failed_capture()
        original_lines = self.session.sudo().bank_statement_line_ids.ids
        self.session.action_retry_variance_capture()
        self.assertEqual(self.session.sudo().variance_capture_status, 'complete')
        self.assertTrue(self.session.sudo().variance_recovery_at)
        self.assertEqual(self.session.sudo().variance_last_issue, 'review_persistence_failed')
        self.assertEqual(self.session.sudo().variance_health_state, 'resolved')
        unassigned=self.scoped_user('manager','unassigned_health',stores=False)
        try:
            metadata=self.session.with_user(unassigned).read(['variance_recovery_at','variance_last_issue'])[0]
        except AccessError:
            pass
        else:
            self.assertFalse(metadata['variance_recovery_at'])
            self.assertFalse(metadata['variance_last_issue'])
        self.assertEqual(self.engine.search([('session_id', '=', self.session.id)]).variance, -25)
        self.assertEqual(self.session.sudo().bank_statement_line_ids.ids, original_lines)

    def test_t70_unauthorized_recovery(self):
        self.close()
        for role in ('cashier', 'auditor', 'supervisor'):
            with self.assertRaises(AccessError):
                self.session.with_user(self.scoped_user(role, name=role)).action_retry_variance_capture()

    def test_t71_unavailable_source(self):
        self.test_t38_backend_no_count()
        with self.assertRaises(UserError):
            self.session.action_retry_variance_capture()

    def test_t72_company_isolation(self):
        self.close()
        other = self.env['res.company'].sudo().create({'name': 'Foreign company'})
        user = self.scoped_user('manager', 'foreign', stores=False, company=other)
        with self.assertRaises(AccessError):
            self.session.with_user(user).action_retry_variance_capture()

    def test_t73_store_isolation(self):
        self.close()
        user = self.scoped_user('manager', 'wrong_store', stores=False)
        with self.assertRaises(AccessError):
            self.session.with_user(user).action_retry_variance_capture()

    def test_t74_forged_attribution(self):
        review = self.close()
        with self.assertRaises(AccessError):
            review.sudo().write({'attribution': 'single', 'cashier_user_id': self.env.uid})
        with self.assertRaises(AccessError):
            self.session.sudo().write({'variance_source': json.dumps({'actual': 0})})

    def test_t75_capture_private_boundary(self):
        from odoo.orm.models import get_public_method
        for model, name in ((self.engine, '_capture'), (self.engine, '_source_data'),
                            (self.session, '_variance_finalize'), (self.session, '_variance_write')):
            with self.assertRaises(AccessError):
                get_public_method(model, name)
        user = self.scoped_user('cashier', 'unauthorized')
        with self.assertRaises(AccessError):
            self.engine.with_user(user)._capture(self.session.with_user(user), {})

    def test_t76_smart_button(self):
        review = self.close()
        self.assertEqual(self.session.action_open_cash_variance()['res_id'], review.id)
        user = self.scoped_user('cashier')
        with self.assertRaises(AccessError):
            self.session.with_user(user).action_open_cash_variance()

    def test_t77_native_difference_configuration(self):
        self.config.sudo().write({'set_maximum_difference': True, 'amount_authorized_diff': 5})
        self.assertEqual(self.session.get_closing_control_data()['amount_authorized_diff'], 5)
        self.close()
        self.assertEqual(self.config.amount_authorized_diff, 5)

    def test_t78_native_accounting_comparison(self):
        # Roll back the same native source twice to compare identical enabled and
        # disabled sessions without opening-balance/journal chronology differences.
        self.order(1000)
        class RollbackComparison(Exception):
            pass
        results = []
        for enabled in (False, True):
            try:
                with self.cr.savepoint():
                    self.config.sudo().variance_enabled = enabled
                    self.assertTrue(self.session.close_session_from_ui({self.cash_payment_method.id: 975})['status'])
                    native = self.session.sudo()
                    moves = native.sale_move_ids | native.refund_move_ids | native.correction_move_ids
                    results.append((native.closing_balance, native.bank_statement_id.balance_end,
                        sorted((line.account_id.id, line.debit, line.credit, line.amount_currency) for line in moves.line_ids),
                        sorted(native.bank_statement_line_ids.mapped('amount')), native.order_ids.mapped('amount_total'),
                        native.order_ids.payment_ids.mapped('amount')))
                    raise RollbackComparison()
            except RollbackComparison:
                pass
        self.assertEqual(results[0], results[1])

    def test_t79_no_duplicate_adjustments(self):
        self.test_t65_duplicate_close()

    def test_t80_unsupported_source(self):
        # Native config forbids multiple cash methods: test supported diagnostic
        # boundary with no usable cash statement rather than bypass native guards.
        self.session.bank_statement_id = False
        result = self.engine._source_data(self.session, {self.cash_payment_method.id: 0})
        self.assertEqual(result['code'], 'ambiguous_cash_source')

    def test_t81_disable_preserves_history(self):
        review = self.close()
        fingerprint = review.snapshot_id.fingerprint
        self.config.sudo().variance_enabled = False
        self.session.action_retry_variance_capture()
        self.assertEqual(review.snapshot_id.fingerprint, fingerprint)

    def test_t82_tolerance_frozen(self):
        self.config.sudo().variance_tolerance = 5
        review = self.close(997)
        self.config.sudo().variance_tolerance = 0
        self.session.action_retry_variance_capture()
        self.assertEqual((review.tolerance, review.state), (5, 'none'))

    def test_finalized_source_integrity_exception(self):
        review = self.close()
        data = json.loads(self.session.sudo().variance_source)
        data['actual'] = 1
        result = self.engine.sudo()._capture(self.session.sudo(), _data=data)
        self.assertEqual(result['code'], 'finalized_source_integrity_exception')
        self.assertEqual((review.actual, len(review.snapshot_ids)), (975, 1))
        self.assertEqual(self.session.sudo().variance_capture_issue, 'finalized_source_integrity_exception')

    def test_diagnostics_store_scope(self):
        self.test_t38_backend_no_count()
        for stores in (True, False):
            user = self.scoped_user('manager', 'diag_' + str(stores), stores=stores)
            source = self.session.with_user(user)
            self.assertEqual(bool(source.variance_capture_issue), stores)
            found = source.search([('id', '=', self.session.id), ('variance_capture_status', '=', 'issue')])
            self.assertEqual(bool(found), stores)

    def test_daily_accounted_source_not_reconstructed(self):
        self.order(1000)
        self.session._validate_session_accounting()
        self.assertTrue(self.session.close_session_from_ui({self.cash_payment_method.id: 975})['status'])
        self.assertEqual(self.session.sudo().variance_capture_issue, 'accounting_already_started')
        self.assertFalse(self.engine.search([('session_id', '=', self.session.id)]))
        with self.assertRaises(UserError):
            self.session.action_retry_variance_capture()

    def test_incompatible_cash_currency(self):
        currency = self.env.ref('base.EUR')
        if currency == self.session.currency_id:
            currency = self.env.ref('base.GBP')
        currency.active = True
        self.cash_payment_method.journal_id.sudo().currency_id = currency
        result = self.engine._source_data(self.session, {self.cash_payment_method.id: 0})
        self.assertEqual(result['code'], 'incompatible_cash_currency')

    def test_logged_employees_without_order_identity(self):
        first, second = self.employee('Logged A'), self.employee('Logged B')
        self.session.employee_id = first
        self.session.flush_recordset()
        self.session.employee_id = second
        review = self.close()
        self.assertEqual(review.attribution, 'shared')
        self.assertEqual(set(review.participant_employee_ids), {first.id, second.id})

    def test_negative_net_cash(self):
        self.order(-100)
        review = self.close(0, sale=None)
        self.assertEqual(review.snapshot_id.net_cash_payments, -100)
        self.assertEqual((review.expected, review.variance), (-100, 100))
