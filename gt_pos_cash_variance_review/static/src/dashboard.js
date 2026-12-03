/** @odoo-module **/
import { Component, onWillStart, onWillDestroy, proxy } from "@odoo/owl";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";
import { _t } from "@web/core/l10n/translation";
import { formatMonetary, formatFloat } from "@web/views/fields/formatters";
const { DateTime } = luxon;

const MODEL = "gt.pos.cash.variance.analysis";
export class CashVarianceDashboard extends Component {
    static template = "gt_pos_cash_variance_review.Dashboard";
    setup() {
        this.orm = useService("orm");
        this.action = useService("action");
        this.notification = useService("notification");
        this.serial = 0;
        this.state = proxy({ loading: true, error: "", data: null, options: null,
            filters: {}, period: "month", tab: "stores", sort: "shortage", reverse: true });
        onWillDestroy(() => { this.serial++; });
        onWillStart(async () => {
            try {
                this.state.options = await this.orm.call(MODEL, "dashboard_options", []);
                this.setPeriod("month");
                await this.load();
            } catch (error) { this.state.error = error.message; this.state.loading = false; }
        });
    }
    setPeriod(value) {
        this.state.period = value;
        if (value === "custom") { return; }
        const today = DateTime.fromISO(this.state.options.today);
        let start = today, end = today;
        if (value === "yesterday") { start = end = today.minus({ days: 1 }); }
        if (value === "week") { start = today.minus({ days: (today.weekday - 1 - this.state.options.week_start + 7) % 7 }); }
        if (value === "month") { start = today.startOf("month"); }
        if (value === "last_month") { start = today.minus({ months: 1 }).startOf("month"); end = start.endOf("month"); }
        Object.assign(this.state.filters, { date_from: start.toISODate(), date_to: end.toISODate() });
    }
    change(event) {
        const { name, value, type } = event.target;
        this.state.filters[name] = name.endsWith("_id") ? (value ? Number(value) : false) :
            type === "number" ? Number(value) : value;
        if (name.startsWith("date_")) { this.state.period = "custom"; }
    }
    async load() {
        const serial = ++this.serial;
        this.state.loading = true;
        this.state.data = null;
        this.state.error = "";
        try {
            const data = await this.orm.call(MODEL, "dashboard_data", [JSON.parse(JSON.stringify(this.state.filters))]);
            if (serial === this.serial) { this.state.data = data; }
        } catch (error) {
            if (serial === this.serial) {
                this.state.error = error.message || _t("Unable to load the dashboard. Refresh to retry.");
                this.notification.add(_t("Cash variance data could not be loaded."), { type: "danger" });
            }
        } finally { if (serial === this.serial) { this.state.loading = false; } }
    }
    async reset() { this.state.filters = {}; this.setPeriod("month"); await this.load(); }
    money(value, currencyId) { return formatMonetary(value, { currencyId }); }
    percent(value) { return value === null ? _t("N/A") : formatFloat(value, { digits: [16, 2] }) + "%"; }
    datetime(value) { return DateTime.fromSQL(value, { zone: "UTC" }).setZone(this.state.data.timezone).toLocaleString(DateTime.DATETIME_SHORT); }
    async open(metric = "captured", currencyId = false, extra = {}, dimension = null) {
        const filters = { ...this.state.data.filters, ...extra };
        if (currencyId) { filters.currency_id = currencyId; }
        try { await this.action.doAction(await this.orm.call(MODEL, "dashboard_action", [filters, metric, dimension])); }
        catch (error) { this.notification.add(error.message, { type: "danger" }); }
    }
    openCase(id) { return this.action.doAction({ type: "ir.actions.act_window", res_model: "gt.pos.cash.variance", res_id: id, views: [[false, "form"]] }); }
    label(key, value) { return this.state.options.selections[key].find(x => x[0] === value)?.[1] || value; }
    get summary() {
        if (!this.state.data) { return ""; }
        const f = this.state.data.filters;
        const labels = [f.date_from + " – " + f.date_to, this.state.data.timezone];
        for (const [key, options] of [["company_id", "companies"], ["config_id", "stores"], ["currency_id", "currencies"], ["cashier_user_id", "cashiers"]]) {
            if (f[key]) { labels.push(this.state.options[options].find(x => x.id === f[key])?.name || String(f[key])); }
        }
        for (const key of ["attribution", "classification", "state"]) { if (f[key]) { labels.push(this.label(key, f[key])); } }
        if (f.min_shortages || f.min_required || f.min_shortage_amount) {
            labels.push(_t("Recurring tables: shortage count ≥ %s, outside tolerance ≥ %s, shortage amount ≥ %s", f.min_shortages, f.min_required, f.min_shortage_amount));
        }
        return labels.join(" · ");
    }
    get filterSpecs() { return [["company_id", _t("Company"), "companies"], ["config_id", _t("Store / Register"), "stores"], ["cashier_user_id", _t("Verified cashier"), "cashiers"], ["currency_id", _t("Currency"), "currencies"]]; }
    get selectionSpecs() { return [["attribution", _t("Attribution")], ["classification", _t("Classification")], ["state", _t("Investigation state")]]; }
    get tabs() { return [["stores", _t("Store Analysis")], ["cashiers", _t("Cashier Analysis")], ["reasons", _t("Recorded Reasons")], ["statuses", _t("Investigation Status")]]; }
    get rows() {
        const rows = [...(this.state.data?.[this.state.tab] || [])];
        const f = this.state.data?.filters;
        const filtered = this.state.tab === "cashiers" || this.state.tab === "stores" ? rows.filter(r => r.repeated) : rows;
        return filtered.sort((a, b) => (this.state.reverse ? -1 : 1) * ((a[this.state.sort] || 0) - (b[this.state.sort] || 0)));
    }
    sort(key) { this.state.reverse = key === this.state.sort ? !this.state.reverse : true; this.state.sort = key; }
    rowLabel(row) {
        if (this.state.tab === "stores") { return row.config_id.name; }
        if (this.state.tab === "cashiers") { return row.attribution === "single" ? row.cashier_identity || row.cashier_user_id.name : this.label("attribution", row.attribution); }
        if (this.state.tab === "reasons") { return row.reason_label; }
        return this.label("state", row.state);
    }
    drillRow(row) {
        const extra = {};
        if (row.config_id) { extra.config_id = row.config_id.id; }
        if (row.company_id) { extra.company_id = row.company_id.id; }
        if (row.attribution) { extra.attribution = row.attribution; }
        if (row.cashier_user_id?.id) { extra.cashier_user_id = row.cashier_user_id.id; }
        if (row.cashier_key) { extra.cashier_key = row.cashier_key; }
        if (row.state) { extra.state = row.state; }
        if (this.state.tab === "reasons") { extra.reason_code = row.reason_code; extra.reason_label = row.reason_label; }
        this.open("captured", row.currency_id.id, extra, this.state.tab === "reasons" ? "reason" : null);
    }
    get bars() {
        const currency = this.state.data?.filters.currency_id || this.state.data?.currencies[0]?.id;
        const rows = (this.state.data?.stores || []).filter(r => r.currency_id.id === currency).sort((a, b) => b.shortage - a.shortage).slice(0, 10);
        const max = Math.max(1, ...rows.map(r => r.shortage));
        return rows.map(r => ({ ...r, width: (100 * r.shortage / max) + "%" }));
    }
    get trendChart() {
        const currency = this.state.data?.filters.currency_id || this.state.data?.currencies[0]?.id;
        const rows = (this.state.data?.trend || []).filter(r => r.currency_id === currency);
        const max = Math.max(1, ...rows.flatMap(r => r.metrics ? [r.metrics.shortage, r.metrics.overage] : []));
        return rows.map(r => ({ ...r, shortageHeight: (r.metrics ? 100 * r.metrics.shortage / max : 0) + "%", overageHeight: (r.metrics ? 100 * r.metrics.overage / max : 0) + "%" }));
    }
    get statusChart() {
        const rows = this.state.data?.statuses || [];
        const max = Math.max(1, ...rows.map(r => r.captured));
        return rows.map(r => ({ ...r, width: (100 * r.captured / max) + "%" }));
    }
}
registry.category("actions").add("gt_pos_cash_variance_dashboard", CashVarianceDashboard);
