"""Phase 4 acceptance uses native sales/payments and the native closing hook."""
from datetime import datetime, timedelta
from odoo import Command, fields
from odoo.tests import tagged
from odoo.exceptions import AccessError, ValidationError, UserError
from .common import CashVarianceCase
from ..models.foundation import PREFIX

ROOT = 'gt.pos.cash.variance'


@tagged('post_install', '-at_install')
class TestAnalytics(CashVarianceCase):
    def setUp(self):
        super().setUp()
        self.config.sudo().variance_tolerance = 5
        self.supervisor = self.scoped_user('supervisor', 'p04_investigator')
        self.manager = self.scoped_user('manager', 'p04_manager')
        self.auditor = self.scoped_user('auditor', 'p04_auditor')
        self.cashier = self.scoped_user('cashier', 'p04_cashier')
        self.report = self.env[ROOT + '.analysis'].with_user(self.manager)
        self.cases = []
        for expected, actual, state in [(1000,950,'review'),(1000,1015,'approved'),(500,497,'none'),(200,200,'none'),(300,285,'rejected')]:
            self._close(expected, actual)
            r = self.engine.search([('session_id', '=', self.session.id)])
            if state != 'none':
                r.with_user(self.manager).action_assign(self.supervisor.id, self.manager.id)
                r.with_user(self.supervisor).action_submit_explanation(self.env.ref(PREFIX+'reason_0').id, 'Original count is documented; cause remains unproven.', [])
                if state in ('approved', 'rejected'):
                    r.with_user(self.manager).action_decide('approve' if state=='approved' else 'reject', 'Independently reviewed the original count and supporting explanation.', r.submission_id.id, r.snapshot_id.id, r.workflow_version)
            self.cases.append(r)
        self._close(100, None)
        self.issue = self.session
        self.filters = {'date_from': str(fields.Date.today()-timedelta(days=1)), 'date_to': str(fields.Date.today()+timedelta(days=1)), 'config_id': self.config.id}
        self.env.flush_all()

    def _close(self, expected, actual):
        if self.session.state == 'closed':
            self.config.open_ui()
            self.session = self.config.current_session_id
            self.session.set_opening_control(0, '')
        self.order(expected, user=self.supervisor)
        # Historical cash journal balances carry into the next native opening;
        # set_opening_control(0) resets the native opening with its own correction.
        native = self.session.get_closing_control_data()['default_cash_details']['amount']
        self.assertEqual(native, expected)
        result = self.session.close_session_from_ui({str(self.cash_payment_method.id): actual} if actual is not None else {})
        self.assertTrue(result['status'])

    def data(self, **filters):
        return self.report.dashboard_data(dict(self.filters, **filters))

    def metric(self):
        d = self.data()
        self.assertEqual(len(d['currencies']), 1)
        return d['currencies'][0]

    def test_t157_t174_financial_fixture(self):
        m = self.metric()
        expected = {'captured':5,'matched':1,'shortage_sessions':3,'overage_sessions':1,'shortage':68,'overage':15,'net':-53,'absolute':83,'within':2,'required':3,'pending':1,'awaiting':1,'approved':1,'rejected':1,'denominator':3000,'exact_match_rate':20}
        for key, value in expected.items():
            with self.subTest(metric=key): self.assertEqual(m[key], value)
        self.assertAlmostEqual(m['accuracy'],97.2333333333)
        self.assertEqual(self.data()['capture_issues'],1)
        self.config.sudo().variance_tolerance=100
        self.assertEqual(self.metric()['within'],2)
        self.assertEqual(self.metric()['required'],3)

    def test_t166_t167_indicator_bounds(self):
        vals = [0] * 16
        self.assertIsNone(self.report._metrics(vals)['accuracy'])
        vals[0],vals[7],vals[8] = 1, 200, 10
        self.assertEqual(self.report._metrics(vals)['accuracy'],0)
        self.assertEqual(self.report._metrics(vals)['absolute_variance_rate'],2000)

    def test_t175_t176_local_complete_day(self):
        self.manager.sudo().tz='Asia/Kolkata'
        f, domain, _, _ = self.report.with_context(tz='Asia/Kolkata')._filters({'date_from':'2026-11-01','date_to':'2026-11-01'})
        self.assertEqual(domain[0][2],datetime(2026,10,31,18,30))
        self.assertEqual(domain[1][2],datetime(2026,11,1,18,30))
        self.manager.sudo().tz='America/New_York'
        _, dst, _, _=self.report.with_context(tz='America/New_York')._filters({'date_from':'2026-03-08','date_to':'2026-03-08'})
        self.assertEqual(dst[1][2]-dst[0][2],timedelta(hours=23))
        _, midnight_dst, _, _=self.report.with_context(tz='America/Havana')._filters({'date_from':'2026-11-01','date_to':'2026-11-01'})
        self.assertEqual(midnight_dst[1][2]-midnight_dst[0][2],timedelta(hours=25))
        self.assertEqual(self.data(date_from='2001-01-01',date_to='2001-01-02')['currencies'],[])

    def test_t177_t200_t201_trend(self):
        for grouping in ['day','week','month']:
            d=self.data(grouping=grouping)
            self.assertEqual(sum(p['metrics']['net'] for p in d['trend'] if p['metrics']),-53)
            self.assertEqual(sum(p['metrics']['captured'] for p in d['trend'] if p['metrics']),5)
        self.assertTrue(any(p['metrics'] is None for p in self.data(date_from=str(fields.Date.today()-timedelta(days=2)))['trend']))

    def test_t178_t179_t181_t182_t183_filters(self):
        self.assertEqual(self.data(company_id=self.env.company.id)['counts']['captured'],5)
        self.assertEqual(self.data(attribution='unknown')['counts']['captured'],5)
        self.assertEqual(self.data(state='approved')['counts']['captured'],1)
        self.assertEqual(self.data(currency_id=self.config.currency_id.id)['counts']['captured'],5)
        self.assertEqual(self.data(classification='within')['counts']['captured'],1)

    def test_t185_t186_t187_t188_t190_t191_groups(self):
        d=self.data()
        self.assertEqual(sum(r['net'] for r in d['stores']),-53)
        self.assertEqual(sum(r['net'] for r in d['cashiers']),-53)
        self.assertTrue(all(r['attribution']=='unknown' for r in d['cashiers']))
        self.assertAlmostEqual(d['cashiers'][0]['average_absolute'],83/5)
        self.assertFalse(self.data(min_shortages=4)['cashiers'][0]['repeated'])
        self.assertTrue(self.data(min_shortages=3)['cashiers'][0]['repeated'])

    def test_t192_t193_t197_t198_reason_grain(self):
        d=self.data()
        self.assertEqual(sum(r['captured'] for r in d['reasons']),5)
        self.assertEqual(sum(r['shortage'] for r in d['reasons']),68)
        self.assertEqual(len(self.report.search([('config_id','=',self.config.id)])),5)
        approved=self.cases[1]
        self.env.ref(PREFIX+'reason_0').sudo().name='Renamed current reason'
        row=self.report.search([('review_id','=',approved.id)])
        self.assertEqual(row.reason_label,approved.submission_id.reason_label)

    def test_t194_t195_t196_original_persists(self):
        self.assertEqual(self.metric()['shortage'],68)
        r=self.cases[0].with_user(self.manager)
        r.action_decide('recount','Please verify original cash custody and the count documentation.',r.submission_id.id,r.snapshot_id.id,r.workflow_version,investigator_id=self.supervisor.id,instructions='Check the original count documentation independently.')
        self.assertEqual(self.metric()['shortage'],68)
        self.assertEqual(self.report.search([('review_id','=',r.id)]).variance,-50)
        import base64
        actor=r.with_user(self.supervisor)
        ev=actor.action_upload_evidence('recount.txt',base64.b64encode(b'Sealed original bag observed count 975').decode(),'Independent observation of original sealed cash bag.')
        actor.action_submit_recount('verified','Original bag was recounted and documentation compared.',
            self.env.ref(PREFIX+'reason_0').id,[ev],975,'Original sealed bag retained with witnessed continuous custody.',r.currency_id.id)
        self.assertEqual(r.recount_ids[:1].observed_difference,-25)
        self.assertEqual(self.metric()['shortage'],68)

    def test_t199_drilldown(self):
        for metric, measure in [('shortage','shortage_sessions'),('pending','pending'),('approved','approved'),('awaiting','awaiting'),('required','required')]:
            action=self.report.dashboard_action(self.filters, metric)
            self.assertEqual(self.report.search_count(action['domain']),self.metric()[measure])
        action=self.report.dashboard_action(self.filters,'issues')
        self.assertEqual(self.env['pos.session'].with_user(self.manager).search_count(action['domain']),1)

    def test_t202_empty(self):
        d=self.data(date_from='2000-01-01',date_to='2000-01-01')
        self.assertFalse(d['currencies']); self.assertFalse(d['queue'])

    def test_t203_t204_t205_t206_attack_filters(self):
        company=self.env['res.company'].sudo().create({'name':'P04 Unauthorized'})
        for f in [{'company_id':company.id},{'config_id':999999},{'cashier_user_id':self.cashier.id},{'currency_id':999999}]:
            with self.subTest(filters=f), self.assertRaises(AccessError): self.data(**f)
        for f in [{'domain':[]},{'config_id':True},{'config_id':0},{'state':0},{'state':'bad'},{'grouping':'hour'},{'min_shortage_amount':float('inf')},{'date_from':'bad'}]:
            with self.subTest(filters=f), self.assertRaises(ValidationError): self.data(**f)
        with self.assertRaises(AccessError): self.report.with_user(self.cashier).dashboard_data(self.filters)

    def test_t207_t208_t209_t212_t213_security(self):
        for role in ['cashier','config']:
            user=self.scoped_user(role,'p04_'+role+'_report_denied')
            with self.assertRaises(AccessError): self.report.with_user(user).search([])
            with self.assertRaises((AccessError,UserError)): self.report.with_user(user).browse(self.cases[0].id).export_data(['name','variance'])
            user.sudo().write({'group_ids':[Command.link(self.env.ref('base.group_allow_export').id)]})
            with self.assertRaises(AccessError): self.report.with_user(user).browse(self.cases[0].id).export_data(['name','variance'])
        auditor=self.report.with_user(self.auditor)
        self.assertEqual(auditor.search_count([('config_id','=',self.config.id)]),5)
        with self.assertRaises(AccessError): auditor.browse(self.cases[0].id).write({'variance':0})
        with self.assertRaises(AccessError): auditor.create({})
        self.assertEqual(len(auditor.search([('config_id','=',self.config.id)]).export_data(['name','variance'])['datas']),5)
        with self.assertRaises((ValueError,KeyError)): auditor.search([]).export_data(['variance_source'])
        combined=self.scoped_user('auditor','p04_combined_unassigned',stores=False)
        combined.sudo().write({'group_ids':[Command.link(self.env.ref(PREFIX+'group_manager').id),Command.link(self.env.ref(PREFIX+'group_config').id)]})
        self.assertFalse(self.report.with_user(combined).search([]))
        with self.assertRaises(AccessError):self.report.with_user(combined).dashboard_data(self.filters)

    def test_t210_t211_print(self):
        model=self.env['report.gt_pos_cash_variance_review.investigation_summary']
        values=model.with_user(self.auditor)._get_report_values([self.cases[0].id])
        self.assertEqual(values['originals'][self.cases[0].id].variance,-50)
        html,_=self.env['ir.actions.report'].with_user(self.auditor)._render_qweb_html(PREFIX+'investigation_report',[self.cases[0].id])
        self.assertIn(b'Original POS Closing Variance',html)
        with self.assertRaises(AccessError): model.with_user(self.cashier)._get_report_values([self.cases[0].id])

    def test_t214_t215_t216_history_refresh(self):
        self.config.sudo().variance_enabled=False
        self.assertEqual(self.metric()['captured'],5)
        with self.assertRaises(AccessError): self.issue.with_user(self.supervisor).action_retry_variance_capture()
        r=self.cases[0].with_user(self.manager)
        r.action_decide('approve','Independently accepted original closing count documentation.',r.submission_id.id,r.snapshot_id.id,r.workflow_version)
        self.assertEqual(self.metric()['approved'],2)
        self.assertEqual(self.metric()['shortage'],68)

    def test_t221_native_currency_guard(self):
        # Actual second currency with an actual separate native POS capture is
        # covered by the dedicated multi-currency fixture below.
        rows=self.report._read_group([('config_id','=',self.config.id)],[],['net:sum'])
        self.assertEqual(rows[0][0],-53)
        sets=self.report._read_grouping_sets([('config_id','=',self.config.id)],[[],['currency_id']],['net:sum'])
        self.assertEqual(sets[0][0][0],-53)
        with self.assertRaises(ValidationError):
            self.report._read_group([],[],['review_id.snapshot_id.variance:sum'])
        with self.assertRaises(ValidationError):
            self.report._read_grouping_sets([],[[]],['review_id.snapshot_id.variance:sum'])

    def test_t220_native_views(self):
        for kind in ['list','search','pivot','graph','form']:
            self.assertTrue(self.report.get_view(view_type=kind)['arch'])
        self.assertTrue(self.report.dashboard_options()['stores'])

    def test_t180_t186_t189_verified_historical_fixture(self):
        # Trusted identity fixture only: native POS has no exclusive custody
        # source. Financial records still originate in real native closings.
        from ..models.foundation import Review, Snapshot
        r=self.cases[0]
        super(Review,r.sudo()).write({'attribution':'single','cashier_user_id':self.cashier.id,
                                      'cashier_identity':'Reserved verified identity user:%s' % self.cashier.id})
        super(Snapshot,r.snapshot_id.sudo()).write({'attribution':'single'})
        if 'hr.employee' in self.env:
            employee=self.env['hr.employee'].sudo().create({'name':'Archived Verified Fixture','company_id':r.company_id.id})
            super(Snapshot,r.snapshot_id.sudo()).write({'participant_employee_ids':[employee.id]})
            employee.active=False
        self.env.flush_all()
        d=self.data(cashier_user_id=self.cashier.id)
        self.assertEqual(d['counts']['captured'],1)
        self.assertEqual(d['currencies'][0]['shortage'],50)
        if 'hr.employee' in self.env:
            self.assertEqual(d['cashiers'][0]['cashier_key'],'employee:'+str(employee.id))
        self.cashier.sudo().active=False
        self.config.sudo().active=False
        self.assertEqual(self.data(cashier_user_id=self.cashier.id)['currencies'][0]['shortage'],50)
        self.assertIn(self.config.id,[s['id'] for s in self.report.dashboard_options()['stores']])

    def test_t184_t221_mixed_native_currencies(self):
        # CommonPosTest supplies an actual EUR register and native cash method.
        original=self.config
        self.config=self.pos_config_eur
        journal=self.cash_payment_method.journal_id.copy({'name':'P04 EUR Cash','code':'P4EC','currency_id':self.env.ref('base.EUR').id})
        cash=self.cash_payment_method.copy({'name':'P04 EUR Cash','journal_id':journal.id})
        self.config.sudo().write({'variance_enabled':True,'variance_tolerance':5,
            'variance_user_ids':[Command.set([self.env.uid,self.manager.id,self.supervisor.id])],
            'payment_method_ids':[Command.link(cash.id)]})
        self.config.open_ui()
        self.session=self.config.current_session_id
        self.session.set_opening_control(0,'')
        old_method=self.cash_payment_method
        self.cash_payment_method=self.session.payment_method_ids.filtered(lambda m:m.type=='cash')
        self.assertEqual(len(self.cash_payment_method),1)
        self._close(100,90)
        self.cash_payment_method=old_method
        self.config=original
        f=dict(self.filters); f.pop('config_id')
        d=self.report.dashboard_data(f)
        self.assertEqual(len(d['currencies']),2)
        self.assertEqual(sorted(c['shortage'] for c in d['currencies']),[10,68])
        with self.assertRaises(ValidationError): self.report._read_group([],[],['net:sum'])
        with self.assertRaises(ValidationError): self.report._read_grouping_sets([],[[],['currency_id']],['net:sum'])
        self.assertEqual(len(self.report._read_group([],['currency_id'],['net:sum'])),2)

    def test_t197_t198_multiple_children_do_not_duplicate(self):
        import base64
        r=self.cases[0].with_user(self.supervisor)
        r.with_user(self.manager).action_decide('return','Please add the additional original count documentation.',r.submission_id.id,r.snapshot_id.id,r.workflow_version)
        for n in range(3):
            r.action_upload_evidence('extra-%s.txt' % n,base64.b64encode(b'Count supporting document').decode(),'Additional original closing count documentation.')
        self.assertEqual(self.metric()['captured'],5)
        self.assertEqual(self.metric()['shortage'],68)

    def test_t203_t204_cross_store_and_company(self):
        outsider=self.scoped_user('manager','p04_no_store',stores=False)
        self.assertFalse(self.report.with_user(outsider).search([]))
        with self.assertRaises(AccessError): self.report.with_user(outsider).dashboard_data(self.filters)
        company=self.env['res.company'].sudo().create({'name':'P04 Foreign analytics company'})
        foreign=self.scoped_user('manager','p04_foreign',stores=False,company=company)
        self.assertFalse(self.report.with_user(foreign).search([]))
        self.manager.sudo().write({'company_ids':[Command.link(company.id)]})
        # Authorized company membership does not implicitly authorize its stores;
        # inactive company context must also remain effective.
        with self.assertRaises(AccessError): self.report.with_context(allowed_company_ids=[self.env.company.id]).dashboard_data(dict(self.filters,company_id=company.id))

    def test_t206_context_cannot_forge_capture_receipt(self):
        with self.assertRaises(AccessError):
            self.env['pos.session'].with_context(default_variance_source='{}').create({'config_id':self.config.id})
        with self.assertRaises(AccessError):
            self.env['pos.config'].with_user(self.cashier).with_context(default_variance_enabled=True).create({'name':'Forged activation'})

    def test_finalized_closing_snapshot_beats_preliminary_capture(self):
        """A private Phase 1 preview is history, not the final native count."""
        self.config.open_ui()
        self.session=self.config.current_session_id
        self.session.set_opening_control(0,'')
        self.order(1000,user=self.supervisor)
        preliminary=self.capture(950)
        self.assertFalse(preliminary['review'].finalized)
        self.assertFalse(self.report.search([('session_id','=',self.session.id)]))
        with self.assertRaises(ValidationError):
            self.env['report.gt_pos_cash_variance_review.investigation_summary'].with_user(self.manager)._get_report_values([preliminary['review'].id])
        self.assertTrue(self.session.close_session_from_ui({str(self.cash_payment_method.id):975})['status'])
        case=self.engine.search([('session_id','=',self.session.id)])
        self.assertEqual(len(case.snapshot_ids),2)
        self.assertEqual(case.snapshot_id.variance,-25)
        row=self.report.search([('review_id','=',case.id)])
        values=self.env['report.gt_pos_cash_variance_review.investigation_summary'].with_user(self.manager)._get_report_values([case.id])
        import logging
        logging.getLogger(__name__).info('Closing source: preliminary=%s; finalized=%s; analytics=%s; printable=%s',
            preliminary['snapshot'].variance,case.snapshot_id.variance,row.variance,values['originals'][case.id].variance)
        self.assertEqual(row.variance,-25)
        self.assertEqual(values['originals'][case.id],case.snapshot_id)
        self.assertEqual(self.metric()['captured'],6)
        self.assertEqual(self.metric()['shortage'],93)
