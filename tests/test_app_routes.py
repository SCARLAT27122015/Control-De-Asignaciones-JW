"""Pruebas unitarias de las rutas HTTP en app.py (sin modificar datos reales)."""

import os
import sys
import unittest
from unittest.mock import patch

SCRIPTS_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if SCRIPTS_DIR not in sys.path:
    sys.path.insert(0, SCRIPTS_DIR)

import app as flask_app


class TestAppRoutes(unittest.TestCase):
    def setUp(self):
        self.client = flask_app.app.test_client()

    def test_home_renders_jw_library_ui_and_workflow_order(self):
        resp = self.client.get('/')
        self.assertEqual(resp.status_code, 200)
        html = resp.get_data(as_text=True)

        # Identidad JW Library + orden 1->4 del workflow
        self.assertIn('jw-topbar', html)
        self.assertIn('jw-subbar', html)
        self.assertIn('#4A266A', html)
        self.assertIn('settingsModal', html)

        idx_agenda = html.index('id="navTabAgenda"')
        idx_import = html.index('id="navTabImport"')
        idx_reminders = html.index('id="navTabReminders"')
        idx_presidents = html.index('id="navTabPresidents"')
        idx_analytics = html.index('id="navTabAnalytics"')
        self.assertLess(idx_agenda, idx_import)
        self.assertLess(idx_import, idx_reminders)
        self.assertLess(idx_reminders, idx_presidents)
        self.assertLess(idx_presidents, idx_analytics)
        self.assertIn('id="viewAnalytics"', html)

        # No exponer campos visibles de ID de Google Sheets en las vistas principales
        self.assertIn('<input type="hidden" id="importSheetId"', html)
        self.assertIn('<input type="hidden" id="sheetId"', html)
        self.assertIn('<input type="hidden" id="agendaSheetId"', html)

    def test_settings_endpoint_get_and_put(self):
        r_get = self.client.get('/api/settings')
        self.assertEqual(r_get.status_code, 200)
        data = r_get.get_json()
        self.assertTrue(data['success'])
        self.assertIn('coordinator_name', data['settings'])
        self.assertIn('meeting_weekday', data['settings'])

        with patch.object(flask_app.config, 'save_env_updates', return_value=flask_app.config) as m_save:
            r_put = self.client.put(
                '/api/settings',
                json={'coordinator_name': 'Nuevo Sup', 'meeting_weekday': 'THURSDAY'},
            )
            self.assertEqual(r_put.status_code, 200)
            m_save.assert_called_once()

    def test_load_assignments_and_presidents_routing(self):
        with patch.object(flask_app.whatsapp_svc, 'process_assignments', return_value={'items': [], 'total': 0}) as m_wa:
            r = self.client.post('/api/load-assignments', json={'start_date': '2026-12-09'})
            self.assertEqual(r.status_code, 200)
            self.assertEqual(r.get_json()['data']['total'], 0)
            m_wa.assert_called_once()

        with patch.object(flask_app.presidents_svc, 'read_records', return_value=[{'row_num': 2, 'Nombre': 'Pedro', 'Telefono': '2221112233'}]):
            r_pres = self.client.get('/api/presidents')
            self.assertEqual(r_pres.status_code, 200)
            self.assertEqual(r_pres.get_json()['total'], 1)

        with patch.object(flask_app.analytics_svc, 'build_dashboard_data', return_value={'kpis': {'total': 5}, 'charts': {}, 'records': []}) as m_an:
            r_an = self.client.get('/api/analytics?sala=Sala+Principal')
            self.assertEqual(r_an.status_code, 200)
            self.assertEqual(r_an.get_json()['data']['kpis']['total'], 5)
            m_an.assert_called_once()


if __name__ == '__main__':
    unittest.main(verbosity=2)
