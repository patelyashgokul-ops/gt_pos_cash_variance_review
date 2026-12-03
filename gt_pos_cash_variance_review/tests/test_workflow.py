"""Phase 3 acceptance with real native closing and non-administrator actors."""
import base64
from unittest.mock import patch

from odoo import Command
from odoo.tests import tagged
from odoo.exceptions import AccessError, ValidationError, UserError
from .common import CashVarianceCase
from ..models.foundation import Review as CaptureReview
from ..models.workflow import ROOT, PREFIX


@tagged('post_install', '-at_install')
class TestWorkflow(CashVarianceCase):
    def setUp(self):
        super().setUp()
        self.investigator = self.scoped_user('supervisor', 'phase3_investigator')
        self.manager = self.scoped_user('manager', 'phase3_manager')
        self.other_manager = self.scoped_user('manager', 'phase3_other_manager')
        self.cashier = self.scoped_user('cashier', 'phase3_cashier')
        self.auditor = self.scoped_user('auditor', 'phase3_auditor')
        self.config.sudo().variance_tolerance = 5
        self.order(1000)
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
        # Attribution fixture represents capture of reliably shared participation.
        super(CaptureReview, self.review).write({'attribution':'shared'})
        from ..models.foundation import Snapshot
        super(Snapshot, self.review.snapshot_id).write({'attribution':'shared'})
        # Recompute immutable-source fixture digest consistently for this security test.
        self._sync_fixture_fingerprint()
        self.submit()
        self.assertFalse(self.review.cashier_user_id)
        self.assertEqual(self.review.state,'review')

    def _sync_fixture_fingerprint(self):
        import hashlib, json
        from ..models.foundation import Snapshot
        s=self.review.snapshot_id
        source=json.loads(self.session.sudo().variance_source)['source']
        financial={k:s[k] for k in ('opening','net_cash_payments','cash_in','cash_out','expected','actual','count_available','tolerance','variance','absolute_variance')}
        super(Snapshot,s).write({'fingerprint':hashlib.sha256(json.dumps(dict(financial,source=source,attribution=s.attribution),sort_keys=True,default=str).encode()).hexdigest()})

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
        super(CaptureReview,self.review).write({'cashier_user_id':self.manager.id})
        with self.assertRaises(AccessError): self.decide()

    def test_t100_shared_participant_manager(self):
        self.submit()
        import json
        from ..models.foundation import Snapshot
        snap=self.review.snapshot_id
        provenance=json.loads(snap.provenance); provenance['source']['operators'].append(self.manager.id)
        super(Snapshot,snap).write({'provenance':json.dumps(provenance)})
        with self.assertRaises(AccessError): self.decide()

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
        with self.assertRaises(AccessError): evidence.attachment_id.with_user(self.cashier).read(['datas'])

    def test_t133_attachment_foreign_company(self):
        other=self.env['res.company'].sudo().create({'name':'Foreign attachment company'})
        user=self.scoped_user('manager','foreign_attachment',stores=False,company=other)
        att=self.env[ROOT+'.evidence'].browse(self.evidence()).attachment_id
        with self.assertRaises(AccessError): att.with_user(user).read(['datas'])

    def test_t134_attachment_foreign_store(self):
        user=self.scoped_user('manager','foreign_store_attachment',stores=False)
        att=self.env[ROOT+'.evidence'].browse(self.evidence()).attachment_id
        with self.assertRaises(AccessError): att.with_user(user).read(['datas'])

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
        self.submit()
        self.review.with_user(self.manager).action_assign(self.investigator.id)
        self.assertEqual(self.review.state,'review')
        self.assertFalse(self.review.approved_at)

    def test_custody_requires_evidence_and_notes(self):
        self.request()
        with self.assertRaises(ValidationError):
            self.case.action_submit_recount('verified','Original bag was counted.',self.reason.id,[],975,' ',self.review.currency_id.id)

    def test_reason_code_unique(self):
        with self.assertRaises(Exception), self.env.cr.savepoint():
            self.env[ROOT+'.reason'].sudo().create({'name':'Duplicate shared code','code':self.reason.code})

    def test_evidence_generic_upload_blocked(self):
        with self.assertRaises(AccessError):
            self.env['ir.attachment'].sudo().create({'name':'Bypass','res_model':ROOT,'res_id':self.review.id,'datas':base64.b64encode(b'forged')})

    def test_reviewer_assignment_enforced(self):
        self.submit()
        with self.assertRaises(AccessError): self.decide(user=self.other_manager)
