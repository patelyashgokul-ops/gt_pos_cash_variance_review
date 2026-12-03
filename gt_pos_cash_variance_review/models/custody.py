"""Contemporaneous, independently witnessed named-user drawer custody.

These are authenticated operational attestations with immutable documents and
source consistency checks. They are not a hardware proof of physical access.
Native closing is never blocked when this optional evidence is incomplete.
"""
import base64
import hashlib
import json
from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError, ConcurrencyError
from psycopg2.errors import UniqueViolation
from .foundation import PREFIX
from .workflow import atomic, meaningful, PROTECTED_MODELS

ROOT = 'gt.pos.cash.custody'
PROTECTED_MODELS.update({ROOT, ROOT + '.event'})
ROLES = ','.join(PREFIX + 'group_' + r for r in ('cashier', 'supervisor', 'manager', 'auditor'))


class Config(models.Model):
    _inherit = 'pos.config'
    variance_custody_enabled = fields.Boolean(string='Document Exclusive Drawer Custody', default=False,
        help='Optional named-user acceptance and independent opening/closing witnesses with supporting documents. Incomplete evidence remains unknown/shared.')

    def _check_variance_config(self, vals):
        if 'variance_custody_enabled' in vals or 'default_variance_custody_enabled' in self.env.context:
            if not self.env.su and not self.env.user.has_group(PREFIX + 'group_config'):
                raise AccessError('Variance configuration administrator required.')
        return super()._check_variance_config(vals)

    def write(self, vals):
        if {'company_id','currency_id'}.intersection(vals):
            self.check_access('write')
            if self.env[ROOT].sudo().search_count([('config_id','in',self.ids)]):
                raise ValidationError('Registers with custody history cannot change company or currency.')
        return super().write(vals)


class Custody(models.Model):
    _name = ROOT
    _description = 'Documented POS drawer custody'
    _rec_name = 'drawer_label'
    _order = 'id desc'
    _session_unique = models.Constraint('unique(session_id)', 'One custody declaration per session; interrupted custody cannot be restarted.')
    session_id = fields.Many2one('pos.session', required=True, ondelete='restrict', readonly=True)
    config_id = fields.Many2one('pos.config', required=True, ondelete='restrict', readonly=True)
    company_id = fields.Many2one('res.company', required=True, ondelete='restrict', readonly=True)
    custodian_id = fields.Many2one('res.users', required=True, ondelete='restrict', readonly=True)
    cashier_label = fields.Char(required=True, readonly=True)
    drawer_label = fields.Char(required=True, readonly=True)
    state = fields.Selection([('proposed','Awaiting Cashier Acceptance'),('active','Custody Accepted'),
        ('declared','Awaiting Closing Witness'),('witnessed','Closing Witnessed'),('interrupted','Interrupted / Unverified')], required=True, readonly=True)
    session_state = fields.Selection(related='session_id.state',readonly=True)
    opening_fingerprint = fields.Char(required=True, readonly=True)
    closing_fingerprint = fields.Char(readonly=True)
    event_ids = fields.One2many(ROOT + '.event', 'custody_id', string='Signed custody history', readonly=True)

    @api.model_create_multi
    def create(self, vals_list):
        raise AccessError('Use authenticated custody actions.')

    def write(self, vals):
        raise AccessError('Custody history cannot be edited.')

    def unlink(self):
        raise AccessError('Custody history cannot be deleted.')

    def copy(self, default=None):
        raise AccessError('Custody history cannot be copied.')

    def _persist(self, vals):
        return super(Custody, self.sudo().with_context({})).write(vals)

    @api.model
    def _authorize_session(self, session, witness=False):
        session.ensure_one(); session.check_access('read')
        user = self.env.user
        if (session.company_id not in self.env.companies or not user.active or
                user not in session.config_id.sudo().variance_user_ids):
            raise AccessError('Active company and explicit store authorization required.')
        roles = ('supervisor','manager') if witness else ('cashier','supervisor','manager')
        if not any(user.has_group(PREFIX+'group_'+role) for role in roles):
            raise AccessError('Authorized custody role required.')

    def _lock(self):
        self.ensure_one(); self.check_access('read')
        self._authorize_session(self.session_id)
        self.env.flush_all()
        self.env.cr.execute('SELECT id FROM pos_session WHERE id=%s FOR UPDATE', [self.session_id.id])
        self.env.cr.execute('SELECT id FROM gt_pos_cash_custody WHERE id=%s FOR UPDATE', [self.id])
        self.invalidate_recordset(); self.session_id.invalidate_recordset()
        if self.session_id.state != 'opened':
            raise UserError('Custody statements must be recorded before native session closing.')

    @api.model
    def _opening_token(self, session):
        if session.order_ids:
            raise UserError('Opening custody must be accepted before the first order, including cancelled orders.')
        cash = session.payment_method_ids.filtered(lambda p:p.type=='cash')
        if len(cash)!=1 or not session.bank_statement_id:
            raise UserError('One native cash method and statement are required.')
        journal=cash.sudo().journal_id
        for line in session.sudo().bank_statement_line_ids:
            counterpart=line.move_id.line_ids.account_id-journal.default_account_id
            if len(counterpart)!=1 or counterpart not in (journal.profit_account_id | journal.loss_account_id):
                raise UserError('Opening custody must precede cash movements.')
        value={'session':session.id,'company':session.company_id.id,'config':session.config_id.id,
            'currency':session.currency_id.id,'method':cash.id,'statement':session.bank_statement_id.id,
            'expected':session.get_closing_control_data()['default_cash_details']['amount']}
        return self._digest(value)

    @api.model
    def _closing_token(self, session):
        """Token of native pre-accounting operations; no client financial input."""
        orders=session.sudo().order_ids.sorted('id')
        if any(o.state=='draft' for o in orders):
            raise UserError('Complete or cancel draft orders before the closing custody declaration.')
        value={'session':session.id,'company':session.company_id.id,'config':session.config_id.id,
            'currency':session.currency_id.id,'methods':sorted(session.payment_method_ids.ids),
            'statement':session.bank_statement_id.id,'opening':session.opening_balance,
            'orders':[(o.id,o.state,o.user_id.id,o.employee_id.id if 'employee_id' in o._fields else False,
                       o.amount_total,o.amount_return) for o in orders],
            'payments':[(p.id,p.pos_order_id.id,p.payment_method_id.id,p.amount) for p in orders.payment_ids.sorted('id')],
            'lines':[(l.id,l.amount,l.foreign_currency_id.id,sorted(l.move_id.line_ids.account_id.ids),l.create_uid.id,l.write_uid.id)
                     for l in session.sudo().bank_statement_line_ids.sorted('id')],
            'employees':sorted(session.sudo().logged_employee_ids.ids) if 'logged_employee_ids' in session._fields else []}
        return self._digest(value)

    @api.model
    def _digest(self, value):
        return hashlib.sha256(json.dumps(value,sort_keys=True,default=str).encode()).hexdigest()

    def _append(self, operation, notes, name=None, data=None):
        values=dict(custody_id=self.id,company_id=self.company_id.id,config_id=self.config_id.id,
            actor_id=self.env.uid,occurred_at=fields.Datetime.now(),operation=operation,notes=meaningful(notes))
        if operation in ('propose','declare','witness'):
            if not isinstance(name,str) or not name.strip() or not isinstance(data,str):
                raise ValidationError('A supporting custody document is required.')
            try:raw=base64.b64decode(data,validate=True)
            except (ValueError,TypeError) as error:raise ValidationError('Invalid document encoding.') from error
            if not raw or len(raw)>20*1024*1024:raise ValidationError('Evidence must contain data and be at most 20 MB.')
            # Bypass only the generic upload guard after authenticated role/state
            # checks, with a fixed private owner. Never accept an attachment ID.
            from .workflow import Attachment
            attachment=super(Attachment,self.env['ir.attachment'].sudo().with_context({},image_no_postprocess=True)).create(
                dict(name=name.strip(),raw=raw,res_model=ROOT,res_id=self.id,company_id=self.company_id.id,
                     public=False,access_token=False,type='binary',url=False,res_field=False))
            values.update(attachment_id=attachment.id,checksum=hashlib.sha256(raw).hexdigest())
        return super(CustodyEvent,self.env[ROOT+'.event'].sudo().with_context({})).create(values)

    @api.model
    def action_propose(self, session_id, custodian_id, drawer_label, notes, filename, data):
        try:
            return self._propose(session_id,custodian_id,drawer_label,notes,filename,data)
        except UniqueViolation as error:
            if error.diag.constraint_name=='gt_pos_cash_custody_session_unique':
                raise ConcurrencyError('Concurrent custody proposal requires a transaction retry.') from error
            raise

    @api.model
    @atomic
    def _propose(self, session_id, custodian_id, drawer_label, notes, filename, data):
        session=self.env['pos.session'].browse(session_id).exists()
        self._authorize_session(session,witness=True)
        self.env.flush_all();self.env.cr.execute('SELECT id FROM pos_session WHERE id=%s FOR UPDATE',[session.id])
        session.invalidate_recordset()
        if session.state!='opened' or not session.config_id.variance_enabled or not session.config_id.variance_custody_enabled:
            raise UserError('Enable custody documentation and open the native session first.')
        if self.sudo().search_count([('session_id','=',session.id)]):raise UserError('Custody history already exists for this session.')
        user=self.env['res.users'].sudo().browse(custodian_id).exists()
        if (len(user)!=1 or user==self.env.user or not user.active or session.company_id not in user.company_ids
                or user not in session.config_id.sudo().variance_user_ids or not user.has_group(PREFIX+'group_cashier')):
            raise AccessError('Choose a different active named cashier authorized for this company and store.')
        label=meaningful(drawer_label)
        token=self._opening_token(session)
        record=super(Custody,self.sudo().with_context({})).create(dict(session_id=session.id,config_id=session.config_id.id,
            company_id=session.company_id.id,custodian_id=user.id,cashier_label=user.display_name,
            drawer_label=label,state='proposed',opening_fingerprint=token))
        record.with_user(self.env.user)._append('propose',notes,filename,data)
        return record.id

    @atomic
    def action_record(self, operation, notes, filename=None, data=None):
        self._lock()
        if operation not in ('accept','declare','witness','interrupt'):raise ValidationError('Unsupported custody action.')
        if operation in ('accept','declare'):
            if self.custodian_id!=self.env.user:raise AccessError('The named cashier must sign using their own authenticated account.')
        else:
            if self.custodian_id!=self.env.user:self._authorize_session(self.session_id,witness=True)
            if operation=='witness' and self.custodian_id==self.env.user:raise AccessError('An independent supervisor must witness closing custody.')
        required={'accept':'proposed','declare':'active','witness':'declared'}
        if operation!='interrupt' and self.state!=required[operation]:raise UserError('Custody changed. Reload the current statement.')
        if self.state=='interrupted':raise UserError('Interrupted custody cannot be restored for this session.')
        vals={}
        if operation=='accept':
            if self._opening_token(self.session_id)!=self.opening_fingerprint:raise ValidationError('Opening evidence changed; exclusive custody is unavailable.')
            vals['state']='active'
        elif operation=='declare':vals.update(state='declared',closing_fingerprint=self._closing_token(self.session_id))
        elif operation=='witness':
            if self._closing_token(self.session_id)!=self.closing_fingerprint:raise ValidationError('Native operations changed since the cashier declaration; record interruption.')
            vals['state']='witnessed'
        else:vals['state']='interrupted'
        self._append(operation,notes,filename,data);self._persist(vals)
        return True

    def action_open_statement(self):
        self.ensure_one();self.check_access('read')
        return {'type':'ir.actions.act_window','res_model':ROOT+'.wizard','view_mode':'form','views':[(False,'form')],
            'target':'new','context':{'default_custody_id':self.id,'default_session_id':self.session_id.id}}


class CustodyEvent(models.Model):
    _name = ROOT+'.event'
    _description = 'Immutable authenticated drawer custody statement'
    _order = 'id'
    custody_id=fields.Many2one(ROOT,required=True,readonly=True,ondelete='restrict')
    company_id=fields.Many2one('res.company',required=True,readonly=True,ondelete='restrict')
    config_id=fields.Many2one('pos.config',required=True,readonly=True,ondelete='restrict')
    actor_id=fields.Many2one('res.users',required=True,readonly=True,ondelete='restrict')
    occurred_at=fields.Datetime(required=True,readonly=True)
    operation=fields.Selection([('propose','Opening Witness'),('accept','Cashier Accepted'),('declare','Cashier Closing Declaration'),
        ('witness','Independent Closing Witness'),('interrupt','Custody Interrupted')],required=True,readonly=True)
    notes=fields.Text(required=True,readonly=True)
    attachment_id=fields.Many2one('ir.attachment',readonly=True,ondelete='restrict')
    checksum=fields.Char(readonly=True)

    @api.model_create_multi
    def create(self, vals_list):raise AccessError('Use authenticated custody statements.')
    def write(self, vals):raise AccessError('Custody statements are immutable.')
    def unlink(self):raise AccessError('Custody statements cannot be deleted.')
    def copy(self, default=None):raise AccessError('Custody statements cannot be copied.')


class Session(models.Model):
    _inherit='pos.session'
    variance_custody_ids=fields.One2many(ROOT,'session_id',string='Drawer Custody',groups=ROLES)

    def write(self, vals):
        if {'config_id','company_id','currency_id'}.intersection(vals):
            self.check_access('write')
            if self.env[ROOT].sudo().search_count([('session_id','in',self.ids)]):
                raise ValidationError('Sessions with custody history cannot be reassigned.')
        return super().write(vals)

    def action_open_custody(self):
        self.ensure_one();self.env[ROOT]._authorize_session(self)
        records=self.env[ROOT].search([('session_id','=',self.id)])
        if records:return {'type':'ir.actions.act_window','res_model':ROOT,'res_id':records.id,'view_mode':'form','views':[(False,'form')]}
        self.env[ROOT]._authorize_session(self,witness=True)
        return {'type':'ir.actions.act_window','res_model':ROOT+'.wizard','view_mode':'form','views':[(False,'form')],
            'target':'new','context':{'default_session_id':self.id,'default_operation':'propose'}}


class Review(models.Model):
    _inherit='gt.pos.cash.variance'
    custody_id=fields.Many2one(ROOT,string='Original Drawer Custody',compute='_compute_custody',readonly=True)

    @api.depends('snapshot_id.provenance')
    def _compute_custody(self):
        for review in self:
            source=json.loads(review.snapshot_id.provenance or '{}').get('source',{})
            review.custody_id=source.get('custody',{}).get('id',False)

    def _attribution_data(self, session, orders):
        result=super()._attribution_data(session,orders)
        cash=session.payment_method_ids.filtered(lambda p:p.type=='cash')
        movement_users=set()
        if len(cash)==1:
            journal=cash.sudo().journal_id
            for line in session.sudo().bank_statement_line_ids:
                counterpart=line.move_id.line_ids.account_id-journal.default_account_id
                if counterpart==journal.suspense_account_id:
                    movement_users.update([line.create_uid.id,line.write_uid.id])
        result['operators']=sorted(set(result['operators']) | movement_users)
        if len(result['operators'])>1:result['attribution']='shared'
        record=self.env[ROOT].sudo().search([('session_id','=',session.id)],limit=1)
        if not record:return result
        events=record.event_ids.sorted('id')
        source={'id':record.id,'drawer':record.drawer_label,'custodian':record.custodian_id.id,
            'cashier_label':record.cashier_label,'state':record.state,
            'events':[{'id':e.id,'operation':e.operation,'actor':e.actor_id.id,'at':str(e.occurred_at),
                       'checksum':e.checksum or False,'notes':e.notes} for e in events],
            'verified':False,'movement_users':sorted(movement_users),
            'basis':'Authenticated two-party contemporaneous custody statements; no hardware guarantee'}
        result['custody']=source
        if record.config_id!=session.config_id or record.company_id!=session.company_id:
            return result
        # Native participation can invalidate a declaration, never create one.
        if result['attribution']=='shared':return result
        if record.state!='witnessed':return result
        if [e.operation for e in events]!=['propose','accept','declare','witness']:return result
        user=record.custodian_id
        if (not user.active or session.company_id not in user.company_ids or session.env.uid!=user.id
                or user not in session.config_id.sudo().variance_user_ids or not user.has_group(PREFIX+'group_cashier')
                or events[1].actor_id!=user or events[2].actor_id!=user
                or events[0].actor_id==user or events[3].actor_id==user):return result
        if result['operators'] and result['operators']!=[user.id]:return result
        if len(cash)!=1:return result
        if movement_users-{user.id}:
            result['attribution']='shared'
            return result
        # The participation adapter deliberately omits foreign HR identities
        # from copied history. Omitted evidence must never become proof that
        # no other employee participated in this drawer.
        if 'employee_id' in orders._fields:
            native_employees=orders.sudo().mapped('employee_id')
            if 'logged_employee_ids' in session._fields:
                native_employees |= session.sudo().logged_employee_ids
            if sorted(native_employees.ids)!=sorted(result['employees']):return result
        if result['employees']:
            employees=self.env['hr.employee'].sudo().with_context(active_test=False).browse(result['employees']).exists()
            if len(employees)!=1 or employees.user_id!=user:return result
        if record._closing_token(session)!=record.closing_fingerprint:return result
        for event in events.filtered('attachment_id'):
            att=event.attachment_id
            if (att.public or att.access_token or att.company_id!=session.company_id or
                    att.res_model!=ROOT or att.res_id!=record.id or hashlib.sha256(att.raw).hexdigest()!=event.checksum):return result
        source['verified']=True;result['attribution']='single'
        return result

    def _source_data(self, session, payment_method_closing=None):
        data=super()._source_data(session,payment_method_closing)
        if data.get('supported') and data['source'].get('custody'):
            custody=data['source']['custody']
            data['source']['participant_users']=sorted(set(data['source'].get('participant_users',[])+
                [custody['custodian']]+custody.get('movement_users',[])+[e['actor'] for e in custody['events']]))
        return data

    def _financial_integrity(self):
        result=super()._financial_integrity()
        source=json.loads(self.snapshot_id.provenance)['source'];custody=source.get('custody',{})
        if custody.get('verified') and (self.attribution!='single' or self.cashier_user_id.id!=custody['custodian']
                or self.responsible_user_id!=self.cashier_user_id or self.cashier_identity!=custody['cashier_label']):
            raise ValidationError('Captured custody identity is inconsistent.')
        return result


class CustodyWizard(models.TransientModel):
    _name=ROOT+'.wizard'
    _description='Authenticated drawer custody statement'
    session_id=fields.Many2one('pos.session',required=True,readonly=True)
    custody_id=fields.Many2one(ROOT,readonly=True)
    operation=fields.Selection([('propose','Witness Opening'),('accept','Accept Exclusive Custody'),
        ('declare','Declare Closing Custody'),('witness','Witness Closing'),('interrupt','Record Interruption')],required=True)
    custodian_id=fields.Many2one('res.users',string='Named cashier')
    drawer_label=fields.Char(string='Drawer / Seal Identifier')
    notes=fields.Text(required=True,string='Custody Statement',help='Record the actual custody checks and supporting facts. Shared credentials or an unrecorded handover cannot establish exclusive custody.')
    filename=fields.Char()
    document=fields.Binary(string='Supporting Document',attachment=False)
    acknowledged=fields.Boolean(string='I confirm this statement is accurate and signed under my own named account.')

    def action_execute(self):
        self.ensure_one()
        if self.create_uid!=self.env.user:raise AccessError('Use your own statement dialog.')
        if not self.acknowledged:raise ValidationError('Confirm your personal custody statement.')
        data=self.document.to_base64() if self.document else False
        service=self.env[ROOT]
        if self.operation=='propose':
            identity=service.action_propose(self.session_id.id,self.custodian_id.id,self.drawer_label,self.notes,self.filename,data)
            record=service.browse(identity)
        else:
            record=self.custody_id
            if record.session_id!=self.session_id:raise AccessError('Statement must belong to this session.')
            record.action_record(self.operation,self.notes,self.filename,data)
        return {'type':'ir.actions.act_window','res_model':ROOT,'res_id':record.id,'views':[(False,'form')],'view_mode':'form','target':'current'}
