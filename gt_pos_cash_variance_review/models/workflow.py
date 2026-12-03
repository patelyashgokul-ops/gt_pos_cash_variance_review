"""Investigation services. Public ORM writes never constitute workflow authority."""
import base64
import hashlib
import json
import math
import logging
from functools import wraps
from psycopg2 import OperationalError

from odoo import api, fields, models
from odoo.exceptions import AccessError, ValidationError, UserError, ConcurrencyError
from .foundation import PREFIX, Review as CapturedReview

ROOT = 'gt.pos.cash.variance'


def atomic(method):
    @wraps(method)
    def wrapped(self, *args, **kwargs):
        with self.env.cr.savepoint():
            return method(self, *args, **kwargs)
    return wrapped


def meaningful(value):
    if not isinstance(value, str) or len(value.strip()) < 5 or not any(c.isalnum() for c in value):
        raise ValidationError('Provide a meaningful explanation or review note (at least five characters).')
    return value.strip()


class Historical(models.AbstractModel):
    _name = ROOT + '.historical'
    _description = 'Protected investigation history'

    @api.model_create_multi
    def create(self, vals_list):
        raise AccessError('Use the controlled investigation actions.')

    def write(self, vals):
        raise AccessError('Submitted investigation history is immutable.')

    def unlink(self):
        raise AccessError('Investigation history cannot be deleted.')

    def copy(self, default=None):
        raise AccessError('Investigation history cannot be copied.')

    @api.model
    def _append(self, vals):
        return super(Historical, self.sudo().with_context({})).create(vals)


class Submission(models.Model):
    _name = ROOT + '.submission'
    _inherit = ROOT + '.historical'
    _description = 'Immutable investigation submission'
    _order = 'revision desc'
    _rec_name = 'revision'
    _revision_unique = models.Constraint('unique(review_id, revision)', 'Submission revision already exists.')
    review_id = fields.Many2one(ROOT, required=True, ondelete='restrict')
    company_id = fields.Many2one('res.company', required=True, ondelete='restrict')
    revision = fields.Integer(required=True)
    snapshot_id = fields.Many2one(ROOT + '.snapshot', required=True, ondelete='restrict')
    reason_id = fields.Many2one(ROOT + '.reason', required=True, ondelete='restrict')
    reason_code = fields.Char(required=True)
    reason_label = fields.Char(required=True)
    evidence_required = fields.Boolean()
    explanation = fields.Text(required=True)
    author_id = fields.Many2one('res.users', required=True, ondelete='restrict')
    submitted_at = fields.Datetime(required=True)
    evidence_ids = fields.Many2many(ROOT + '.evidence', 'gt_cvr_submission_evidence_rel', 'submission_id', 'evidence_id', string='Supporting evidence')
    recount_id = fields.Many2one(ROOT + '.recount', ondelete='restrict')
    fingerprint = fields.Char(required=True)


class Evidence(models.Model):
    _name = ROOT + '.evidence'
    _inherit = ROOT + '.historical'
    _description = 'Protected supporting evidence'
    review_id = fields.Many2one(ROOT, required=True, ondelete='restrict')
    company_id = fields.Many2one('res.company', required=True, ondelete='restrict')
    name = fields.Char(required=True)
    description = fields.Text(required=True)
    attachment_id = fields.Many2one('ir.attachment', required=True, ondelete='restrict')
    uploaded_by_id = fields.Many2one('res.users', required=True, ondelete='restrict')
    uploaded_at = fields.Datetime(required=True)
    checksum = fields.Char(required=True)


class Recount(models.Model):
    _name = ROOT + '.recount'
    _inherit = ROOT + '.historical'
    _description = 'Protected recount request and observation'
    _order = 'revision desc'
    _rec_name = 'revision'
    _revision_unique = models.Constraint('unique(review_id, revision)', 'Recount revision already exists.')
    review_id = fields.Many2one(ROOT, required=True, ondelete='restrict')
    company_id = fields.Many2one('res.company', required=True, ondelete='restrict')
    snapshot_id = fields.Many2one(ROOT + '.snapshot', required=True, ondelete='restrict')
    revision = fields.Integer(required=True)
    request_reason = fields.Text(required=True)
    instructions = fields.Text(required=True)
    requested_by_id = fields.Many2one('res.users', required=True, ondelete='restrict')
    requested_at = fields.Datetime(required=True)
    investigator_id = fields.Many2one('res.users', required=True, ondelete='restrict')
    outcome = fields.Selection([('verified', 'Original cash: custody verified'), ('documentation', 'Original count documentation review'), ('uncertain', 'Later count: custody unverified'), ('unavailable', 'Recount unavailable')])
    custody_notes = fields.Text()
    count_available = fields.Boolean()
    observed_cash = fields.Monetary()
    observed_difference = fields.Monetary(compute='_compute_difference')
    currency_id = fields.Many2one('res.currency', required=True, ondelete='restrict')
    counted_by_id = fields.Many2one('res.users', ondelete='restrict')
    submitted_at = fields.Datetime()
    notes = fields.Text()
    submission_id = fields.Many2one(ROOT + '.submission', ondelete='restrict')

    @api.depends('observed_cash', 'count_available', 'snapshot_id.expected')
    def _compute_difference(self):
        for rec in self:
            rec.observed_difference = rec.observed_cash - rec.snapshot_id.expected if rec.count_available else 0


class Event(models.Model):
    _name = ROOT + '.event'
    _inherit = ROOT + '.historical'
    _description = 'Append-only cash investigation event'
    _order = 'id desc'
    review_id = fields.Many2one(ROOT, required=True, ondelete='restrict')
    company_id = fields.Many2one('res.company', required=True, ondelete='restrict')
    event_type = fields.Char(required=True)
    previous_state = fields.Char()
    new_state = fields.Char()
    actor_id = fields.Many2one('res.users', required=True, ondelete='restrict')
    occurred_at = fields.Datetime(required=True)
    notes = fields.Text()
    snapshot_id = fields.Many2one(ROOT + '.snapshot', required=True, ondelete='restrict')
    submission_id = fields.Many2one(ROOT + '.submission', ondelete='restrict')
    recount_id = fields.Many2one(ROOT + '.recount', ondelete='restrict')


class Decision(models.Model):
    _name = ROOT + '.decision'
    _inherit = ROOT + '.historical'
    _description = 'Immutable manager decision'
    _order = 'id desc'
    review_id = fields.Many2one(ROOT, required=True, ondelete='restrict')
    company_id = fields.Many2one('res.company', required=True, ondelete='restrict')
    decision = fields.Selection([('approve', 'Approved'), ('reject', 'Rejected'), ('return', 'Returned'), ('reopen', 'Reopened'), ('recount', 'Recount requested')], required=True)
    notes = fields.Text(required=True)
    manager_id = fields.Many2one('res.users', required=True, ondelete='restrict')
    decided_at = fields.Datetime(required=True)
    submission_id = fields.Many2one(ROOT + '.submission', required=True, ondelete='restrict')
    snapshot_id = fields.Many2one(ROOT + '.snapshot', required=True, ondelete='restrict')
    recount_id = fields.Many2one(ROOT + '.recount', ondelete='restrict')


class Review(models.Model):
    _name = ROOT
    # Preserve Phase 1/2 database state codes and their established display labels.
    _inherit = [ROOT, 'mail.thread', 'mail.activity.mixin']
    owner_id = fields.Many2one('res.users', readonly=True, ondelete='restrict', string='Investigation owner')
    submission_id = fields.Many2one(ROOT + '.submission', readonly=True, ondelete='restrict', string='Current submitted revision')
    submission_ids = fields.One2many(ROOT + '.submission', 'review_id', string='Submitted revisions')
    submitted_reason_label = fields.Char(related='submission_id.reason_label', string='Submitted reason')
    submitted_reason_code = fields.Char(related='submission_id.reason_code', string='Submitted reason code')
    evidence_ids = fields.One2many(ROOT + '.evidence', 'review_id')
    recount_ids = fields.One2many(ROOT + '.recount', 'review_id')
    event_ids = fields.One2many(ROOT + '.event', 'review_id')
    decision_ids = fields.One2many(ROOT + '.decision', 'review_id')
    workflow_version = fields.Integer(readonly=True, default=0)

    def _persist(self, vals):
        return super(CapturedReview, self.sudo()).write(vals)

    def _lock(self):
        self.ensure_one()
        if not any(self.env.user.has_group(PREFIX+'group_'+r) for r in ('cashier','supervisor','manager')):
            raise AccessError('Investigation workflow permission required.')
        self.check_access('read')
        if self.company_id not in self.env.companies or self.env.user not in self.config_id.sudo().variance_user_ids:
            raise AccessError('Company and explicit store authorization required.')
        self.env.flush_all()
        self.env.cr.execute('SELECT id FROM gt_pos_cash_variance WHERE id=%s FOR UPDATE', [self.id])
        self.invalidate_recordset()
        self.check_access('read')
        # Phase 2 snapshots contain employee IDs, but predate frozen user links.
        # Preserve the first workflow-time resolution without rewriting the source.
        if self.snapshot_id and 'participant_users' not in json.loads(self.snapshot_id.provenance)['source']:
            if not self.event_ids.filtered(lambda e:e.event_type=='participant_user_links_preserved'):
                self._event('participant_user_links_preserved', notes=json.dumps(self._employee_users()))

    def _employee_users(self):
        employee_ids = self.participant_employee_ids or []
        if employee_ids and 'hr.employee' in self.env:
            return self.env['hr.employee'].sudo().with_context(active_test=False).browse(employee_ids).exists().mapped('user_id').ids
        return []

    def _manager(self, enforce_reviewer=True):
        if not self.env.user.has_group(PREFIX + 'group_manager'):
            raise AccessError('Variance manager permission required.')
        if enforce_reviewer and self.reviewer_id and self.reviewer_id != self.env.user:
            raise AccessError('Only the assigned reviewer may decide this investigation.')

    def _eligible(self, user, reviewer=False):
        user = user.sudo().exists()
        roles = ('manager',) if reviewer else ('cashier', 'supervisor', 'manager')
        if (len(user) != 1 or not user.active or self.company_id not in user.company_ids
                or user not in self.config_id.sudo().variance_user_ids
                or not any(user.has_group(PREFIX + 'group_' + r) for r in roles)):
            raise AccessError('Assignee must be active, qualified and authorized for this company and store.')
        if not reviewer and not any(user.has_group(PREFIX + 'group_' + r) for r in ('supervisor', 'manager')):
            if self.attribution != 'single' or self.cashier_user_id != user:
                raise AccessError('Shared and unknown cases require a supervisor or manager.')
        return user

    def _investigator(self, recount=False):
        user = self.env.user
        self._eligible(user)
        if self.owner_id and self.owner_id != user:
            raise AccessError('This investigation is assigned to another investigator.')
        if recount and self.recount_ids[:1].investigator_id != user:
            raise AccessError('Only the assigned recount investigator may respond.')

    def _event(self, kind, old=None, notes=None, recount=None):
        return self.env[ROOT + '.event']._append(dict(review_id=self.id, company_id=self.company_id.id,
            event_type=kind, previous_state=old or self.state, new_state=self.state,
            actor_id=self.env.uid, occurred_at=fields.Datetime.now(), notes=notes,
            snapshot_id=self.snapshot_id.id, submission_id=self.submission_id.id,
            recount_id=recount.id if recount else False))

    def _move(self, state, kind, notes=None, recount=None):
        old = self.state
        self._persist({'state': state, 'workflow_version': self.workflow_version + 1})
        self._event(kind, old, notes, recount)
        self._sync_activity()

    def _sync_activity(self):
        # Dedicated type distinguishes module tasks from user-created activities.
        activity_type = self.env.ref(PREFIX + 'activity_investigation')
        activities = self.env['mail.activity'].sudo().search([('res_model', '=', ROOT), ('res_id', '=', self.id), ('activity_type_id', '=', activity_type.id)])
        activities.unlink()
        target = self.reviewer_id if self.state == 'review' else self.recount_ids[:1].investigator_id if self.state == 'recount' else self.owner_id if self.state == 'explanation' else False
        if target:
            try:
                self._eligible(target, reviewer=self.state == 'review')
            except AccessError:
                self._event('investigation_assignment_required', notes='The previous assignee is no longer eligible. An authorized supervisor or manager must reassign this task.')
                return
            self.env['mail.activity'].sudo().with_context({}, mail_activity_quick_update=True).create(dict(res_model_id=self.env['ir.model']._get_id(ROOT),
                res_id=self.id, activity_type_id=activity_type.id, user_id=target.id,
                summary=dict(review='Cash investigation review required', recount='Cash recount requested', explanation='Cash explanation required')[self.state],
                date_deadline=fields.Date.context_today(self)))

    @atomic
    def action_assign(self, owner_id, reviewer_id=False):
        self._lock()
        if not any(self.env.user.has_group(PREFIX + 'group_' + r) for r in ('supervisor', 'manager')):
            raise AccessError('Store supervisor permission required.')
        if self.state not in ('explanation', 'review'):
            raise UserError('Assignment is unavailable in this state.')
        owner = self._eligible(self.env['res.users'].browse(owner_id))
        reviewer = self._eligible(self.env['res.users'].browse(reviewer_id), reviewer=True) if reviewer_id else False
        self._persist({'owner_id': owner.id, 'reviewer_id': reviewer.id if reviewer else False,
                       'workflow_version': self.workflow_version + 1})
        self._event('investigation_assigned')
        self._sync_activity()
        return True

    @atomic
    def action_upload_evidence(self, name, data, description):
        self._lock()
        self._investigator(recount=self.state == 'recount')
        if self.state not in ('explanation', 'recount'):
            raise UserError('Evidence preparation is unavailable in this state.')
        description = meaningful(description)
        if not isinstance(name, str) or not name.strip() or not isinstance(data, str):
            raise ValidationError('A filename and base64 document are required.')
        try:
            raw = base64.b64decode(data, validate=True)
        except (ValueError, TypeError) as error:
            raise ValidationError('Invalid document encoding.') from error
        if not raw or len(raw) > 20 * 1024 * 1024:
            raise ValidationError('Evidence must contain data and be at most 20 MB.')
        attachment = super(Attachment, self.env['ir.attachment'].sudo().with_context({}, image_no_postprocess=True)).create(dict(name=name.strip(),
            raw=raw, res_model=ROOT, res_id=self.id, company_id=self.company_id.id, public=False, access_token=False,
            type='binary', url=False, res_field=False))
        evidence = self.env[ROOT + '.evidence']._append(dict(review_id=self.id, company_id=self.company_id.id,
            name=name.strip(), description=description, attachment_id=attachment.id,
            uploaded_by_id=self.env.uid, uploaded_at=fields.Datetime.now(), checksum=hashlib.sha256(raw).hexdigest()))
        self._event('evidence_prepared', notes=description)
        return evidence.id

    def _validate_evidence(self, evidence_ids, required=False):
        evidence_ids = sorted(set(evidence_ids))
        evidence = self.env[ROOT + '.evidence'].browse(evidence_ids).exists()
        evidence.check_access('read')
        if set(evidence.ids) != set(evidence_ids) or any(e.review_id != self or e.company_id != self.company_id for e in evidence):
            raise AccessError('Evidence must belong to this investigation.')
        if required and not evidence:
            raise ValidationError('Supporting evidence is required.')
        for item in evidence.sudo():
            att = item.attachment_id
            if (not att.exists() or att.public or att.access_token or att.res_model != ROOT or att.res_id != self.id
                    or att.company_id != self.company_id or hashlib.sha256(att.raw).hexdigest() != item.checksum):
                raise ValidationError('Supporting evidence integrity check failed.')
        return evidence

    def _financial_integrity(self):
        snap = self.snapshot_id
        if not self.finalized or not snap or not snap.count_available or snap.review_id != self:
            raise ValidationError('A finalized reliable native financial snapshot is required.')
        session = self.session_id.sudo()
        if session.state != 'closed' or session.variance_status_receipt != 'complete':
            raise ValidationError('Capture issues must be resolved before investigation approval.')
        receipt = json.loads(session.variance_source or '{}')
        financial = {key: snap[key] for key in ('opening', 'net_cash_payments', 'cash_in', 'cash_out', 'expected', 'actual', 'count_available', 'tolerance', 'variance', 'absolute_variance')}
        fingerprint = hashlib.sha256(json.dumps(dict(financial, source=receipt.get('source'), attribution=snap.attribution), sort_keys=True, default=str).encode()).hexdigest()
        if fingerprint != snap.fingerprint or self.attribution != snap.attribution or self.participant_employee_ids != snap.participant_employee_ids:
            raise ValidationError('Original financial or attribution evidence is inconsistent.')

    def _submit(self, reason_id, explanation, evidence_ids, recount=None):
        self._financial_integrity()
        reason = self.env[ROOT + '.reason'].browse(reason_id).exists()
        reason.check_access('read')
        if len(reason) != 1 or not reason.active or (reason.company_id and reason.company_id != self.company_id):
            raise ValidationError('Choose an active reason in the investigation company or shared scope.')
        explanation = meaningful(explanation)
        evidence = self._validate_evidence(evidence_ids, reason.evidence_required or bool(recount and recount.outcome != 'unavailable'))
        values = dict(review_id=self.id, company_id=self.company_id.id, revision=max(self.submission_ids.mapped('revision'), default=0) + 1,
            snapshot_id=self.snapshot_id.id, reason_id=reason.id, reason_code=reason.code, reason_label=reason.name,
            evidence_required=reason.evidence_required, explanation=explanation, author_id=self.env.uid,
            submitted_at=fields.Datetime.now(), evidence_ids=[(6, 0, evidence.ids)], recount_id=recount.id if recount else False)
        values['fingerprint'] = hashlib.sha256(json.dumps(values, sort_keys=True, default=str).encode()).hexdigest()
        submission = self.env[ROOT + '.submission']._append(values)
        self._persist({'submission_id': submission.id, 'reason_id': reason.id, 'explanation': explanation})
        return submission

    @atomic
    def action_submit_explanation(self, reason_id, explanation, evidence_ids=None):
        self._lock()
        self._investigator()
        if self.state != 'explanation':
            raise UserError('An explanation is not currently requested.')
        latest_recount = self.recount_ids[:1]
        self._submit(reason_id, explanation, evidence_ids or [], latest_recount if latest_recount and latest_recount.submission_id else None)
        self._move('review', 'explanation_submitted')
        return True

    def _independent(self):
        user = self.env.user
        source = json.loads(self.snapshot_id.provenance)['source']
        participants = source.get('operators', []) + source.get('participant_users', [])
        baseline = self.event_ids.filtered(lambda e:e.event_type=='participant_user_links_preserved')[:1]
        if baseline:
            participants += json.loads(baseline.notes)
        employee_users = self._employee_users()
        if user == self.submission_id.author_id or user in (self.cashier_user_id | self.responsible_user_id) or user.id in participants + employee_users:
            raise AccessError('An independent manager must approve this investigation.')

    @atomic
    def action_decide(self, decision, notes, submission_id, snapshot_id, version, investigator_id=False, instructions=False):
        self._lock()
        self._manager(enforce_reviewer=decision != 'reopen')
        notes = meaningful(notes)
        required_state = 'rejected' if decision == 'reopen' else 'review'
        if decision not in ('approve', 'reject', 'return', 'reopen', 'recount') or self.state != required_state:
            raise UserError('This decision is unavailable in the current state.')
        if (self.submission_id.id != submission_id or self.snapshot_id.id != snapshot_id or self.workflow_version != version):
            raise UserError('The investigation changed. Reload and review the latest revision.')
        self._eligible(self.env.user, reviewer=True)
        recount = self.recount_ids[:1]
        if decision == 'approve':
            self._financial_integrity()
            self._independent()
            sub = self.submission_id
            if not sub or sub.snapshot_id != self.snapshot_id or sub != self.submission_ids[:1]:
                raise ValidationError('The latest complete submission must be reviewed.')
            meaningful(sub.explanation)
            self._validate_evidence(sub.evidence_ids.ids, sub.evidence_required)
            if recount and (not recount.submission_id or sub.recount_id != recount):
                raise ValidationError('The latest recount response must be reviewed.')
            if recount:
                self._validate_evidence(recount.submission_id.evidence_ids.ids,
                    recount.outcome != 'unavailable' or recount.submission_id.evidence_required)
            values = dict(review_id=self.id, company_id=self.company_id.id, revision=sub.revision,
                snapshot_id=sub.snapshot_id.id, reason_id=sub.reason_id.id, reason_code=sub.reason_code,
                reason_label=sub.reason_label, evidence_required=sub.evidence_required,
                explanation=sub.explanation, author_id=sub.author_id.id, submitted_at=sub.submitted_at,
                evidence_ids=[(6, 0, sorted(sub.evidence_ids.ids))], recount_id=sub.recount_id.id)
            if hashlib.sha256(json.dumps(values, sort_keys=True, default=str).encode()).hexdigest() != sub.fingerprint:
                raise ValidationError('Submission integrity check failed.')
        if decision == 'recount':
            if recount and not recount.submission_id:
                raise UserError('An active recount request already exists.')
            investigator = self._eligible(self.env['res.users'].browse(investigator_id))
            recount = self.env[ROOT + '.recount']._append(dict(review_id=self.id, company_id=self.company_id.id,
                snapshot_id=self.snapshot_id.id, revision=max(self.recount_ids.mapped('revision'), default=0) + 1,
                request_reason=notes, instructions=meaningful(instructions), requested_by_id=self.env.uid,
                requested_at=fields.Datetime.now(), investigator_id=investigator.id, currency_id=self.currency_id.id))
            self._persist({'owner_id': investigator.id})
        self.env[ROOT + '.decision']._append(dict(review_id=self.id, company_id=self.company_id.id,
            decision=decision, notes=notes, manager_id=self.env.uid, decided_at=fields.Datetime.now(),
            submission_id=submission_id, snapshot_id=snapshot_id, recount_id=recount.id))
        if decision == 'approve':
            self._persist({'approved_by_id': self.env.uid, 'approved_at': fields.Datetime.now()})
        self._move({'approve':'approved', 'reject':'rejected', 'return':'explanation', 'reopen':'explanation', 'recount':'recount'}[decision],
            {'approve':'investigation_approved', 'reject':'investigation_rejected', 'return':'review_returned', 'reopen':'rejected_investigation_reopened', 'recount':'recount_requested'}[decision], notes, recount)
        return True

    @atomic
    def action_submit_recount(self, outcome, explanation, reason_id, evidence_ids=None, observed_cash=None, custody_notes=None, currency_id=None):
        self._lock()
        self._investigator(recount=True)
        recount = self.recount_ids[:1]
        if self.state != 'recount' or not recount or recount.submission_id:
            raise UserError('No active recount request is available.')
        if outcome not in ('verified', 'documentation', 'uncertain', 'unavailable'):
            raise ValidationError('Choose the recount outcome.')
        if currency_id != self.currency_id.id:
            raise ValidationError('Recount currency must match the original snapshot.')
        available = observed_cash is not None
        if outcome != 'unavailable' and not available:
            raise ValidationError('An explicit observed cash amount is required; zero is valid.')
        if available and (isinstance(observed_cash, bool) or not isinstance(observed_cash, (int, float)) or not math.isfinite(observed_cash) or observed_cash < 0):
            raise ValidationError('Observed cash must be finite and non-negative.')
        if outcome == 'unavailable' and available:
            raise ValidationError('An unavailable recount cannot contain an observed amount.')
        if outcome == 'verified':
            custody_notes = meaningful(custody_notes)
        # One controlled completion of a protected request, in the same transaction.
        with self.env.cr.savepoint():
            super(Historical, recount.sudo()).write(dict(outcome=outcome, custody_notes=custody_notes,
                count_available=available, observed_cash=observed_cash if available else 0,
                counted_by_id=self.env.uid, submitted_at=fields.Datetime.now(), notes=meaningful(explanation)))
            submission = self._submit(reason_id, explanation, evidence_ids or [], recount)
            super(Historical, recount.sudo()).write({'submission_id': submission.id})
            self._move('review', 'recount_submitted', explanation, recount)
        return True

    def action_open_workflow(self):
        self._lock()
        return {'type': 'ir.actions.act_window', 'name': 'Cash Investigation', 'res_model': ROOT + '.wizard',
            'view_mode': 'form', 'target': 'new', 'context': dict(default_review_id=self.id,
            default_submission_id=self.submission_id.id, default_snapshot_id=self.snapshot_id.id,
            default_version=self.workflow_version, default_currency_id=self.currency_id.id,
            default_operation=self.env.context.get('default_operation'))}

    def _capture_locked(self, session, payment_method_closing=None, _data=None):
        result = super()._capture_locked(session, payment_method_closing, _data)
        if result.get('created'):
            review = result['review']
            review._event('variance_captured')
            review._event('financial_snapshot_created')
        return result

    def _source_data(self, session, payment_method_closing=None):
        data = super()._source_data(session, payment_method_closing)
        if data.get('supported'):
            source = data['source']
            users = list(source.get('operators', []))
            if source.get('employees') and 'hr.employee' in self.env:
                users += self.env['hr.employee'].sudo().with_context(active_test=False).browse(source['employees']).exists().mapped('user_id').ids
            source['participant_users'] = sorted(set(users))
        return data


PROTECTED_MODELS = {ROOT, *(ROOT + '.' + suffix for suffix in ('submission', 'evidence', 'recount', 'event', 'decision', 'snapshot'))}


class Attachment(models.Model):
    _inherit = 'ir.attachment'

    @api.model_create_multi
    def create(self, vals_list):
        if any(vals.get('res_model', self.env.context.get('default_res_model')) in PROTECTED_MODELS for vals in vals_list):
            raise AccessError('Use the controlled evidence upload action.')
        return super().create(vals_list)

    def write(self, vals):
        if vals.get('res_model') in PROTECTED_MODELS or any(a.res_model in PROTECTED_MODELS for a in self.sudo()):
            raise AccessError('Cash investigation evidence cannot be changed or reassigned.')
        return super().write(vals)

    def unlink(self):
        if any(a.res_model in PROTECTED_MODELS for a in self.sudo()):
            raise AccessError('Cash investigation evidence cannot be deleted.')
        return super().unlink()

    def copy(self, default=None):
        if any(a.res_model in PROTECTED_MODELS for a in self.sudo()):
            raise AccessError('Use the controlled evidence upload action.')
        return super().copy(default)

    def _can_return_content(self, field_name=None, access_token=None):
        if self.sudo().res_model in PROTECTED_MODELS:
            self.sudo(False).check_access('read')
            return True
        return super()._can_return_content(field_name, access_token)


class Binary(models.AbstractModel):
    _inherit = 'ir.binary'

    def _find_record(self, xmlid=None, res_model='ir.attachment', res_id=None, access_token=None, field=None):
        # Native limited-field tokens are checked before _can_return_content.
        resolved = self.env.ref(xmlid, False) if xmlid else None
        if (resolved and resolved._name == 'ir.attachment') or (res_model == 'ir.attachment' and res_id):
            attachment = resolved or self.env['ir.attachment'].browse(int(res_id))
            if attachment.sudo().exists() and attachment.sudo().res_model in PROTECTED_MODELS:
                attachment.sudo(False).check_access('read')
                access_token = None
        return super()._find_record(xmlid=xmlid, res_model=res_model, res_id=res_id, field=field, access_token=access_token)


class Reason(models.Model):
    _inherit = ROOT + '.reason'
    _scope_code_unique = models.Constraint('UNIQUE NULLS NOT DISTINCT (company_id, code)', 'Reason code must be unique within its company or shared scope.')

    @api.constrains('name', 'code')
    def _check_reason_text(self):
        for reason in self:
            if not reason.name.strip() or not reason.code.strip():
                raise ValidationError('Reason name and code cannot be blank.')

    def write(self, vals):
        if 'company_id' in vals and self.env[ROOT + '.submission'].sudo().search_count([('reason_id', 'in', self.ids)]):
            if any(r.company_id.id != vals['company_id'] for r in self):
                raise ValidationError('Historical reason scope cannot be changed.')
        return super().write(vals)


class Session(models.Model):
    _inherit = 'pos.session'

    def _sync_capture_activity(self):
        kind = self.env.ref(PREFIX+'activity_capture_issue')
        activities = self.env['mail.activity'].sudo().search([('res_model','=','pos.session'),('res_id','=',self.id),('activity_type_id','=',kind.id)])
        activities.unlink()
        if self.sudo().variance_status_receipt == 'issue':
            users = self.config_id.sudo().variance_user_ids.filtered(lambda u: u.active and
                self.company_id in u.company_ids and any(u.has_group(PREFIX+'group_'+r) for r in ('manager','supervisor'))).sorted('id')
            if users:
                self.env['mail.activity'].sudo().with_context({}, mail_activity_quick_update=True).create(dict(
                    res_model_id=self.env['ir.model']._get_id('pos.session'),res_id=self.id,
                    activity_type_id=kind.id,user_id=users[0].id,summary='Cash capture issue requires investigation',date_deadline=fields.Date.context_today(self)))

    def close_session_from_ui(self, payment_method_closing=None):
        result = super().close_session_from_ui(payment_method_closing)
        if result.get('status') and self.sudo().variance_status_receipt:
            # A notification failure must not change native closing behavior.
            try:
                with self.env.cr.savepoint():
                    self._sync_capture_activity()
            except (ConcurrencyError, OperationalError):
                raise
            except Exception:
                logging.getLogger(__name__).exception('Unable to schedule capture issue activity for session %s', self.id)
        return result

    def _variance_finalize(self, data):
        result = super()._variance_finalize(data)
        if result:
            review = self.env[ROOT].sudo().search([('session_id', '=', self.id)], limit=1)
            if review.state == 'explanation' and not review.owner_id:
                users = self.config_id.sudo().variance_user_ids.filtered('active').sorted('id')
                owners = users.filtered(lambda u: any(u.has_group(PREFIX+'group_'+r) for r in ('supervisor','manager')))
                if (review.attribution == 'single' and review.cashier_user_id in users
                        and review.cashier_user_id.has_group(PREFIX+'group_cashier')):
                    owners = review.cashier_user_id | owners
                operators = data['source'].get('operators', []) + data['source'].get('participant_users', [])
                candidates = users.filtered(lambda u: u.has_group(PREFIX+'group_manager') and u.id not in operators and u != owners[:1])
                review._persist({'owner_id':owners[:1].id, 'reviewer_id':candidates[:1].id})
                if owners:
                    review._event('investigation_assigned', notes='Initial assignment to explicitly authorized store users; approval remains independent.')
                else:
                    review._event('investigation_assignment_required', notes='No eligible authorized investigator is available; investigation remains pending explanation.')
                review._sync_activity()
        return result

    def action_retry_variance_capture(self):
        result = super().action_retry_variance_capture()
        review = self.env[ROOT].search([('session_id', '=', self.id)], limit=1)
        if review:
            review._event('capture_recovery_attempted')
            review._event('capture_recovery_completed')
        self._sync_capture_activity()
        return result


class Wizard(models.TransientModel):
    _name = ROOT + '.wizard'
    _description = 'Controlled cash investigation action'
    review_id = fields.Many2one(ROOT, required=True, readonly=True)
    submission_id = fields.Many2one(ROOT + '.submission', readonly=True)
    snapshot_id = fields.Many2one(ROOT + '.snapshot', readonly=True)
    version = fields.Integer(readonly=True)
    operation = fields.Selection([('assign', 'Assign investigation'), ('upload', 'Prepare evidence'), ('submit', 'Submit explanation'), ('approve', 'Approve investigation'), ('reject', 'Reject investigation'), ('return', 'Return for explanation'), ('reopen', 'Reopen rejected investigation'), ('recount', 'Request recount'), ('count', 'Submit recount')], required=True, readonly=True)
    owner_id = fields.Many2one('res.users')
    reviewer_id = fields.Many2one('res.users')
    reason_id = fields.Many2one(ROOT + '.reason')
    notes = fields.Text(string='Explanation / review notes')
    instructions = fields.Text()
    evidence_ids = fields.Many2many(ROOT + '.evidence', 'gt_cvr_wizard_evidence_rel', 'wizard_id', 'evidence_id')
    filename = fields.Char()
    document = fields.Binary(attachment=False)
    outcome = fields.Selection([('verified', 'Original cash: custody verified'), ('documentation', 'Count documentation review'), ('uncertain', 'Later count: custody unverified'), ('unavailable', 'Recount unavailable')])
    count_available = fields.Boolean(string='Observed amount available')
    observed_cash = fields.Monetary()
    currency_id = fields.Many2one('res.currency', readonly=True)
    custody_notes = fields.Text()

    def action_execute(self):
        self.ensure_one()
        self.check_access('write')
        review = self.review_id
        if self.operation == 'assign':
            review.action_assign(self.owner_id.id, self.reviewer_id.id)
        elif self.operation == 'upload':
            review.action_upload_evidence(self.filename, self.document.to_base64() if self.document else False, self.notes)
        elif self.operation == 'submit':
            review.action_submit_explanation(self.reason_id.id, self.notes, self.evidence_ids.ids)
        elif self.operation == 'count':
            review.action_submit_recount(self.outcome, self.notes, self.reason_id.id, self.evidence_ids.ids,
                self.observed_cash if self.count_available else None, self.custody_notes, self.currency_id.id)
        else:
            review.action_decide(self.operation, self.notes, self.submission_id.id, self.snapshot_id.id, self.version,
                self.owner_id.id, self.instructions)
        return {'type': 'ir.actions.act_window_close'}
