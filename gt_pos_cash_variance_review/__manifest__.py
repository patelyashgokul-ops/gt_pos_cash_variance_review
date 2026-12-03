{'name': 'POS Cash Variance Review',
 'summary': 'Investigate POS cash differences with independent review and store analytics',
 'version': '20.0.1.0.0',
 'category': 'Sales/Point of Sale',
 'author': 'Golok Technology',
 'support': 'patelyash.gokul@gmail.com',
 'license': 'OPL-1',
 'depends': ['point_of_sale'],
 'data': ['security/security.xml',
          'data/data.xml',
          'views/views.xml',
          'views/integration.xml',
          'security/workflow.xml',
          'data/workflow.xml',
          'views/workflow.xml',
          'security/analytics.xml',
          'views/analytics.xml',
          'report/investigation.xml',
          'security/custody.xml',
          'views/custody.xml'],
 'application': True,
 'installable': True,
 'price': 99.0,
 'currency': 'USD',
 'assets': {'web.assets_backend': ['gt_pos_cash_variance_review/static/src/dashboard.js',
                                   'gt_pos_cash_variance_review/static/src/dashboard.xml',
                                   'gt_pos_cash_variance_review/static/src/dashboard.scss']},
 'maintainer': 'Golok Technology',
 'description': 'POS Cash Variance Review\n'
                '========================\n'
                'Preserve original native POS cash differences, investigate shortages and\n'
                'overages, record separate recount observations and review independently\n'
                'across authorized stores. Native POS closing and accounting remain '
                'authoritative.\n'
                'Native participation alone does not prove exclusive individual cash custody.\n'
                'Shared and unknown drawers remain separate; decisions create no payroll,\n'
                'cash recovery or accounting adjustments.'}
