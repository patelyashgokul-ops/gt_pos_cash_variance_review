"""One authorized reporting row per finalized native closing, first snapshot only.

The SQL view has no public query parameters. ORM ir.access restrictions apply to
every search/aggregate/export; no sudo is used in the analytics service.
"""
from datetime import datetime, time, timedelta
import math
import pytz

from odoo import api, fields, models, tools
from odoo.exceptions import AccessError, ValidationError
from odoo.tools.misc import get_lang
from .foundation import PREFIX

ROOT = 'gt.pos.cash.variance'
PENDING = ('explanation', 'review', 'recount')
MEASURES = ('captured', 'matched', 'shortage_sessions', 'overage_sessions',
            'shortage', 'overage', 'net', 'absolute', 'denominator', 'within',
            'required', 'pending', 'awaiting', 'approved', 'rejected')
MONEY = {'expected', 'actual', 'variance', 'tolerance', 'shortage', 'overage',
         'net', 'absolute', 'denominator'}


def local_day_boundary(tz, date):
    """Earliest real instant of a local day, including midnight DST changes."""
    midnight = datetime.combine(date, time.min)
    try:
        value = tz.localize(midnight, is_dst=None)
    except pytz.AmbiguousTimeError:
        value = min(tz.localize(midnight, is_dst=True), tz.localize(midnight, is_dst=False))
    except pytz.NonExistentTimeError:
        value = max(tz.localize(midnight, is_dst=True), tz.localize(midnight, is_dst=False))
    return value.astimezone(pytz.UTC).replace(tzinfo=None)


class Analysis(models.Model):
    _name = ROOT + '.analysis'
    _description = 'Original POS Closing Variance Analysis'
    _auto = False
    _rec_name = 'name'
    _order = 'closing_at desc, id desc'

    name = fields.Char(readonly=True)
    review_id = fields.Many2one(ROOT, readonly=True)
    session_id = fields.Many2one('pos.session', readonly=True)
    config_id = fields.Many2one('pos.config', string='Store / Register', readonly=True)
    company_id = fields.Many2one('res.company', readonly=True)
    currency_id = fields.Many2one('res.currency', readonly=True)
    closing_at = fields.Datetime(string='Session Closing Date', readonly=True)
    opened_at = fields.Datetime(string='Original Capture Time', readonly=True)
    cashier_identity = fields.Char(readonly=True)
    cashier_key = fields.Char(string='Historical Cashier Key', readonly=True)
    cashier_user_id = fields.Many2one('res.users', readonly=True)
    owner_id = fields.Many2one('res.users', readonly=True)
    reviewer_id = fields.Many2one('res.users', readonly=True)
    approved_at = fields.Datetime(readonly=True)
    reason_label = fields.Char(string='Recorded Explanation Category', readonly=True)
    reason_code = fields.Char(readonly=True)
    latest_activity = fields.Datetime(readonly=True)
    expected = fields.Monetary(readonly=True)
    actual = fields.Monetary(readonly=True)
    variance = fields.Monetary(string='Original Closing Variance', readonly=True)
    tolerance = fields.Monetary(string='Historical Applied Tolerance', readonly=True)
    shortage = fields.Monetary(readonly=True)
    overage = fields.Monetary(readonly=True)
    net = fields.Monetary(readonly=True)
    absolute = fields.Monetary(string='Absolute Variance', readonly=True)
    denominator = fields.Monetary(string='Absolute Expected Cash', readonly=True)
    captured = fields.Integer(string='Captured Sessions', readonly=True)
    matched = fields.Integer(string='Matched Sessions', readonly=True)
    shortage_sessions = fields.Integer(readonly=True)
    overage_sessions = fields.Integer(readonly=True)
    within = fields.Integer(string='Within Tolerance Sessions', readonly=True)
    required = fields.Integer(string='Sessions Outside Tolerance', readonly=True)
    pending = fields.Integer(string='Pending Investigations', readonly=True)
    awaiting = fields.Integer(string='Awaiting Manager Review', readonly=True)
    approved = fields.Integer(string='Approved Investigations', readonly=True)
    rejected = fields.Integer(string='Rejected Investigations', readonly=True)

    def init(self):
        tools.drop_view_if_exists(self.env.cr, self._table)
        # Correlated indexed LIMIT queries cannot duplicate sessions. Historical
        # classification is already currency-rounded by the capture engine.
        self.env.cr.execute('''CREATE VIEW gt_pos_cash_variance_analysis AS
          SELECT r.id, r.id AS review_id, r.name, r.session_id, r.config_id,
            r.company_id, r.currency_id, r.closing_at, s.captured_at AS opened_at,
            r.cashier_identity, r.cashier_user_id, s.attribution,
            CASE WHEN s.attribution='single' THEN COALESCE(
              CASE WHEN jsonb_array_length(COALESCE(s.participant_employee_ids::jsonb,'[]'::jsonb))=1
                   THEN 'employee:' || (s.participant_employee_ids::jsonb->>0) END,
              CASE WHEN r.cashier_user_id IS NOT NULL THEN 'user:' || r.cashier_user_id::text END,
              'snapshot:' || s.id::text) ELSE s.attribution END AS cashier_key,
            r.state, r.classification,
            CASE WHEN s.variance<0 THEN 'shortage' WHEN s.variance>0 THEN 'overage' ELSE 'matched' END AS direction,
            r.owner_id, r.reviewer_id,
            r.approved_at, COALESCE(sub.reason_label, 'Unassigned Reason') AS reason_label,
            COALESCE(sub.reason_code, '') AS reason_code,
            COALESCE((SELECT max(e.occurred_at) FROM gt_pos_cash_variance_event e
                      WHERE e.review_id=r.id), s.captured_at) AS latest_activity,
            s.expected, s.actual, s.variance, s.tolerance,
            GREATEST(-s.variance,0) AS shortage, GREATEST(s.variance,0) AS overage,
            s.variance AS net, abs(s.variance) AS absolute, abs(s.expected) AS denominator,
            1 AS captured, (s.variance=0)::int AS matched,
            (s.variance<0)::int AS shortage_sessions, (s.variance>0)::int AS overage_sessions,
            (r.classification IN ('matched','within'))::int AS within,
            (r.classification='required')::int AS required,
            (r.state IN ('explanation','review','recount'))::int AS pending,
            (r.state='review')::int AS awaiting, (r.state='approved')::int AS approved,
            (r.state='rejected')::int AS rejected
          FROM gt_pos_cash_variance r
          JOIN LATERAL (SELECT * FROM gt_pos_cash_variance_snapshot sn
                        WHERE sn.review_id=r.id ORDER BY revision,id LIMIT 1) s ON true
          LEFT JOIN gt_pos_cash_variance_submission sub ON sub.id = CASE WHEN r.state='approved'
             THEN (SELECT d.submission_id FROM gt_pos_cash_variance_decision d
                   WHERE d.review_id=r.id AND d.decision='approve' ORDER BY d.id DESC LIMIT 1)
             ELSE r.submission_id END
          WHERE r.finalized AND r.closing_at IS NOT NULL AND s.count_available
        ''')

    # These selections must read the view columns, not the current snapshot's
    # related values (especially historical attribution).
    attribution = fields.Selection([('single', 'Verified single cashier'), ('shared', 'Shared Drawer'), ('unknown', 'Unknown Attribution')], readonly=True)
    state = fields.Selection([('none', 'No Review Required'), ('explanation', 'Pending Explanation'), ('review', 'Pending Review'), ('recount', 'Recount Requested'), ('approved', 'Approved'), ('rejected', 'Rejected')], readonly=True)
    classification = fields.Selection([('matched', 'Matched'), ('within', 'Within Tolerance'), ('required', 'Review Required')], readonly=True)
    direction = fields.Selection([('matched', 'Matched'), ('shortage', 'Shortage'), ('overage', 'Overage')], readonly=True)

    @api.model_create_multi
    def create(self, vals_list):
        raise AccessError(self.env._('Analytics are read-only.'))

    def write(self, vals):
        raise AccessError(self.env._('Analytics are read-only.'))

    def unlink(self):
        raise AccessError(self.env._('Analytics are read-only.'))

    @api.model
    def _read_group(self, domain, groupby=(), aggregates=(), having=(), offset=0, limit=None, order=None):
        self._check_report_aggregations([groupby], aggregates)
        if any(a.split(':')[0] in MONEY for a in aggregates) and 'currency_id' not in groupby:
            currencies = super()._read_group(domain, ['currency_id'], [])
            if len(currencies) > 1:
                raise ValidationError(self.env._('Select one currency before aggregating monetary measures.'))
        return super()._read_group(domain, groupby, aggregates, having, offset, limit, order)

    @api.model
    def _read_grouping_sets(self, domain, grouping_sets, aggregates=(), order=None):
        self._check_report_aggregations(grouping_sets, aggregates)
        if any(a.split(':')[0] in MONEY for a in aggregates) and any('currency_id' not in g for g in grouping_sets):
            if len(super()._read_group(domain, ['currency_id'], [])) > 1:
                raise ValidationError(self.env._('Select one currency before displaying monetary pivot totals.'))
        return super()._read_grouping_sets(domain, grouping_sets, aggregates, order)

    @api.model
    def _check_report_aggregations(self, grouping_sets, aggregates):
        # Native reporting RPCs must not join revisions through relational field
        # paths and thereby bypass the original grain or the currency guard.
        specs = list(aggregates) + [spec for group in grouping_sets for spec in group]
        if any(not isinstance(spec, str) or '.' in spec.split(':', 1)[0] for spec in specs):
            raise ValidationError(self.env._('Aggregate direct original closing report fields only.'))

    def action_open_investigation(self):
        self.ensure_one()
        self.check_access('read')
        self.review_id.check_access('read')
        return {'type': 'ir.actions.act_window', 'name': self.name, 'res_model': ROOT,
                'res_id': self.review_id.id, 'view_mode': 'form', 'views': [(False, 'form')]}

    @api.model
    def _authorize(self):
        if not any(self.env.user.has_group(PREFIX + 'group_' + r) for r in ('supervisor', 'manager', 'auditor')):
            raise AccessError(self.env._('Supervisor, manager or auditor access is required for analytics.'))
        self.check_access('read')

    @api.model
    def _filters(self, filters=None):
        self._authorize()
        supported = {'date_from', 'date_to', 'company_id', 'config_id', 'cashier_user_id',
                     'attribution', 'classification', 'state', 'currency_id', 'grouping',
                     'min_shortages', 'min_required', 'min_shortage_amount', 'reason_code', 'reason_label', 'cashier_key'}
        if filters is None:
            filters = {}
        if not isinstance(filters, dict) or set(filters) - supported:
            raise ValidationError(self.env._('Unsupported analytics filters.'))
        f = dict(filters)
        timezone = self.env.context.get('tz') or self.env.user.tz or 'UTC'
        if not isinstance(timezone, str) or timezone not in pytz.all_timezones_set:
            raise ValidationError(self.env._('Choose a supported reporting timezone.'))
        tz = pytz.timezone(timezone)
        today = datetime.now(tz).date()
        try:
            start = fields.Date.to_date(f.get('date_from') or today.replace(day=1))
            end = fields.Date.to_date(f.get('date_to') or today)
            if start > end or (end - start).days > 3660:
                raise ValueError()
        except (TypeError, ValueError, AssertionError):
            raise ValidationError(self.env._('Choose a valid date range of at most ten years.'))
        f.update(date_from=str(start), date_to=str(end), grouping=f.get('grouping', 'day'))
        if f['grouping'] not in ('day', 'week', 'month'):
            raise ValidationError(self.env._('Unsupported time grouping.'))
        try:
            domain = [('closing_at', '>=', local_day_boundary(tz, start)),
                      ('closing_at', '<', local_day_boundary(tz, end + timedelta(days=1)))]
        except (OverflowError, ValueError):
            raise ValidationError(self.env._('Choose supported closing dates.'))
        stores = self.env['pos.config'].with_context(active_test=False).search([
            ('company_id', 'in', self.env.companies.ids), ('variance_user_ids', 'in', [self.env.uid])])
        for key in ('company_id', 'config_id', 'currency_id', 'cashier_user_id'):
            value = f.get(key)
            if value is None or value is False or value == '':
                f.pop(key, None)
                continue
            if type(value) is not int or value <= 0:
                raise ValidationError(self.env._('Invalid filter identifier.'))
            if key == 'company_id' and value not in self.env.companies.ids:
                raise AccessError(self.env._('Unauthorized company.'))
            if key == 'config_id' and value not in stores.ids:
                raise AccessError(self.env._('Unauthorized store.'))
            if key == 'currency_id' and value not in stores.currency_id.ids:
                raise AccessError(self.env._('Unauthorized currency.'))
            if key == 'cashier_user_id' and not self.search_count([('cashier_user_id', '=', value), ('attribution', '=', 'single')]):
                raise AccessError(self.env._('No authorized verified cashier record.'))
            domain.append((key, '=', value))
        for key in ('attribution', 'classification', 'state'):
            value = f.get(key)
            if value is not None and value is not False and value != '':
                if not isinstance(value, str) or value not in dict(self._fields[key].selection):
                    raise ValidationError(self.env._('Invalid selection filter.'))
                domain.append((key, '=', value))
        for key in ('reason_code', 'reason_label', 'cashier_key'):
            if key in f:
                if not isinstance(f[key], str) or len(f[key]) > 256:
                    raise ValidationError(self.env._('Invalid reason filter.'))
                domain.append((key, '=', f[key]))
        for key in ('min_shortages', 'min_required', 'min_shortage_amount'):
            value = f.get(key, 0)
            if type(value) not in (int, float) or not math.isfinite(value) or value < 0:
                raise ValidationError(self.env._('Recurring variance thresholds must be finite non-negative numbers.'))
            if key != 'min_shortage_amount' and int(value) != value:
                raise ValidationError(self.env._('Session count thresholds must be whole numbers.'))
            f[key] = value
        return f, domain, stores, tz

    @api.model
    def dashboard_options(self):
        self._authorize()
        _, _, stores, tz = self._filters()
        cashiers = self._read_group([('attribution', '=', 'single')], ['cashier_user_id', 'cashier_identity'], [])
        return {'companies': [{'id': c.id, 'name': c.name} for c in self.env.companies],
                'stores': [{'id': c.id, 'name': c.name, 'company_id': c.company_id.id} for c in stores],
                'currencies': [{'id': c.id, 'name': c.name} for c in stores.currency_id],
                'cashiers': list({u.id: {'id': u.id, 'name': label or u.display_name} for u, label in cashiers if u}.values()),
                'selections': {k: self._fields[k]._description_selection(self.env) for k in ('attribution', 'classification', 'state')},
                'week_start': int(get_lang(self.env).week_start) - 1,
                'today': str(fields.Date.context_today(self.with_context(tz=str(tz))))}

    @api.model
    def _metrics(self, values):
        m = dict(zip(MEASURES, values))
        m['exact_match_rate'] = 100 * m['matched'] / m['captured'] if m['captured'] else None
        m['absolute_variance_rate'] = 100 * m['absolute'] / m['denominator'] if m['denominator'] else None
        m['accuracy'] = max(0, 100 - m['absolute_variance_rate']) if m['denominator'] else None
        m['average_absolute'] = m['absolute'] / m['captured'] if m['captured'] else None
        m['discrepancy_sessions'] = m['shortage_sessions'] + m['overage_sessions']
        return m

    @api.model
    def dashboard_data(self, filters=None):
        f, domain, stores, tz = self._filters(filters)
        aggregates = [k + ':sum' for k in MEASURES]
        totals = self._read_group(domain, ['currency_id'], aggregates)
        currencies = [{'id': c.id, 'name': c.name, **self._metrics(v)} for c, *v in totals]
        counts = {k: sum(c[k] for c in currencies) for k in MEASURES if k not in MONEY}
        # Always segregate monetary groups, even when currency is not selected.
        result = {'filters': f, 'timezone': str(tz), 'currencies': currencies, 'counts': counts,
                  'capture_coverage': None, 'stores': [], 'store_chart': [], 'cashiers': [], 'reasons': [], 'statuses': [], 'trend': []}
        for key, groups in [('stores', ['currency_id', 'company_id', 'config_id']),
                            ('cashiers', ['currency_id', 'company_id', 'config_id', 'attribution', 'cashier_key', 'cashier_user_id', 'cashier_identity']),
                            ('reasons', ['currency_id', 'reason_code', 'reason_label']), ('statuses', ['currency_id', 'state'])]:
            rows = self._read_group(domain, groups, aggregates, limit=501)
            result[key + '_limited'] = len(rows) > 500
            for row in rows[:500]:
                metrics = self._metrics(row[len(groups):])
                item = {name: ({'id': value.id, 'name': value.display_name} if hasattr(value, 'ids') else value)
                        for name, value in zip(groups, row)}
                item.update(metrics)
                item['repeated'] = (metrics['shortage_sessions'] >= f['min_shortages'] and
                                    metrics['required'] >= f['min_required'] and metrics['shortage'] >= f['min_shortage_amount'])
                result[key].append(item)
        if currencies:
            # Rank before LIMIT, in one currency. The 500-group table cap must
            # never make the chart's top ten a sample of the store population.
            groups = ['currency_id', 'company_id', 'config_id']
            chart = self._read_group(domain + [('currency_id', '=', currencies[0]['id'])],
                                     groups, aggregates, limit=10, order='shortage:sum DESC')
            for currency, company, config, *values in chart:
                result['store_chart'].append({'currency_id': {'id': currency.id, 'name': currency.name},
                    'company_id': {'id': company.id, 'name': company.display_name},
                    'config_id': {'id': config.id, 'name': config.display_name}, **self._metrics(values)})
        # Native date grouping applies the explicitly selected reporting timezone.
        trend = self.with_context(tz=str(tz))._read_group(domain, ['currency_id', 'closing_at:' + f['grouping']], aggregates)
        by_period = {(c.id, dt.date()): self._metrics(v) for c, dt, *v in trend}
        start, end = fields.Date.to_date(f['date_from']), fields.Date.to_date(f['date_to'])
        week_start = int(get_lang(self.env).week_start) - 1
        result['week_start'] = week_start
        def floor(d):
            return d.replace(day=1) if f['grouping'] == 'month' else d - timedelta(days=(d.weekday() - week_start) % 7) if f['grouping'] == 'week' else d
        date = floor(start)
        while date <= end:
            for c in currencies:
                m = by_period.get((c['id'], date))
                result['trend'].append({'date': str(date), 'currency_id': c['id'], 'metrics': m})
            date = ((date.replace(day=28) + timedelta(days=4)).replace(day=1) if f['grouping'] == 'month'
                    else date + timedelta(days=7 if f['grouping'] == 'week' else 1))
        # Capture health has no cashier/reason/workflow classification: these facts
        # cannot be inferred for failed captures. Display its distinct scope.
        issue_domain = self._issue_domain(f, domain, stores)
        sessions = self.env['pos.session']
        result['capture_issues'] = sessions.search_count(issue_domain)
        result['capture_health'] = [{'store_id': config.id, 'store': config.display_name,
            'currency_id': currency.id, 'currency': currency.name, 'affected_sessions': count}
            for config, currency, count in sessions._read_group(issue_domain, ['config_id', 'currency_id'], ['__count'])]
        for row in result['stores']:
            row['capture_issues'] = sum(h['affected_sessions'] for h in result['capture_health']
                                       if h['store_id'] == row['config_id']['id'] and h['currency_id'] == row['currency_id']['id'])
        result['capture_health_scope'] = self.env._('Closing period, company, store and currency; attribution and workflow filters do not apply to missing snapshots.')
        queue = self.search(domain + [('state', 'in', list(PENDING))], limit=40, order='opened_at, id')
        now = fields.Datetime.now()
        result['queue'] = []
        for row in queue:
            age = max(0, (now - row.opened_at).days)
            result['queue'].append({'id': row.review_id.id, 'name': row.name, 'closing_at': str(row.closing_at),
                'store': row.config_id.display_name, 'attribution': row.attribution, 'variance': row.variance,
                'currency_id': row.currency_id.id, 'owner': row.owner_id.display_name or '',
                'reviewer': row.reviewer_id.display_name or '', 'state': row.state, 'age': age,
                'aging': '0–1' if age < 2 else '2–3' if age < 4 else '4–7' if age < 8 else '>7',
                'latest_activity': str(row.latest_activity)})
        return result

    @api.model
    def _issue_domain(self, f, domain, stores):
        result = [('config_id', 'in', stores.ids), ('variance_capture_status', '=', 'issue')]
        for key, op, value in domain:
            if key in ('closing_at', 'company_id', 'config_id', 'currency_id'):
                result.append(('stop_at' if key == 'closing_at' else key, op, value))
        return result

    @api.model
    def dashboard_action(self, filters=None, metric='captured', dimension=None):
        f, domain, stores, _ = self._filters(filters)
        if metric == 'issues':
            action = self.env['ir.actions.actions']._for_xml_id(PREFIX + 'capture_health_action')
            action.update(domain=self._issue_domain(f, domain, stores), context={})
            return action
        allowed = {'captured': [], 'shortage': [('variance', '<', 0)], 'overage': [('variance', '>', 0)],
                   'pending': [('state', 'in', list(PENDING))], 'approved': [('state', '=', 'approved')],
                   'rejected': [('state', '=', 'rejected')], 'awaiting': [('state', '=', 'review')],
                   'required': [('required', '=', 1)], 'matched': [('matched', '=', 1)]}
        if not isinstance(metric, str) or metric not in allowed:
            raise ValidationError(self.env._('Unsupported drill-down.'))
        domain += allowed[metric]
        group = {'store': ['currency_id', 'company_id', 'config_id'],
                 'cashier': ['currency_id', 'company_id', 'config_id', 'attribution', 'cashier_key'],
                 'reason': ['currency_id', 'reason_code', 'reason_label'],
                 'status': ['currency_id', 'state'], 'trend': ['currency_id', 'closing_at:month']}
        if dimension is not None and (not isinstance(dimension, str) or dimension not in group):
            raise ValidationError(self.env._('Unsupported report dimension.'))
        action = self.env['ir.actions.actions']._for_xml_id(PREFIX + 'analysis_action')
        action.update(name=self.env._('Original Cash Variance Analysis'), domain=domain,
                      context={'group_by': group[dimension]} if dimension else {})
        return action


class InvestigationReport(models.AbstractModel):
    _name = 'report.gt_pos_cash_variance_review.investigation_summary'
    _description = 'Authorized POS investigation summary'

    @api.model
    def _get_report_values(self, docids, data=None):
        docs = self.env[ROOT].browse(docids).exists()
        docs.check_access('read')
        if len(docs) != len(set(docids)):
            raise AccessError(self.env._('Investigation is unavailable.'))
        originals = self.env[ROOT + '.snapshot'].search([('review_id', 'in', docs.ids)], order='revision,id')
        return {'doc_ids': docs.ids, 'doc_model': ROOT, 'docs': docs,
                'originals': {r.id: originals.filtered(lambda s: s.review_id == r)[:1] for r in docs}}


class ReviewIndexes(models.Model):
    _inherit = ROOT
    # Date-range reporting and ordered per-case activity lookup are the hot paths.
    closing_at = fields.Datetime(index=True)


class EventIndexes(models.Model):
    _inherit = ROOT + '.event'
    review_id = fields.Many2one(index=True)


class DecisionIndexes(models.Model):
    _inherit = ROOT + '.decision'
    review_id = fields.Many2one(index=True)
