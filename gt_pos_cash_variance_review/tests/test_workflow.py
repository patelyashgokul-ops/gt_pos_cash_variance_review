"""Phase 3 acceptance with real native closing and non-administrator actors."""
import base64
from unittest.mock import patch
from psycopg2 import IntegrityError

from odoo import Command
from odoo.tests import tagged
from odoo.exceptions import AccessError, ValidationError, UserError
from .common import CashVarianceCase
from ..models.foundation import Review as CaptureReview
from ..models.workflow import ROOT, PREFIX


@tagged('post_install', '-at_install')
class TestWorkflow(CashVarianceCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        for attr,role in [('investigator','supervisor'),('manager','manager'),('other_manager','manager'),('cashier','cashier'),('auditor','auditor')]:
            user=cls.env['res.users'].sudo().create({'name':'Phase 3 '+attr,'login':'phase3_'+attr,
                'company_id':cls.env.company.id,'company_ids':[Command.set(cls.env.company.ids)],
                'group_ids':[Command.set([cls.env.ref(PREFIX+'group_'+role).id])]})
            setattr(cls,attr,user)
        cls.pos_config_usd.sudo().write({'variance_user_ids':[Command.set([cls.env.uid]+[getattr(cls,a).id for a in ('investigator','manager','other_manager','cashier','auditor')])]})
        cls.participants = cls.env['hr.employee'] if 'hr.employee' in cls.env else None
        if 'employee_id' in cls.env['pos.order']._fields:
            for user in [cls.investigator,cls.cashier]:
                cls.participants |= cls.env['hr.employee'].sudo().create({'name':user.name,'user_id':user.id,'company_id':cls.env.company.id})

    def setUp(self):
        super().setUp()
        self.config.sudo().variance_tolerance = 5
        first = self.order(600, user=self.investigator)
        second = self.order(400, user=self.cashier)
        if 'employee_id' in first._fields:
            for order, user in [(first,self.investigator),(second,self.cashier)]:
                employee = self.participants.filtered(lambda e:e.user_id==user)
                order.sudo().employee_id = employee
        self.assertTrue(self.session.close_session_from_ui({str(self.cash_payment_method.id): 950})['status'])
        self.review = self.engine.search([('session_id', '=', self.session.id)])
        self.case = self.review.with_user(self.investigator)
        self.reason = self.env.ref(PREFIX + 'reason_0')
        self.review.with_user(self.manager).action_assign(self.investigator.id, self.manager.id)

    def submit(self, reason=None, evidence=None):
        self.case.action_submit_explanation((reason or self.reason).id, 'The cause is not established. Please review the count documentation.', evidence or [])
        return self.review.submission_id

    def decide(self, decision='approve', user=None, notes='Reviewed original closing evidence and accepted the documented conclusion.', **kwargs):
        r = self.review.with_user(user or self.manager)
        return r.action_decide(decision, notes, r.submission_id.id, r.snapshot_id.id, r.workflow_version, **kwargs)

    def evidence(self):
        return self.case.action_upload_evidence('closing-count.txt', base64.b64encode(b'Observed native closing: 950; signed supervisor count sheet').decode(), 'Supervisor count sheet for original closing cash')

    def request(self):
        self.submit()
        self.decide('recount', investigator_id=self.investigator.id, instructions='Verify count sheet and continuity of original cash custody.')
        return self.review.recount_ids[:1]

    def recount(self, outcome='verified', observed=975, evidence=True):
        return self.case.action_submit_recount(outcome, 'Supervisor investigated both counts and documented the discrepancy.', self.reason.id,
            [self.evidence()] if evidence else [], observed, 'Sealed bag retained by supervisor since closing; seal independently witnessed.', self.review.currency_id.id)

    def native(self):
        return (self.env['account.move'].sudo().search([]).ids,
            self.session.read(['state','closing_balance','stop_at'])[0],
            self.session.bank_statement_line_ids.ids, self.session.order_ids.payment_ids.read(['amount']))

    def test_t83_valid_submission(self):
        sub = self.submit()
        self.assertEqual(self.review.state, 'review')
        self.assertEqual(sub.revision, 1)
        self.assertEqual(sub.author_id, self.investigator)
        self.assertTrue(sub.submitted_at)

    def test_t84_missing_reason(self):
        with self.assertRaises(ValidationError):
            self.case.action_submit_explanation(False, 'No known explanation yet.')

    def test_t85_empty_explanation(self):
        with self.assertRaises(ValidationError):
            self.case.action_submit_explanation(self.reason.id, '')

    def test_t86_whitespace(self):
        with self.assertRaises(ValidationError):
            self.case.action_submit_explanation(self.reason.id, '      \n')

    def test_t87_missing_required_evidence(self):
        self.reason.sudo().evidence_required = True
        with self.assertRaises(ValidationError): self.submit()
        self.assertEqual(self.review.state, 'explanation')
        self.assertFalse(self.review.submission_ids)

    def test_t88_required_evidence(self):
        self.reason.sudo().evidence_required = True
        sub = self.submit(evidence=[self.evidence()])
        self.assertTrue(sub.evidence_ids)

    def test_t89_inactive_reason(self):
        self.reason.sudo().active = False
        with self.assertRaises(ValidationError): self.submit()

    def test_t90_archived_reason_history(self):
        sub = self.submit()
        self.reason.sudo().active = False
        self.assertEqual(sub.with_user(self.auditor).reason_label, 'Incorrect Change')
        self.decide()

    def test_t91_foreign_reason(self):
        company = self.env['res.company'].sudo().create({'name':'Foreign reason company'})
        reason = self.env[ROOT+'.reason'].sudo().create({'name':'Foreign reason','code':'FOREIGN','company_id':company.id})
        with self.assertRaises((AccessError,ValidationError)): self.submit(reason)

    def test_t92_unauthorized_cashier(self):
        with self.assertRaises(AccessError):
            self.review.with_user(self.cashier).action_submit_explanation(self.reason.id, 'I should not access this case.')

    def test_t93_shared_supervisor(self):
        self.submit()
        self.assertEqual(self.review.attribution,'shared')
        self.assertFalse(self.review.cashier_user_id)
        self.assertEqual(self.review.state,'review')

    def test_t94_independent_approval(self):
        self.submit(); self.decide()
        self.assertEqual(self.review.state,'approved')

    def test_t95_approval_metadata(self):
        self.submit(); self.decide()
        self.assertEqual(self.review.approved_by_id,self.manager)
        self.assertTrue(self.review.approved_at)
        self.assertEqual(self.review.decision_ids[0].manager_id,self.manager)

    def test_t96_exact_revision(self):
        first=self.submit(); self.decide('return'); second=self.submit(); self.decide()
        self.assertNotEqual(first,second)
        self.assertEqual(self.review.decision_ids[0].submission_id,second)
        self.assertEqual(self.review.decision_ids[0].snapshot_id,self.review.snapshot_id)

    def test_t97_unauthorized_approval(self):
        self.submit()
        with self.assertRaises(AccessError): self.decide(user=self.investigator)

    def test_t98_self_approval(self):
        self.investigator.sudo().write({'group_ids':[Command.link(self.env.ref(PREFIX+'group_manager').id)]})
        self.review.with_user(self.manager).action_assign(self.investigator.id,self.investigator.id)
        self.submit()
        with self.assertRaises(AccessError): self.decide(user=self.investigator)
        self.assertEqual(self.review.state,'review')

    def test_t99_responsible_manager(self):
        self.submit()
        # Reserved verified-identity fixture; no public attribution write is used.
        super(CaptureReview,self.review.sudo()).write({'cashier_user_id':self.manager.id})
        with self.assertRaises(AccessError): self.decide()

    def test_t100_shared_participant_manager(self):
        self.submit()
        self.cashier.sudo().write({'group_ids':[Command.link(self.env.ref(PREFIX+'group_manager').id)]})
        self.review.with_user(self.manager).action_assign(self.investigator.id,self.cashier.id)
        with self.assertRaises(AccessError): self.decide(user=self.cashier)

    def test_t101_evidence_integrity(self):
        self.reason.sudo().evidence_required=True
        sub=self.submit(evidence=[self.evidence()])
        # Deliberate SQL corruption simulates missing historical evidence.
        self.env.cr.execute('DELETE FROM gt_cvr_submission_evidence_rel WHERE submission_id=%s',[sub.id])
        sub.invalidate_recordset()
        with self.assertRaises(ValidationError): self.decide()

    def test_t102_capture_issue(self):
        self.submit()
        self.session._variance_write({'variance_capture_status':'issue','variance_capture_issue':'integrity_error'})
        with self.assertRaises(ValidationError): self.decide()

    def test_t103_invalid_transition(self):
        with self.assertRaises(UserError): self.decide()

    def test_t104_direct_state_write(self):
        for r in [self.case,self.review.sudo().with_context(allow_workflow=True)]:
            with self.assertRaises(AccessError): r.write({'state':'approved'})

    def test_t105_rejection(self):
        self.submit(); self.decide('reject')
        self.assertEqual(self.review.state,'rejected')
        self.assertEqual(self.review.decision_ids[0].decision,'reject')
        self.assertEqual(self.review.variance,-50)

    def test_t106_empty_rejection(self):
        self.submit()
        with self.assertRaises(ValidationError): self.decide('reject',notes=' ')

    def test_t107_reopening(self):
        first=self.submit(); self.decide('reject'); self.decide('reopen'); self.submit(); self.decide()
        self.assertEqual(self.review.state,'approved')
        self.assertEqual(len(self.review.submission_ids),2)
        self.assertIn(first,self.review.submission_ids)
        self.assertIn('rejected_investigation_reopened',self.review.event_ids.mapped('event_type'))

    def test_t108_unauthorized_reopening(self):
        self.submit(); self.decide('reject')
        with self.assertRaises(AccessError): self.decide('reopen',user=self.investigator)

    def test_t109_return(self):
        self.submit(); self.decide('return',notes='Please supply the missing refund documentation.')
        self.assertEqual(self.review.state,'explanation')
        self.assertEqual(self.review.decision_ids[0].decision,'return')

    def test_t110_submission_immutable(self):
        sub=self.submit(); self.decide('return'); self.submit()
        for vals in [{'explanation':'Changed explanation'},{'author_id':self.manager.id},{'review_id':False}]:
            with self.assertRaises(AccessError): sub.sudo().write(vals)
        with self.assertRaises(AccessError): sub.sudo().unlink()

    def test_t111_recount_request(self):
        count=self.request()
        self.assertEqual(self.review.state,'recount')
        self.assertEqual(count.requested_by_id,self.manager)
        self.assertEqual(count.snapshot_id,self.review.snapshot_id)

    def test_t112_missing_recount_reason(self):
        self.submit()
        with self.assertRaises(ValidationError): self.decide('recount',notes='',investigator_id=self.investigator.id,instructions='Check custody.')

    def test_t113_duplicate_request(self):
        self.request()
        with self.assertRaises(UserError): self.decide('recount',investigator_id=self.investigator.id,instructions='Count again.')
        self.assertEqual(len(self.review.recount_ids),1)

    def test_t114_verified_recount(self):
        count=self.request(); self.recount()
        self.assertEqual(count.observed_cash,975)
        self.assertEqual(count.observed_difference,-25)
        self.assertEqual(count.outcome,'verified')
        self.assertTrue(count.submission_id)

    def test_t115_uncertain_recount(self):
        count=self.request(); self.recount(outcome='uncertain')
        self.assertEqual(count.outcome,'uncertain')
        self.assertEqual(self.review.variance,-50)

    def test_t116_unavailable(self):
        count=self.request(); self.recount(outcome='unavailable',observed=None,evidence=False)
        self.assertFalse(count.count_available)
        self.assertEqual(self.review.state,'review')
        self.decide()

    def test_t117_zero_recount(self):
        count=self.request(); self.recount(observed=0)
        self.assertTrue(count.count_available)
        self.assertEqual(count.observed_cash,0)

    def test_t118_missing_count(self):
        count=self.request()
        with self.assertRaises(ValidationError): self.recount(observed=None)
        self.assertFalse(count.submission_id)

    def test_t119_negative_count(self):
        self.request()
        with self.assertRaises(ValidationError): self.recount(observed=-1)

    def test_t120_snapshot_unchanged(self):
        before=self.review.snapshot_id.read()[0]
        self.request(); self.recount()
        self.assertEqual(self.review.snapshot_id.read()[0],before)
        self.assertEqual(self.review.variance,-50)

    def test_t121_accounting_unchanged_recount(self):
        before=self.native(); self.request(); self.recount(); self.decide()
        self.assertEqual(self.native(),before)

    def test_t122_session_remains_closed(self):
        self.request(); self.recount()
        self.assertEqual(self.session.state,'closed')

    def test_t123_recount_pending_review(self):
        self.request(); self.recount()
        self.assertEqual(self.review.state,'review')
        self.assertFalse(self.review.approved_by_id)

    def test_t124_stale_submission(self):
        self.submit()
        old=(self.review.submission_id.id,self.review.snapshot_id.id,self.review.workflow_version)
        self.decide('return'); self.submit()
        with self.assertRaises(UserError):
            self.review.with_user(self.manager).action_decide('approve','Reviewed stale browser content.',*old)

    def test_t125_duplicate_approval_request(self):
        self.submit(); self.decide()
        with self.assertRaises(UserError): self.decide()
        self.assertEqual(len(self.review.decision_ids),1)

    def test_t126_conflicting_decision_request(self):
        self.submit(); self.decide()
        with self.assertRaises(UserError): self.decide('reject')
        self.assertEqual(self.review.state,'approved')

    def test_t127_duplicate_event_prevented(self):
        self.submit(); self.decide()
        with self.assertRaises(UserError): self.decide()
        self.assertEqual(len(self.review.event_ids.filtered(lambda e:e.event_type=='investigation_approved')),1)

    def test_t128_event_modification(self):
        with self.assertRaises(AccessError): self.review.event_ids[:1].sudo().write({'notes':'Edited'})

    def test_t129_event_deletion(self):
        with self.assertRaises(AccessError): self.review.event_ids[:1].sudo().unlink()

    def test_t130_actor_substitution(self):
        with self.assertRaises(AccessError):
            self.env[ROOT+'.event'].with_user(self.manager).create({'review_id':self.review.id,'actor_id':self.investigator.id})
        event=self.review.event_ids[:1]
        self.assertEqual(event.actor_id,self.manager)

    def test_t131_evidence_protection(self):
        sub=self.submit(evidence=[self.evidence()]); att=sub.evidence_ids.attachment_id
        for vals in [{'datas':base64.b64encode(b'replacement')},{'res_id':False},{'public':True},{'access_token':'secret'}]:
            with self.assertRaises(AccessError): att.sudo().write(vals)
        with self.assertRaises(AccessError): att.sudo().unlink()
        with self.assertRaises(AccessError): sub.evidence_ids.sudo().write({'checksum':'replacement'})

    def test_t132_attachment_unauthorized(self):
        evidence=self.env[ROOT+'.evidence'].browse(self.evidence())
        with self.assertRaises(AccessError): evidence.attachment_id.with_user(self.cashier).read(['raw'])

    def test_t133_attachment_foreign_company(self):
        other=self.env['res.company'].sudo().create({'name':'Foreign attachment company'})
        user=self.scoped_user('manager','foreign_attachment',stores=False,company=other)
        att=self.env[ROOT+'.evidence'].browse(self.evidence()).attachment_id
        with self.assertRaises(AccessError): att.with_user(user).read(['raw'])

    def test_t134_attachment_foreign_store(self):
        user=self.scoped_user('manager','foreign_store_attachment',stores=False)
        att=self.env[ROOT+'.evidence'].browse(self.evidence()).attachment_id
        with self.assertRaises(AccessError): att.with_user(user).read(['raw'])

    def test_t135_token_bypass(self):
        from odoo.tools.misc import limited_field_access_token
        att=self.env[ROOT+'.evidence'].browse(self.evidence()).attachment_id
        token=limited_field_access_token(att,'raw',scope='binary')
        for user in [self.cashier,self.env.ref('base.public_user')]:
            with self.assertRaises(AccessError):
                self.env['ir.binary'].with_user(user)._find_record(res_model='ir.attachment',res_id=att.id,field='raw',access_token=token)
        self.assertTrue(self.env['ir.binary'].with_user(self.auditor)._find_record(res_model='ir.attachment',res_id=att.id,field='raw'))

    def test_t136_auditor_readonly(self):
        self.submit(evidence=[self.evidence()])
        self.assertTrue(self.review.with_user(self.auditor).read(['name']))
        self.assertTrue(self.review.submission_ids.with_user(self.auditor).read(['explanation']))
        with self.assertRaises(AccessError): self.decide(user=self.auditor)
        with self.assertRaises(AccessError): self.review.with_user(self.auditor).write({'explanation':'Changed'})

    def activities(self):
        return self.env['mail.activity'].sudo().search([('res_model','=',ROOT),('res_id','=',self.review.id),('activity_type_id','=',self.env.ref(PREFIX+'activity_investigation').id)])

    def test_t137_explanation_activity(self):
        self.assertEqual(self.activities().user_id,self.investigator)

    def test_t138_manager_activity(self):
        self.submit()
        self.assertEqual(self.activities().user_id,self.manager)

    def test_t139_duplicate_activity(self):
        self.review.with_user(self.manager).action_assign(self.investigator.id,self.manager.id)
        self.assertEqual(len(self.activities()),1)

    def test_t140_obsolete_activity(self):
        self.submit(); self.decide()
        self.assertFalse(self.activities())

    def test_t141_company_isolation(self):
        other=self.env['res.company'].sudo().create({'name':'Foreign workflow company'})
        user=self.scoped_user('manager','foreign_workflow',stores=False,company=other)
        with self.assertRaises(AccessError): self.review.with_user(user).read(['name'])
        with self.assertRaises(AccessError): self.review.with_user(user).action_assign(user.id)

    def test_t142_store_isolation(self):
        user=self.scoped_user('manager','other_workflow_store',stores=False)
        other=self.env['pos.config'].sudo().create({'name':'Store A2','variance_user_ids':[Command.link(user.id)]})
        self.assertTrue(other)
        with self.assertRaises(AccessError): self.review.with_user(user).read(['name'])
        self.assertFalse(self.engine.with_user(user).search([('id','=',self.review.id)]))

    def test_t143_assignment_eligibility(self):
        user=self.scoped_user('supervisor','unrelated_investigator',stores=False)
        with self.assertRaises(AccessError): self.review.with_user(self.manager).action_assign(user.id)
        with self.assertRaises(AccessError): self.review.with_user(self.manager).action_assign(self.cashier.id)

    def test_t144_group_combination(self):
        user=self.scoped_user('auditor','combined_foreign_store',stores=False)
        user.sudo().write({'group_ids':[Command.link(self.env.ref(PREFIX+'group_manager').id),Command.link(self.env.ref(PREFIX+'group_config').id)]})
        with self.assertRaises(AccessError): self.review.with_user(user).read(['name'])
        with self.assertRaises(AccessError): self.review.with_user(user).action_assign(user.id)

    def test_t145_approved_immutable(self):
        self.submit(); self.decide()
        with self.assertRaises(AccessError): self.review.with_user(self.manager).write({'explanation':'Changed'})
        with self.assertRaises(UserError): self.review.with_user(self.manager).action_assign(self.investigator.id)
        with self.assertRaises(UserError): self.decide('reopen')

    def test_t146_review_deletion(self):
        with self.assertRaises(AccessError): self.review.with_user(self.manager).unlink()
        with self.assertRaises(AccessError): self.review.sudo().unlink()

    def test_t147_archival_history(self):
        sub=self.submit(); self.decide()
        if self.participants:
            self.participants.sudo().active=False
        self.investigator.sudo().active=False
        self.manager.sudo().active=False
        self.assertEqual(sub.with_user(self.auditor).author_id.id,self.investigator.id)
        self.assertTrue(self.review.decision_ids.with_user(self.auditor).read(['notes']))

    def test_t148_tolerance_frozen(self):
        self.config.sudo().variance_tolerance=100
        self.submit(); self.decide()
        self.assertEqual(self.review.tolerance,5)

    def test_t149_disabled_workflow_continues(self):
        self.config.sudo().variance_enabled=False
        self.submit(); self.decide()
        self.assertEqual(self.review.state,'approved')

    def test_t150_native_closing_preserved(self):
        self.assertEqual(self.session.state,'closed')
        self.assertEqual(self.review.expected,1000)
        self.assertEqual(self.review.actual,950)
        self.assertEqual(self.review.variance,-50)

    def test_t151_approval_no_accounting(self):
        before=self.native(); self.submit(); self.decide()
        self.assertEqual(self.native(),before)

    def test_t152_rejection_no_accounting(self):
        before=self.native(); self.submit(); self.decide('reject')
        self.assertEqual(self.native(),before)

    def test_t153_atomic_failure(self):
        self.submit()
        before=(self.review.state,len(self.review.event_ids),len(self.review.decision_ids))
        with patch.object(type(self.review),'_event',side_effect=ValidationError('Injected audit failure')):
            with self.assertRaises(ValidationError): self.decide()
        self.review.invalidate_recordset()
        self.assertEqual((self.review.state,len(self.review.event_ids),len(self.review.decision_ids)),before)
        self.assertFalse(self.review.approved_at)

    def test_t154_reason_label_frozen(self):
        sub=self.submit(); self.decide()
        self.reason.sudo().write({'name':'Changed reason label','code':'CHANGED_REASON','evidence_required':True})
        self.assertEqual(sub.reason_label,'Incorrect Change')
        self.assertEqual(sub.reason_code,'INCORRECT_CHANGE')
        self.assertFalse(sub.evidence_required)

    def test_t155_foreign_recount_assignee(self):
        other=self.env['res.company'].sudo().create({'name':'Foreign recount company'})
        user=self.scoped_user('supervisor','foreign_recount',stores=False,company=other)
        self.submit()
        with self.assertRaises(AccessError): self.decide('recount',investigator_id=user.id,instructions='Please recount original cash.')
        self.assertEqual(self.review.state,'review')

    def test_t156_no_independent_manager(self):
        self.investigator.sudo().write({'group_ids':[Command.link(self.env.ref(PREFIX+'group_manager').id)]})
        self.review.with_user(self.manager).action_assign(self.investigator.id,self.investigator.id)
        self.manager.sudo().active=False
        self.other_manager.sudo().active=False
        self.config.sudo().write({'variance_user_ids':[Command.set([self.investigator.id,self.cashier.id,self.auditor.id])]})
        candidates=self.config.sudo().variance_user_ids.filtered(lambda u:u.active and u.has_group(PREFIX+'group_manager'))
        self.assertEqual(candidates,self.investigator)
        self.submit()
        with self.assertRaises(AccessError): self.decide(user=self.investigator)
        self.assertEqual(self.case.state,'review')
        self.assertFalse(self.case.approved_at)

    def test_custody_requires_evidence_and_notes(self):
        self.request()
        with self.assertRaises(ValidationError):
            self.case.action_submit_recount('verified','Original bag was counted.',self.reason.id,[],975,' ',self.review.currency_id.id)

    def test_reason_code_unique(self):
        with self.assertRaises(IntegrityError), self.env.cr.savepoint():
            self.env[ROOT+'.reason'].sudo().create({'name':'Duplicate shared code','code':self.reason.code})

    def test_evidence_generic_upload_blocked(self):
        with self.assertRaises(AccessError):
            self.env['ir.attachment'].sudo().create({'name':'Bypass','res_model':ROOT,'res_id':self.review.id,'datas':base64.b64encode(b'forged')})
        with self.assertRaises(AccessError):
            self.env['ir.attachment'].sudo().with_context(default_res_model=ROOT,default_res_id=self.review.id).create({'name':'Context bypass','raw':b'forged'})

    def test_context_defaults_cannot_complete_recount(self):
        self.submit()
        r=self.review.with_user(self.manager).with_context(default_outcome='verified',default_count_available=True,
            default_observed_cash=975,default_submission_id=self.review.submission_id.id,default_counted_by_id=self.manager.id,
            default_submitted_at='2000-01-01 00:00:00')
        r.action_decide('recount','Please verify original closing cash.',r.submission_id.id,r.snapshot_id.id,r.workflow_version,
            self.investigator.id,'Confirm continuous custody and recount the original sealed bag.')
        count=self.review.recount_ids[:1]
        self.assertFalse(count.outcome)
        self.assertFalse(count.count_available)
        self.assertFalse(count.submission_id)
        self.assertFalse(count.counted_by_id)
        self.assertFalse(count.submitted_at)

    def test_capture_context_cannot_assign_unrelated_owner(self):
        outsider=self.scoped_user('supervisor','unrelated_context_owner',stores=False)
        self.config.open_ui()
        session=self.config.current_session_id
        session.set_opening_control(100,'Context default ownership test')
        result=session.with_context(default_owner_id=outsider.id,default_reviewer_id=outsider.id,
            default_state='approved',default_approved_by_id=outsider.id).close_session_from_ui({str(self.cash_payment_method.id):90})
        self.assertTrue(result['status'])
        review=self.engine.search([('session_id','=',session.id)])
        self.assertEqual(review.state,'explanation')
        self.assertNotEqual(review.owner_id,outsider)
        self.assertNotEqual(review.reviewer_id,outsider)
        self.assertFalse(review.approved_by_id)

    def test_reviewer_assignment_enforced(self):
        self.submit()
        with self.assertRaises(AccessError): self.decide(user=self.other_manager)

    def test_unrelated_activity_retained(self):
        task=self.env['mail.activity'].sudo().with_context(mail_activity_quick_update=True).create({
            'res_model_id':self.env['ir.model']._get_id(ROOT),'res_id':self.review.id,
            'activity_type_id':self.env.ref('mail.mail_activity_data_todo').id,
            'user_id':self.manager.id,'summary':'Unrelated user-created follow-up'})
        self.submit(); self.decide()
        self.assertTrue(task.exists())

    def test_employee_link_change_cannot_enable_self_approval(self):
        if not self.participants:
            self.skipTest('Optional POS employee attribution is not installed.')
        self.config.open_ui()
        self.session=self.config.current_session_id
        self.session.set_opening_control(0,'Frozen participant-link fixture')
        employee=self.env['hr.employee'].sudo().create({'name':'Participating manager at original closing','user_id':self.manager.id,'company_id':self.env.company.id})
        first=self.order(600); first.sudo().employee_id=employee
        second=self.order(400); second.sudo().employee_id=self.participants[:1]
        self.assertTrue(self.session.close_session_from_ui({str(self.cash_payment_method.id):950})['status'])
        self.review=self.engine.search([('session_id','=',self.session.id)])
        self.case=self.review.with_user(self.investigator)
        self.review.with_user(self.manager).action_assign(self.investigator.id,self.manager.id)
        employee.user_id=False
        self.submit()
        with self.assertRaises(AccessError): self.decide()
        self.assertEqual(self.review.state,'review')

    def test_capture_issue_activity(self):
        self.config.open_ui()
        session=self.config.current_session_id
        session.set_opening_control(0,'No-count diagnostic fixture')
        self.assertTrue(session.close_session_from_ui()['status'])
        tasks=self.env['mail.activity'].sudo().search([('res_model','=','pos.session'),('res_id','=',session.id),
            ('activity_type_id','=',self.env.ref(PREFIX+'activity_capture_issue').id)])
        self.assertEqual(len(tasks),1)
        self.assertIn(tasks.user_id,self.config.sudo().variance_user_ids)
        self.assertEqual(session.variance_capture_status,'issue')

    def test_reopen_after_reviewer_and_owner_archival(self):
        self.submit(); self.decide('reject')
        self.manager.sudo().active=False
        self.investigator.sudo().active=False
        self.decide('reopen',user=self.other_manager)
        self.assertEqual(self.review.state,'explanation')
        self.assertFalse(self.activities())
        self.assertIn('investigation_assignment_required',self.review.event_ids.mapped('event_type'))
        replacement=self.scoped_user('supervisor','replacement_investigator')
        self.review.with_user(self.other_manager).action_assign(replacement.id,self.other_manager.id)
        self.case=self.review.with_user(replacement)
        self.submit(); self.decide(user=self.other_manager)
        self.assertEqual(self.review.state,'approved')
        self.assertEqual(len(self.review.submission_ids),2)

    def test_three_stores_two_companies(self):
        """Actual native records in A1, A2 and B1, with independent scopes."""
        other_company=self._create_company(name='Phase 3 automated Company B %s' % self.env.uid,currency_id=self.env.company.currency_id.id)
        buser=self.scoped_user('manager','manager_b1',stores=False,company=other_company)
        a2user=self.scoped_user('manager','manager_a2',stores=False)
        a2=self.env['pos.config'].sudo().create({'name':'Store A2','variance_user_ids':[Command.link(a2user.id)]})
        b1=self.env['pos.config'].sudo().with_company(other_company).create({'name':'Store B1','variance_enabled':True,
            'variance_user_ids':[Command.link(buser.id)]})
        b1.open_ui()
        session=b1.current_session_id
        session.set_opening_control(100,'Original opening float')
        cash=session.payment_method_ids.filtered(lambda p:p.type=='cash')
        self.assertTrue(session.close_session_from_ui({str(cash.id):90})['status'])
        foreign=self.env[ROOT].sudo().search([('session_id','=',session.id)])
        self.assertEqual(foreign.variance,-10)
        self.assertEqual(foreign.company_id,other_company)
        self.assertTrue(foreign.with_user(buser).with_company(other_company).read(['variance']))
        for user in [self.manager,a2user]:
            with self.assertRaises(AccessError): foreign.with_user(user).read(['variance'])
        with self.assertRaises(AccessError): self.review.with_user(buser).with_company(other_company).read(['variance'])
        with self.assertRaises(AccessError): self.review.with_user(a2user).read(['variance'])
        # Legitimate multi-company membership still requires each explicit store.
        self.manager.sudo().write({'company_ids':[Command.link(other_company.id)]})
        with self.assertRaises(AccessError): foreign.with_user(self.manager).with_company(other_company).read(['variance'])
        b1.sudo().write({'variance_user_ids':[Command.link(self.manager.id)]})
        self.assertTrue(foreign.with_user(self.manager).with_company(other_company).read(['variance']))
        self.assertEqual(a2.company_id,self.review.company_id)
