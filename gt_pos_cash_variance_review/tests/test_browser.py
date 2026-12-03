"""Real browser RPC and backend form smoke; sales use native server fixtures."""
from unittest.mock import patch

from odoo.tests import HttpCase, tagged
from odoo.tests.common import ChromeBrowser
from .common import CashVarianceCase


@tagged('post_install', '-at_install')
class TestBrowser(CashVarianceCase, HttpCase):
    def test_browser_closing_and_smart_button(self):
        self.order(1000)
        pos_session = self.session
        # HttpCase reserves self.session for its HTTP authentication session.
        self.session = None
        code = """
            (async () => {
                const response = await fetch('/web/dataset/call_kw/pos.session/close_session_from_ui', {
                    method: 'POST', headers: {'Content-Type': 'application/json'},
                    body: JSON.stringify({jsonrpc:'2.0', method:'call', id:1, params:{
                        model:'pos.session', method:'close_session_from_ui',
                        args:[[%s], {'%s':975}], kwargs:{}}})
                });
                const payload = await response.json();
                if (!payload.result?.status) throw new Error(JSON.stringify(payload));
                console.log('test successful');
            })();
        """ % (pos_session.id, self.cash_payment_method.id)
        self.browser_js('/odoo', code, login=self.env.user.login, timeout=120)
        pos_session.invalidate_recordset()
        review = self.engine.search([('session_id', '=', pos_session.id)])
        self.assertEqual(review.variance, -25)
        self.assertTrue(review.finalized)
        original = ChromeBrowser._wait_code_ok

        def screenshot_after(browser, *args, **kwargs):
            result = original(browser, *args, **kwargs)
            browser.take_screenshot('phase2_shortage_').result(timeout=15)
            return result

        with patch.object(ChromeBrowser, '_wait_code_ok', screenshot_after):
            self.browser_js('/odoo/action-point_of_sale.action_pos_session/%s' % pos_session.id,
                """(async () => {
                    const waitFor = async (selector) => {
                        for (let i=0; i<900; i++) {
                            const node = document.querySelector(selector);
                            if (node) return node;
                            await new Promise(resolve => setTimeout(resolve,100));
                        }
                        throw new Error('Missing UI element: ' + selector);
                    };
                    (await waitFor('button[name="action_open_cash_variance"]')).click();
                    const field = await waitFor('.o_field_widget[name="variance"]');
                    if (!field.textContent.includes('25')) throw new Error('Shortage not displayed');
                    console.log('test successful');
                })();""", login=self.env.user.login, timeout=120)
