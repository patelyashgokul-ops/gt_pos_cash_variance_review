from odoo.tests import TransactionCase, tagged
from odoo.exceptions import AccessError

@tagged('post_install', '-at_install')
class TestFoundation(TransactionCase):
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
