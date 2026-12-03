"""Real native cash closings with authenticated, independently witnessed custody."""
import base64
import hashlib
import json
from odoo import Command
from odoo.tests import tagged
from odoo.exceptions import AccessError, UserError, ValidationError
from .common import CashVarianceCase
from ..models.foundation import PREFIX

DOC=base64.b64encode(b'Synthetic witnessed drawer seal and custody count document.').decode()
NOTES='Named cashier retains exclusive drawer custody; seal checked independently; no handover occurred.'


@tagged('post_install','-at_install')
class TestCustody(CashVarianceCase):
    def setUp(self):
        super().setUp()
        self.cashier=self.scoped_user('cashier','custody_cashier')
        self.witness=self.scoped_user('supervisor','custody_witness')
        self.manager=self.scoped_user('manager','custody_manager')
        self.outsider=self.scoped_user('manager','custody_outsider',stores=False)
        self.config.sudo().write({'variance_custody_enabled':True,'variance_tolerance':5})
        journals=self.env['account.journal'].sudo().with_company(self.config.company_id)
        journals._ensure_company_account_journal()
        journals._ensure_company_closing_journal()
        self.service=self.env['gt.pos.cash.custody']

    def propose(self):
        identity=self.service.with_user(self.witness).action_propose(self.session.id,self.cashier.id,'Drawer seal CVR-001',NOTES,'opening.txt',DOC)
        self.custody=self.service.browse(identity)
        return self.custody

    def start(self):
        self.propose().with_user(self.cashier).action_record('accept',NOTES)

    def end(self):
        self.custody.with_user(self.cashier).action_record('declare',NOTES,'cashier-closing.txt',DOC)
        self.custody.with_user(self.witness).action_record('witness',NOTES,'witness-closing.txt',DOC)

    def close(self,actual=950,user=None):
        result=self.session.with_user(user or self.cashier).close_session_from_ui({str(self.cash_payment_method.id):actual})
        self.assertTrue(result['status'],result)
        return self.engine.search([('session_id','=',self.session.id)])

    def positive(self):
        self.start();self.order(1000,user=self.cashier);self.end()
        review=self.close()
        self.assertEqual(review.attribution,'single')
        self.assertEqual(review.cashier_user_id,self.cashier)
        self.assertEqual(review.responsible_user_id,self.cashier)
        self.assertEqual(review.variance,-50)
        return review

    def test_ac15_native_positive_and_independent_review(self):
        review=self.positive()
        self.assertTrue(review.with_user(self.cashier).read(['variance']))
        review.with_user(self.manager).action_assign(self.cashier.id,self.manager.id)
        evidence=review.with_user(self.cashier).action_upload_evidence('count.txt',DOC,NOTES)
        review.with_user(self.cashier).action_submit_explanation(self.env.ref(PREFIX+'reason_0').id,NOTES,[evidence])
        native=self.session.read(['closing_balance','bank_statement_line_ids','sale_move_ids','refund_move_ids','correction_move_ids'])
        review.with_user(self.manager).action_decide('approve',NOTES,review.submission_id.id,review.snapshot_id.id,review.workflow_version)
        self.assertEqual(review.state,'approved');self.assertEqual(review.variance,-50)
        self.assertEqual(native,self.session.read(['closing_balance','bank_statement_line_ids','sale_move_ids','refund_move_ids','correction_move_ids']))
        source=json.loads(review.snapshot_id.provenance)['source']
        self.assertTrue(source['custody']['verified'])
        self.assertIn(self.witness.id,source['participant_users'])
        self.assertEqual(len(source['custody']['events']),4)

    def test_self_opening_witness_denied(self):
        self.cashier.sudo().write({'group_ids':[Command.link(self.env.ref(PREFIX+'group_manager').id)]})
        with self.assertRaises(AccessError):
            self.service.with_user(self.cashier).action_propose(self.session.id,self.cashier.id,'Drawer seal 001',NOTES,'a.txt',DOC)

    def test_named_cashier_must_accept(self):
        self.propose()
        with self.assertRaises(AccessError):self.custody.with_user(self.witness).action_record('accept',NOTES)
        self.assertEqual(self.custody.state,'proposed')

    def test_opening_cannot_be_backdated_after_order(self):
        self.order(1000,user=self.cashier)
        with self.assertRaises(UserError),self.cr.savepoint():self.propose()
        review=self.close();self.assertEqual(review.attribution,'unknown')

    def test_acceptance_must_precede_order(self):
        self.propose();self.order(1000,user=self.cashier)
        with self.assertRaises(UserError):self.custody.with_user(self.cashier).action_record('accept',NOTES)

    def test_opening_cannot_follow_cash_movement(self):
        self.session.try_cash_in_out('in',100,'Synthetic movement',self.env.user.partner_id.id)
        with self.assertRaises(UserError),self.cr.savepoint():self.propose()

    def test_incomplete_attestation_falls_back_without_blocking_close(self):
        self.start();self.order(1000,user=self.cashier)
        review=self.close();self.assertEqual(review.attribution,'unknown');self.assertTrue(review.finalized)

    def test_other_operator_stays_shared(self):
        self.start();self.order(600,user=self.cashier);self.order(400,user=self.witness);self.end()
        review=self.close();self.assertEqual(review.attribution,'shared');self.assertFalse(review.cashier_user_id)

    def test_single_other_operator_not_attributed(self):
        self.start();self.order(1000,user=self.witness);self.end()
        self.assertEqual(self.close().attribution,'unknown')

    def test_different_closing_user_not_attributed(self):
        self.start();self.order(1000,user=self.cashier);self.end()
        self.assertEqual(self.close(user=self.witness).attribution,'unknown')

    def test_operations_after_witness_invalidate_positive(self):
        self.start();self.order(1000,user=self.cashier);self.end();self.order(10,user=self.cashier)
        self.assertEqual(self.close(actual=960).attribution,'unknown')

    def test_changed_operations_cannot_be_witnessed(self):
        self.start();self.order(1000,user=self.cashier)
        self.custody.with_user(self.cashier).action_record('declare',NOTES,'end.txt',DOC)
        self.order(10,user=self.cashier)
        with self.assertRaises(ValidationError):self.custody.with_user(self.witness).action_record('witness',NOTES,'w.txt',DOC)

    def test_custody_interruption_is_irreversible(self):
        self.start();self.custody.with_user(self.cashier).action_record('interrupt','Custody handed to another person; exclusive responsibility unavailable.')
        self.order(1000,user=self.cashier)
        with self.assertRaises(UserError):self.custody.with_user(self.cashier).action_record('declare',NOTES,'x',DOC)
        self.assertEqual(self.close().attribution,'unknown')

    def test_evidence_and_meaningful_notes_mandatory(self):
        with self.assertRaises(ValidationError),self.cr.savepoint():
            self.service.with_user(self.witness).action_propose(self.session.id,self.cashier.id,'Drawer001',NOTES,'empty',base64.b64encode(b'').decode())
        self.start();self.order(1000,user=self.cashier)
        with self.assertRaises(ValidationError):self.custody.with_user(self.cashier).action_record('declare','   ','e.txt',DOC)
        self.assertEqual(self.custody.state,'active')

    def test_immutable_records_and_protected_documents(self):
        self.start()
        for record in [self.custody,self.custody.event_ids[:1]]:
            for target in [record,record.sudo().with_context(module_uninstall=True)]:
                with self.assertRaises(AccessError):target.write({'notes':'Forged'} if record._name.endswith('event') else {'state':'witnessed'})
                with self.assertRaises(AccessError):target.unlink()
                with self.assertRaises(AccessError):target.copy()
        attachment=self.custody.event_ids[:1].attachment_id
        with self.assertRaises(AccessError):attachment.sudo().write({'public':True})
        with self.assertRaises(AccessError):attachment.sudo().unlink()
        with self.assertRaises(AccessError):attachment.with_user(self.outsider)._can_return_content(access_token='forged')

    def test_creation_context_and_store_attacks(self):
        for model in ['gt.pos.cash.custody','gt.pos.cash.custody.event']:
            with self.assertRaises(AccessError):self.env[model].sudo().with_context(default_state='witnessed').create({})
        with self.assertRaises(AccessError):self.service.with_user(self.outsider).action_propose(self.session.id,self.cashier.id,'Drawer001',NOTES,'a',DOC)
        self.propose()
        with self.assertRaises(AccessError):self.custody.with_user(self.outsider).read(['drawer_label'])
        with self.assertRaises(AccessError):self.custody.with_user(self.outsider).action_record('interrupt',NOTES)

    def test_witness_cannot_self_approve_after_role_combination(self):
        review=self.positive()
        self.witness.sudo().write({'group_ids':[Command.link(self.env.ref(PREFIX+'group_manager').id)]})
        review.with_user(self.manager).action_assign(self.cashier.id,self.witness.id)
        review.with_user(self.cashier).action_submit_explanation(self.env.ref(PREFIX+'reason_0').id,NOTES,[])
        with self.assertRaises(AccessError):review.with_user(self.witness).action_decide('approve',NOTES,review.submission_id.id,review.snapshot_id.id,review.workflow_version)

    def test_cashier_cannot_self_approve_with_manager_role(self):
        review=self.positive()
        self.cashier.sudo().write({'group_ids':[Command.link(self.env.ref(PREFIX+'group_manager').id)]})
        review.with_user(self.manager).action_assign(self.cashier.id,self.cashier.id)
        review.with_user(self.cashier).action_submit_explanation(self.env.ref(PREFIX+'reason_0').id,NOTES,[])
        with self.assertRaises(AccessError):review.with_user(self.cashier).action_decide('approve',NOTES,review.submission_id.id,review.snapshot_id.id,review.workflow_version)

    def test_history_survives_config_disable_and_user_archival(self):
        review=self.positive();source=review.snapshot_id.provenance;identity=review.cashier_identity
        self.config.sudo().write({'variance_custody_enabled':False,'variance_tolerance':100})
        self.cashier.sudo().write({'active':False,'name':'Archived renamed cashier'})
        self.assertEqual(review.snapshot_id.provenance,source);self.assertEqual(review.cashier_identity,identity)
        self.assertEqual(review.variance,-50);self.assertEqual(review.tolerance,5)

    def test_native_duplicate_close_and_custody_are_unique(self):
        review=self.positive()
        self.assertFalse(self.session.with_user(self.cashier).close_session_from_ui({str(self.cash_payment_method.id):950})['status'])
        self.assertEqual(self.engine.search_count([('session_id','=',self.session.id)]),1)
        self.assertEqual(len(review.snapshot_ids),1)

    def test_disabled_custody_configuration_is_protected(self):
        with self.assertRaises(AccessError):self.config.with_user(self.cashier).write({'variance_custody_enabled':False})
        self.config.sudo().variance_custody_enabled=False
        with self.assertRaises(UserError):self.propose()

    def test_custody_prevents_source_reassignment(self):
        self.start()
        with self.assertRaises(ValidationError):self.session.sudo().write({'config_id':self.config.id})
        with self.assertRaises(ValidationError):self.config.sudo().write({'company_id':self.config.company_id.id})

    def test_other_cash_movement_user_prevents_single_attribution(self):
        self.start();self.order(1000,user=self.cashier)
        self.session.try_cash_in_out('in',100,'Other operator float',self.env.user.partner_id.id)
        self.end();self.assertEqual(self.close(actual=1050).attribution,'shared')

    def test_custody_views_and_wizard(self):
        self.start()
        for view,kind in [('custody_form','form'),('custody_list','list')]:
            self.assertTrue(self.service.with_user(self.cashier).get_view(self.env.ref(PREFIX+view).id,kind)['arch'])
        action=self.custody.with_user(self.cashier).action_open_statement()
        wizard=self.env['gt.pos.cash.custody.wizard'].with_user(self.cashier).with_context(action['context']).create({'operation':'declare','notes':NOTES})
        with self.assertRaises(ValidationError):wizard.action_execute()

    def test_wizard_uses_native_binary_document(self):
        wizard=self.env['gt.pos.cash.custody.wizard'].with_user(self.witness).create({
            'session_id':self.session.id,'operation':'propose','custodian_id':self.cashier.id,
            'drawer_label':'Wizard drawer seal001','notes':NOTES,'filename':'opening.txt','document':DOC,'acknowledged':True})
        action=wizard.action_execute()
        custody=self.service.browse(action['res_id'])
        self.assertEqual(custody.state,'proposed')
        self.assertEqual(hashlib.sha256(custody.event_ids.attachment_id.raw).hexdigest(),
                         hashlib.sha256(base64.b64decode(DOC)).hexdigest())

    def test_foreign_employee_cannot_be_omitted_into_single_custody(self):
        if 'employee_id' not in self.env['pos.order']._fields:
            self.skipTest('Optional pos_hr absent; native-only custody is covered by the positive test.')
        self.start();order=self.order(1000,user=self.cashier)
        company=self._create_company(name='Foreign custody evidence fixture',currency_id=self.env.company.currency_id.id)
        employee=self.env['hr.employee'].sudo().create({'name':'Foreign custody employee','company_id':company.id})
        try:
            with self.cr.savepoint():order.sudo().write({'employee_id':employee.id})
        except ValidationError:
            # A native company check, where present, is an equally valid refusal.
            self.assertNotEqual(order.employee_id,employee)
            return
        self.end()
        self.assertEqual(self.close().attribution,'unknown')
