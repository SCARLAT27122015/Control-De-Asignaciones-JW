"""Pruebas unitarias de rutas Flask usando SQLite en directorio temporal."""

import os
import sys
import tempfile
import unittest
from unittest.mock import patch

SCRIPTS_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if SCRIPTS_DIR not in sys.path:
    sys.path.insert(0, SCRIPTS_DIR)

import app as flask_app
from agenda_service import AgendaService
from analytics_service import AnalyticsService
from assignments_service import AssignmentsService
from db_service import SQLiteDatabase
from presidents_service import PresidentsService
from whatsapp_service import WhatsAppService


class TestAppRoutesSQLite(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.db = SQLiteDatabase(os.path.join(self._tmp.name, 'routes_test.db'))
        self.orig_services = (
            flask_app.db,
            flask_app.agenda_svc,
            flask_app.assignments_svc,
            flask_app.analytics_svc,
            flask_app.whatsapp_svc,
            flask_app.presidents_svc,
        )
        flask_app.db = self.db
        flask_app.agenda_svc = AgendaService(db=self.db, config=flask_app.config)
        flask_app.assignments_svc = AssignmentsService(
            db=self.db, agenda_service=flask_app.agenda_svc, config=flask_app.config
        )
        flask_app.analytics_svc = AnalyticsService(
            agenda_service=flask_app.agenda_svc,
            assignments_service=flask_app.assignments_svc,
            config=flask_app.config,
            matcher=flask_app.matcher_service,
        )
        flask_app.whatsapp_svc = WhatsAppService(
            agenda_service=flask_app.agenda_svc,
            assignments_service=flask_app.assignments_svc,
            config=flask_app.config,
            matcher=flask_app.matcher_service,
        )
        flask_app.presidents_svc = PresidentsService(
            db=self.db,
            agenda_service=flask_app.agenda_svc,
            assignments_service=flask_app.assignments_svc,
            config=flask_app.config,
            matcher=flask_app.matcher_service,
        )
        self.client = flask_app.app.test_client()

    def tearDown(self):
        (
            flask_app.db,
            flask_app.agenda_svc,
            flask_app.assignments_svc,
            flask_app.analytics_svc,
            flask_app.whatsapp_svc,
            flask_app.presidents_svc,
        ) = self.orig_services
        self._tmp.cleanup()

    def test_home_renders_pure_sqlite_jw_ui(self):
        resp = self.client.get('/')
        self.assertEqual(resp.status_code, 200)
        html = resp.get_data(as_text=True)

        self.assertIn('jw-topbar', html)
        self.assertIn('settingsModal', html)
        self.assertIn('viewAnalytics', html)
        self.assertNotIn('sheetsConfigModal', html)
        self.assertNotIn('btnCopyTSV', html)
        self.assertNotIn('Google Sheets', html)

        idx_agenda = html.index('id="navTabAgenda"')
        idx_import = html.index('id="navTabImport"')
        idx_reminders = html.index('id="navTabReminders"')
        idx_presidents = html.index('id="navTabPresidents"')
        idx_analytics = html.index('id="navTabAnalytics"')
        self.assertLess(idx_agenda, idx_import)
        self.assertLess(idx_import, idx_reminders)
        self.assertLess(idx_reminders, idx_presidents)
        self.assertLess(idx_presidents, idx_analytics)

    def test_full_end_to_end_http_sqlite_flow(self):
        # 1. Settings & DB stats & Backup
        r_set = self.client.get('/api/settings')
        self.assertEqual(r_set.status_code, 200)
        self.assertIn('db_stats', r_set.get_json())

        r_bak = self.client.get('/api/database/backup')
        self.assertEqual(r_bak.status_code, 200)
        self.assertTrue(r_bak.data.startswith(b'SQLite format 3'))

        # 2. Agenda CRUD
        r_pub = self.client.post('/api/agenda/publishers', json={
            'nombre': 'Matías de Jesús',
            'telefono': '2221000001',
            'genero': 'Hno.',
        })
        self.assertEqual(r_pub.status_code, 200)
        self.assertEqual(len(self.client.get('/api/agenda').get_json()['records']), 1)

        # 3. Asignación individual + asistencia + analytics
        r_asig = self.client.post('/api/assignments/individual', json={
            'fecha': '2026-12-09',
            'asignacion_tipo': 'Lectura de la Biblia',
            'numero': 3,
            'sala': 'Sala Principal',
            'nombre_titular': 'Matías de Jesús',
        })
        self.assertEqual(r_asig.status_code, 200)
        row_num = r_asig.get_json()['rows'][0]['row_num']

        r_att = self.client.patch('/api/assignments/attendance', json={
            'row_num': row_num,
            'presento': 'Sí',
        })
        self.assertEqual(r_att.status_code, 200)

        r_an = self.client.get('/api/analytics')
        self.assertEqual(r_an.status_code, 200)
        self.assertEqual(r_an.get_json()['data']['kpis']['presentadas'], 1)

        # 4. Presidentes CRUD + Preview
        r_pres = self.client.post('/api/presidents', json={
            'nombre': 'Diego Francisco',
            'telefono': '2227167508',
        })
        self.assertEqual(r_pres.status_code, 200)

        r_prev = self.client.post('/api/presidents/message-preview', json={
            'fecha': '2026-12-09',
            'sala': 'Sala Principal',
            'nombre_presidente': 'Diego Francisco',
        })
        self.assertEqual(r_prev.status_code, 200)
        self.assertIn('Matías de Jesús', r_prev.get_json()['data']['mensaje'])

    def test_settings_put_saves_to_env_mocked(self):
        with patch.object(flask_app.config, 'save_env_updates', return_value=flask_app.config) as m_save:
            r_put = self.client.put('/api/settings', json={'coordinator_name': 'Nuevo Sup'})
            self.assertEqual(r_put.status_code, 200)
            m_save.assert_called_once()


if __name__ == '__main__':
    unittest.main(verbosity=2)
