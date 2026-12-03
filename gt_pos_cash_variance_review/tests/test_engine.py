from odoo import Command, fields
from odoo.tests import tagged
from odoo.exceptions import AccessError, ValidationError, UserError
from odoo.addons.point_of_sale.tests.common import CommonPosTest
from odoo.addons.gt_pos_cash_variance_review.models.foundation import Review, Snapshot

@tagged('post_install', '-at_install')
class TestEngine(CommonPosTest):
    def setUp(self):
        super().setUp()
        self.env.user.sudo().write({'group_ids': [Command.link(self.env.ref('gt_pos_cash_variance_review.group_manager').id)]})
        self.config = self.pos_config_usd
        self.config.sudo().write({'variance_enabled': True, 'variance_user_ids': [Command.link(self.env.uid)]})
        self.config.open_ui()
        self.session = self.config.current_session_id
        self.session.set_opening_control(0, '')
        self.engine = self.env['gt.pos.cash.variance']
        self.product = self.env['product.product'].create({'name': 'Cash fixture', 'list_price': 1, 'taxes_id': [Command.clear()]})

    def order(self, amount, method=None, user=None):
        order, _ = self.create_backend_pos_order({'pos_config': self.config,
            'order_data': {'user_id': (user or self.env.user).id},
            'line_data': [{'product_id': self.product.id, 'qty': 1 if amount >= 0 else -1, 'price_unit': abs(amount)}]})
        self.env['pos.payment'].create({'pos_order_id': order.id, 'amount': amount,
            'payment_method_id': (method or self.cash_payment_method).id})
        order.write({'state': 'paid'})
        return order

    def capture(self, actual=1000):
        return self.engine._capture(self.session, {str(self.cash_payment_method.id): actual})

    def sale_capture(self, actual=1000, tolerance=0):
        self.config.sudo().variance_tolerance = tolerance
        self.order(1000)
        result = self.capture(actual)
        self.assertTrue(result['supported'], result)
        return result['review'], result['snapshot']

    def scoped_user(self, role, name='scoped', stores=True, company=None):
        company = company or self.env.company
        user = self.env['res.users'].sudo().create({'name': name, 'login': name,
            'company_id': company.id, 'company_ids': [Command.set(company.ids)],
            'group_ids': [Command.set([self.env.ref('gt_pos_cash_variance_review.group_' + role).id])]})
        if stores:
            self.config.sudo().write({'variance_user_ids': [Command.link(user.id)]})
        return user

    def test_t05_exact_match(self):
        review, snapshot = self.sale_capture()
        self.assertEqual(review.classification, 'matched')
        self.assertEqual(snapshot.variance, 0)

    def test_t06_shortage(self):
        review, snapshot = self.sale_capture(990)
        self.assertEqual(review.direction, 'shortage')
        self.assertEqual(snapshot.variance, -10)

    def test_t07_overage(self):
        review, snapshot = self.sale_capture(1015)
        self.assertEqual(review.direction, 'overage')
        self.assertEqual(snapshot.variance, 15)

    def test_t08_within(self):
        review, _ = self.sale_capture(998, 5)
        self.assertEqual(review.classification, 'within')
        self.assertEqual(review.state, 'none')

    def test_t09_equal_tolerance(self):
        review, _ = self.sale_capture(995, 5)
        self.assertEqual(review.classification, 'within')

    def test_t10_above_tolerance(self):
        review, _ = self.sale_capture(994, 5)
        self.assertEqual(review.classification, 'required')
        self.assertEqual(review.state, 'explanation')

    def test_t11_currency_rounding(self):
        review, snap = self.sale_capture(1000.001)
        self.assertEqual(snap.actual, 1000)
        self.assertEqual(review.classification, 'matched')
        currency = self.env['res.currency'].create({'name': 'XVR', 'symbol': 'X', 'rounding': 0.05})
        self.assertEqual(self.engine._classify(currency, 1000, 1000.02, 0)['variance'], 0)
        self.assertEqual(self.engine._classify(currency, 1000, 1000.03, 0)['variance'], 0.05)

    def test_t12_refund(self):
        self.order(45000)
        self.order(-2000)
        snap = self.capture(43000)['snapshot']
        self.assertEqual(snap.net_cash_payments, 43000)
        self.assertEqual(snap.expected, 43000)

    def test_t13_cash_in(self):
        self.session.try_cash_in_out('in', 1000, 'Fixture', self.env.user.partner_id.id)
        snap = self.capture(1000)['snapshot']
        self.assertEqual(snap.cash_in, 1000)
        self.assertEqual(snap.expected, 1000)

    def test_t14_cash_out(self):
        self.session.try_cash_in_out('in', 5000, 'Fixture', self.env.user.partner_id.id)
        self.session.try_cash_in_out('out', 4000, 'Fixture', self.env.user.partner_id.id)
        snap = self.capture(1000)['snapshot']
        self.assertEqual(snap.cash_out, 4000)
        self.assertEqual(snap.expected, 1000)

    def test_t15_non_cash(self):
        self.order(1000)
        self.order(3000, self.bank_payment_method)
        self.assertEqual(self.capture()['snapshot'].expected, 1000)

    def test_t16_explicit_zero(self):
        _, snap = self.sale_capture(0)
        self.assertTrue(snap.count_available)
        self.assertEqual(snap.variance, -1000)

    def test_t17_missing_count(self):
        self.assertEqual(self.engine._capture(self.session, {})['code'], 'count_unavailable')
        self.assertFalse(self.engine.sudo().search([('session_id', '=', self.session.id)]))
        for value in [None, False, float('nan'), float('inf'), -1, '0']:
            self.assertEqual(self.capture(value)['code'], 'invalid_count')

    def test_t18_idempotent_review(self):
        review, _ = self.sale_capture()
        self.assertEqual(self.capture()['review'], review)
        self.assertEqual(self.engine.sudo().search_count([('session_id', '=', self.session.id)]), 1)

    def test_t19_database_constraints(self):
        review, snap = self.sale_capture()
        self.env.flush_all()
        self.env.cr.execute("SELECT pg_get_constraintdef(oid) FROM pg_constraint WHERE conrelid IN ('gt_pos_cash_variance'::regclass, 'gt_pos_cash_variance_snapshot'::regclass)")
        definitions = [row[0] for row in self.env.cr.fetchall()]
        for expected in ['UNIQUE (session_id)', 'UNIQUE (review_id, revision)', 'UNIQUE (review_id, fingerprint)']:
            self.assertIn(expected, definitions)
        from psycopg2 import IntegrityError
        with self.assertRaises(IntegrityError), self.cr.savepoint():
            self.env.cr.execute("INSERT INTO gt_pos_cash_variance (name, session_id, currency_id, config_id, company_id) VALUES ('Duplicate', %s, %s, %s, %s)", [self.session.id, self.session.currency_id.id, self.config.id, self.env.company.id])

    def test_t20_equivalent_snapshot(self):
        review, snap = self.sale_capture()
        again = self.capture()
        self.assertFalse(again['created'])
        self.assertEqual(again['snapshot'], snap)
        self.assertEqual(len(review.snapshot_ids), 1)
        revision = self.capture(999)['snapshot']
        self.assertEqual(revision.revision, 2)
        self.assertEqual(snap.actual, 1000)
        self.assertEqual(self.capture()['snapshot'], snap)

    def test_t21_snapshot_write(self):
        _, snap = self.sale_capture()
        with self.assertRaises(AccessError):
            snap.sudo().with_context(allow_snapshot_write=True).write({'actual': 8})
        with self.assertRaises(AccessError):
            snap.copy()
        with self.assertRaises(AccessError):
            self.env[snap._name].create({'actual': 9})

    def test_t22_snapshot_delete(self):
        _, snap = self.sale_capture()
        with self.assertRaises(AccessError):
            snap.sudo().unlink()

    def test_t23_cross_company_relation(self):
        review, snap = self.sale_capture()
        other = self.env['res.company'].sudo().create({'name': 'Foreign scope'})
        reason = self.env['gt.pos.cash.variance.reason'].sudo().create({'name': 'Foreign', 'code': 'FOREIGN', 'company_id': other.id})
        with self.assertRaises((UserError, AccessError)), self.cr.savepoint():
            super(Review, review).write({'reason_id': reason.id})
        with self.assertRaises(UserError), self.cr.savepoint():
            super(Snapshot, snap).write({'company_id': other.id})

    def test_t24_company_isolation(self):
        review, snap = self.sale_capture()
        other = self.env['res.company'].sudo().create({'name': 'Other company'})
        user = self.scoped_user('manager', 'foreign_manager', company=other, stores=False)
        user.sudo().write({'company_ids': [Command.set([self.env.company.id, other.id])]})
        self.config.sudo().write({'variance_user_ids': [Command.link(user.id)]})
        for rec in [review, snap]:
            model = self.env[rec._name].with_user(user).with_context(allowed_company_ids=other.ids)
            self.assertFalse(model.search([('id', '=', rec.id)]))
            with self.assertRaises(AccessError):
                model.browse(rec.id).read()

    def test_t25_store_isolation(self):
        review, snap = self.sale_capture()
        user = self.scoped_user('manager', stores=False)
        self.pos_config_eur.sudo().write({'variance_user_ids': [Command.link(user.id)]})
        for rec in [review, snap]:
            self.assertFalse(self.env[rec._name].with_user(user).search([('id', '=', rec.id)]))
            with self.assertRaises(AccessError):
                rec.with_user(user).read()
        with self.assertRaises(AccessError):
            self.engine.with_user(user)._capture(self.session.with_user(user), {self.cash_payment_method.id: 0})

    def test_t26_state_guard(self):
        review, _ = self.sale_capture()
        with self.assertRaises(AccessError):
            review.sudo().write({'state': 'approved'})
        with self.assertRaises(AccessError):
            review.sudo().write({'session_id': self.session.id})
        with self.assertRaises(ValidationError):
            self.session.sudo().write({'config_id': self.pos_config_eur.id})

    def test_t27_financial_guard(self):
        review, snap = self.sale_capture()
        for rec in [review, snap]:
            with self.assertRaises(AccessError):
                rec.sudo().write({'actual': 12})

    def test_t28_auditor(self):
        review, snap = self.sale_capture()
        user = self.scoped_user('auditor')
        self.assertTrue(review.with_user(user).read(['name']))
        self.assertTrue(snap.with_user(user).read(['actual']))
        self.assertFalse(user.has_group('point_of_sale.group_pos_user'))
        for kind in ['list', 'form', 'search']:
            view = self.env.ref('gt_pos_cash_variance_review.review_' + kind)
            self.assertTrue(self.engine.with_user(user).get_view(view.id, kind)['arch'])
        with self.assertRaises(AccessError):
            self.env['gt.pos.cash.variance.reason'].with_user(user).create({'name': 'Forbidden', 'code': 'NO'})
        for rec in [review, snap]:
            with self.assertRaises(AccessError):
                rec.with_user(user).write({'actual': 0})
            with self.assertRaises(AccessError):
                rec.with_user(user).unlink()
        with self.assertRaises(AccessError):
            self.engine.with_user(user)._capture(self.session.with_user(user), {self.cash_payment_method.id: 0})

    def test_t29_shared(self):
        user = self.scoped_user('cashier')
        self.order(10)
        self.order(10, user=user)
        review = self.capture(20)['review']
        self.assertEqual(review.attribution, 'shared')
        self.assertFalse(review.cashier_user_id)
        self.assertFalse(self.engine.with_user(user).search([('id', '=', review.id)]))

    def test_t30_unknown(self):
        review, _ = self.sale_capture()
        self.assertEqual(review.attribution, 'unknown')
        cashier = self.scoped_user('cashier')
        self.assertFalse(self.engine.with_user(cashier).search([('id', '=', review.id)]))

    def test_t31_historical_tolerance(self):
        review, snap = self.sale_capture(998, 5)
        self.config.sudo().variance_tolerance = 0
        self.assertEqual(self.capture(998)['snapshot'], snap)
        self.assertEqual(review.classification, 'within')
        self.assertEqual(snap.tolerance, 5)

    def test_t32_reason_history(self):
        review, _ = self.sale_capture()
        reason = self.env.ref('gt_pos_cash_variance_review.reason_0')
        super(Review, review).write({'reason_id': reason.id})
        with self.assertRaises(ValidationError):
            reason.sudo().unlink()
        reason.sudo().active = False
        self.assertEqual(review.reason_id, reason)

    def test_t33_native_unchanged(self):
        self.order(1000)
        before = self.session.read(['state', 'opening_balance', 'closing_balance', 'bank_statement_id', 'stop_at'])[0]
        moves = self.env['account.move'].sudo().search([]).ids
        payments = self.session.order_ids.payment_ids.read(['amount', 'payment_method_id', 'pos_order_id'])
        self.capture()
        self.assertEqual(self.session.read(list(k for k in before if k != 'id'))[0], before)
        self.assertEqual(self.env['account.move'].sudo().search([]).ids, moves)
        self.assertEqual(self.session.order_ids.payment_ids.read(['amount', 'payment_method_id', 'pos_order_id']), payments)

    def test_t34_native_expected(self):
        self.order(45000)
        self.order(-2000)
        self.session.try_cash_in_out('in', 1000, 'Float', self.env.user.partner_id.id)
        self.session.try_cash_in_out('out', 4000, 'Removal', self.env.user.partner_id.id)
        expected = self.session.get_closing_control_data()['default_cash_details']['amount']
        snap = self.capture(expected - 650)['snapshot']
        self.assertEqual(snap.expected, expected)
        self.assertEqual(snap.expected, 40000)
        self.assertEqual(snap.variance, -650)

    def test_example_a(self):
        # Persist the native carried opening balance before native movements.
        self.session.bank_statement_id.sudo().balance_start = 5000
        self.order(45000)
        self.order(-2000)
        self.session.try_cash_in_out('in', 1000, 'Float', self.env.user.partner_id.id)
        self.session.try_cash_in_out('out', 4000, 'Removal', self.env.user.partner_id.id)
        snap = self.capture(44350)['snapshot']
        self.assertEqual(snap.opening, 5000)
        self.assertEqual(snap.expected, 45000)
        self.assertEqual(snap.variance, -650)

    def test_personal_visibility(self):
        review, snap = self.sale_capture()
        cashier = self.scoped_user('cashier')
        other = self.scoped_user('cashier', 'other_cashier')
        # Visibility contract fixture only: live verified attribution is Phase 2.
        super(Review, review).write({'attribution': 'single', 'cashier_user_id': cashier.id})
        self.assertTrue(review.with_user(cashier).read(['name']))
        self.assertTrue(snap.with_user(cashier).read(['actual']))
        self.assertFalse(self.engine.with_user(other).search([('id', '=', review.id)]))

    def test_native_nonzero_opening(self):
        self.session._set_opening_control_data(5000, '')
        snap = self.capture(5000)['snapshot']
        self.assertEqual(snap.opening, 5000)
        self.assertEqual(snap.cash_in, 0)
        self.assertEqual(snap.expected, 5000)

    def test_ambiguous_payment_source(self):
        cash = self.cash_payment_method.copy({'name': 'Ambiguous second cash'})
        with self.assertRaises(ValidationError), self.cr.savepoint():
            self.config.payment_method_ids = [Command.link(cash.id)]
        self.session.bank_statement_id = False
        self.assertEqual(self.capture()['code'], 'ambiguous_cash_source')

    def test_closed_source_rejected(self):
        self.session.write({'state': 'closed'})
        self.assertEqual(self.capture()['code'], 'unsupported_session_state')

    def test_reason_scope_preserved(self):
        review, _ = self.sale_capture()
        reason = self.env.ref('gt_pos_cash_variance_review.reason_0')
        super(Review, review).write({'reason_id': reason.id})
        with self.assertRaises(ValidationError):
            reason.sudo().write({'company_id': self.env.company.id})

    def test_count_alias_conflict(self):
        result = self.engine._capture(self.session, {self.cash_payment_method.id: 0, str(self.cash_payment_method.id): 1})
        self.assertEqual(result['code'], 'ambiguous_count')

    def test_post_accounting_rejected(self):
        # A foreign accounting counterpart cannot be mislabeled as cash movement.
        self.cash_payment_method._create_payment_line(self.session, 50,
            self.company_data['default_account_receivable'], 'Already posted receivable')
        self.assertEqual(self.capture(50)['code'], 'unsupported_statement_counterpart')
