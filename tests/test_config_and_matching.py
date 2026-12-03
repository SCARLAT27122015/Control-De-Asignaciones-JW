"""Pruebas unitarias para AppConfig (.env) y NameMatcherService."""

from datetime import date
import os
import sys
import tempfile
import unittest

SCRIPTS_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if SCRIPTS_DIR not in sys.path:
    sys.path.insert(0, SCRIPTS_DIR)

from config_service import AppConfig
from matching_service import NameMatcherService


class TestAppConfig(unittest.TestCase):
    def test_from_env_loads_values_and_calculates_meeting_dates(self):
        with tempfile.TemporaryDirectory() as tmp:
            env_path = os.path.join(tmp, '.env')
            with open(env_path, 'w', encoding='utf-8') as fh:
                fh.write(
                    "CONGREGATION_NAME=Test Norte\n"
                    "SQLITE_DB_PATH=test_cong.db\n"
                    "COORDINATOR_NAME=Carlos Ruiz\n"
                    "COORDINATOR_PHONE=5551112233\n"
                    "MEETING_WEEKDAY=THURSDAY\n"
                    "MEETING_WINDOW_DAYS=7\n"
                    "APP_LANGUAGE=es\n"
                    "WHATSAPP_COUNTRY_CODE=52\n"
                )
            saved_env = {k: os.environ.pop(k, None) for k in (
                'CONGREGATION_NAME', 'SQLITE_DB_PATH', 'COORDINATOR_NAME',
                'COORDINATOR_PHONE', 'MEETING_WEEKDAY', 'MEETING_WINDOW_DAYS',
                'APP_LANGUAGE', 'WHATSAPP_COUNTRY_CODE',
            )}
            try:
                cfg = AppConfig.from_env(base_dir=tmp, env_file=env_path)
                self.assertEqual(cfg.congregation_name, 'Test Norte')
                self.assertEqual(cfg.db_path, 'test_cong.db')
                self.assertEqual(cfg.resolved_db_path, os.path.join(tmp, 'test_cong.db'))
                self.assertEqual(cfg.coordinator['nombre'], 'Carlos Ruiz')
                self.assertEqual(cfg.coordinator['telefono'], '5551112233')
                self.assertEqual(cfg.meeting_weekday_int, 3)  # THURSDAY
                start, end = cfg.get_default_dates(ref_date=date(2026, 12, 1))
                self.assertEqual(start, '2026-12-03')
                self.assertEqual(end, '2026-12-10')
                self.assertEqual(cfg.format_friendly_date('2026-12-03'), '3 de diciembre 2026')
            finally:
                for k, v in saved_env.items():
                    if v is None:
                        os.environ.pop(k, None)
                    else:
                        os.environ[k] = v

    def test_save_env_updates_persists_settings(self):
        with tempfile.TemporaryDirectory() as tmp:
            env_path = os.path.join(tmp, '.env')
            cfg = AppConfig(base_dir=tmp)
            cfg.save_env_updates(
                {
                    'COORDINATOR_NAME': 'Pedro Nuevo',
                    'APP_LANGUAGE': 'en',
                },
                env_file=env_path,
            )
            self.assertEqual(cfg.coordinator_name, 'Pedro Nuevo')
            self.assertEqual(cfg.app_language, 'en')
            self.assertEqual(cfg.format_friendly_date('2026-12-09'), 'December 9, 2026')
            os.environ.pop('COORDINATOR_NAME', None)
            os.environ.pop('APP_LANGUAGE', None)


class TestNameMatcherService(unittest.TestCase):
    def setUp(self):
        self.matcher = NameMatcherService()
        self.official = [
            'Maritza Camacho Lopez',
            'Jahaziel Janai González Flores',
            'Matías de Jesús González',
            'Elvira Díaz Hernández',
        ]

    def test_exact_alias_and_fuzzy_matches(self):
        m_exact, s_exact, t_exact = self.matcher.find_best_match('Elvira Díaz Hernández', self.official)
        self.assertEqual((m_exact, s_exact, t_exact), ('Elvira Díaz Hernández', 1.0, 'exacto'))

        m_alias, _, t_alias = self.matcher.find_best_match('Maritza de Mtz.', self.official)
        self.assertEqual((m_alias, t_alias), ('Maritza Camacho Lopez', 'alias'))

        m_fuzzy, score_fuzzy, t_fuzzy = self.matcher.find_best_match('Matias de Jesus', self.official)
        self.assertEqual(m_fuzzy, 'Matías de Jesús González')
        self.assertEqual(t_fuzzy, 'fuzzy')
        self.assertGreaterEqual(score_fuzzy, 0.65)

    def test_match_with_log_records_changes(self):
        logs = []
        out = self.matcher.match_with_log('Matias de Jesus', self.official, 'Asignado', logs)
        self.assertEqual(out, 'Matías de Jesús González')
        self.assertEqual(len(logs), 1)
        self.assertEqual(logs[0]['context'], 'Asignado')


if __name__ == '__main__':
    unittest.main(verbosity=2)
