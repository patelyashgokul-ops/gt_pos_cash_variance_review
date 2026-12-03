from odoo import Command
from odoo.addons.point_of_sale.tests.common import CommonPosTest


class CashVarianceCase(CommonPosTest):
    """Reusable real POS/accounting/store/currency and security fixtures."""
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

