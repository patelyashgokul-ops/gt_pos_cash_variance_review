{'name': 'POS Cash Variance Review',
 'summary': 'Investigate POS cash differences with independent review and store analytics',
 'version': '20.0.1.0.0',
 'category': 'Sales/Point of Sale',
 'author': 'Golok Technology',
 'live_test_url': 'https://mail.google.com/mail/?view=cm&fs=1&to=patelyash.gokul%40gmail.com&su=Schedule%20Demo%20-%20POS%20Cash%20Variance%20Review',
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
 'images': ['static/description/banner.png'],
 'assets': {'web.assets_backend': ['gt_pos_cash_variance_review/static/src/dashboard.js',
                                   'gt_pos_cash_variance_review/static/src/dashboard.xml',
                                   'gt_pos_cash_variance_review/static/src/dashboard.scss']},
 'maintainer': 'Golok Technology',
 'description': 'POS Cash Variance Review\n'
                '========================\n'
                'Preserve original native cash differences, investigate shortages and overages,\n'
                'record separate recounts and review independently across authorized stores.\n'
                'Optional named-cashier custody requires independent opening/closing witness\n'
                'documents, cashier acceptance before activity and native source consistency.\n'
                'Incomplete or shared custody remains unknown/shared. Native POS calculations,\n'
                'closing and accounting stay authoritative; approval creates no recovery,\n'
                'payroll liability or accounting adjustments.'}
