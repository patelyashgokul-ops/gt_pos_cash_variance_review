from odoo.tests import tagged
from odoo.addons.point_of_sale.tests.common import CommonPosTest
from odoo.exceptions import AccessError

@tagged('post_install', '-at_install')
class TestFoundation(CommonPosTest):
    def test_classifications(self):
        service = self.env['gt.pos.cash.variance']
        currency = self.env.ref('base.USD')
        for actual, tolerance, classification, direction in [(1000,0,'matched','matched'),(990,0,'required','shortage'),(1015,0,'required','overage'),(998,5,'within','shortage'),(995,5,'within','shortage'),(994,5,'required','shortage'),(0,0,'required','shortage'),(1000.001,0,'matched','matched')]:
            result = service._classify(currency,1000,actual,tolerance)
            self.assertEqual(result['classification'], classification)
            self.assertEqual(result['direction'], direction)

    def test_creation_denied(self):
        for model in ['gt.pos.cash.variance','gt.pos.cash.variance.snapshot']:
            with self.assertRaises(AccessError):
                self.env[model].create({})

    def test_disabled_default(self):
        config = self.env['pos.config'].create({'name': 'Variance default fixture'})
        self.assertFalse(config.variance_enabled)
        self.assertEqual(config.variance_tolerance, 0)

    def test_configuration_security(self):
        from odoo import Command
        from odoo.exceptions import ValidationError
        manager = self.env['res.users'].create({
            'name': 'Variance config administrator', 'login': 'cvr_config_test',
            'group_ids': [Command.set([
                self.env.ref('point_of_sale.group_pos_manager').id,
                self.env.ref('gt_pos_cash_variance_review.group_config').id])],
        })
        config = self.env['pos.config'].create({'name': 'Variance security fixture'})
        config.with_user(manager).write({'variance_enabled': True, 'variance_tolerance': 5})
        self.assertTrue(config.variance_enabled)
        ordinary = self.env['res.users'].create({
            'name': 'Unprivileged variance config user', 'login': 'cvr_no_config_permission',
            'group_ids': [Command.set([self.env.ref('point_of_sale.group_pos_user').id])],
        })
        with self.assertRaises(ValidationError), self.cr.savepoint():
            config.with_user(manager).write({'variance_tolerance': -1})
        with self.assertRaises(AccessError):
            config.with_user(ordinary).write({'variance_tolerance': 2})
        with self.assertRaises(AccessError):
            self.env['pos.config'].with_user(ordinary).create({'name': 'Forbidden import/create', 'variance_enabled': True})

    def test_snapshot_mutation_guards(self):
        snapshot = self.env['gt.pos.cash.variance.snapshot']
        with self.assertRaises(AccessError):
            snapshot.write({'actual': 1})
        with self.assertRaises(AccessError):
            snapshot.unlink()
        with self.assertRaises(AccessError):
            snapshot.copy()

    def test_state_and_financial_guards(self):
        review = self.env['gt.pos.cash.variance']
        for values in [{'state': 'approved'}, {'actual': 10}, {'session_id': 1}]:
            with self.assertRaises(AccessError):
                review.write(values)

    def test_backend_views(self):
        from odoo import Command
        self.env.user.sudo().write({'group_ids': [Command.link(self.env.ref('gt_pos_cash_variance_review.group_manager').id)]})
        review = self.env['gt.pos.cash.variance']
        for kind in ['list', 'form', 'search']:
            view = self.env.ref('gt_pos_cash_variance_review.review_' + kind)
            result = review.get_view(view.id, kind)
            self.assertTrue(result['arch'])

    def test_reason_and_snapshot_views(self):
        from odoo import Command
        self.env.user.sudo().write({'group_ids': [Command.link(self.env.ref('gt_pos_cash_variance_review.group_config').id), Command.link(self.env.ref('gt_pos_cash_variance_review.group_manager').id)]})
        for prefix, model in [('reason', 'gt.pos.cash.variance.reason'), ('snapshot', 'gt.pos.cash.variance.snapshot')]:
            for kind in ['list', 'form']:
                view = self.env.ref('gt_pos_cash_variance_review.' + prefix + '_' + kind)
                self.assertTrue(self.env[model].get_view(view.id, kind)['arch'])
        view = self.env.ref('gt_pos_cash_variance_review.variance_config_form')
        self.assertTrue(self.env['pos.config'].get_view(view.id, 'form')['arch'])

    def test_t01_installation(self):
        module = self.env['ir.module.module'].sudo().search([('name', '=', 'gt_pos_cash_variance_review')])
        self.assertEqual(module.state, 'installed')
        self.assertEqual(module.latest_version, '20.0.3.0.0')
