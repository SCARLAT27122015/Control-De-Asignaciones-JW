"""Pruebas unitarias OOP 100% SQLite para todos los servicios del sistema."""

import json
import os
import sys
import tempfile
import unittest
from unittest.mock import MagicMock, patch

SCRIPTS_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if SCRIPTS_DIR not in sys.path:
    sys.path.insert(0, SCRIPTS_DIR)

from agenda_service import AgendaService
from analytics_service import AnalyticsService
from assignments_service import AssignmentsService
from board_extractor_service import BoardExtractorService
from config_service import AppConfig
from db_service import SQLiteDatabase
from matching_service import NameMatcherService
from presidents_service import PresidentsService
from whatsapp_service import WhatsAppService
import wol_service
from wol_service import WolManifestService


class TestServicesOOPSQLite(unittest.TestCase):
    def setUp(self):
        self._tmp_dir = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self._tmp_dir.name, 'test_vida_ministerio.db')
        self.config = AppConfig(
            base_dir=self._tmp_dir.name,
            congregation_name='Balcones Test',
            db_path=self.db_path,
            coordinator_name='Diego Test',
            coordinator_phone='2227167508',
            whatsapp_country_code='52',
        )
        self.db = SQLiteDatabase(self.db_path)
        self.matcher = NameMatcherService(aliases=self.config.custom_aliases)
        self.agenda_svc = AgendaService(db=self.db, config=self.config)
        self.asig_svc = AssignmentsService(db=self.db, agenda_service=self.agenda_svc, config=self.config)
        self.analytics_svc = AnalyticsService(
            agenda_service=self.agenda_svc,
            assignments_service=self.asig_svc,
            config=self.config,
            matcher=self.matcher,
        )
        self.wa_svc = WhatsAppService(
            agenda_service=self.agenda_svc,
            assignments_service=self.asig_svc,
            config=self.config,
            matcher=self.matcher,
        )
        self.pres_svc = PresidentsService(
            db=self.db,
            agenda_service=self.agenda_svc,
            assignments_service=self.asig_svc,
            config=self.config,
            matcher=self.matcher,
        )
        self.board_svc = BoardExtractorService(
            agenda_service=self.agenda_svc,
            config=self.config,
            matcher=self.matcher,
        )

    def tearDown(self):
        self._tmp_dir.cleanup()

    def test_agenda_service_sqlite_crud_and_duplicate_lock(self):
        self.agenda_svc.create_publisher(nombre='Carlos Méndez', telefono='2221112233', genero='Hno.')
        ana = self.agenda_svc.create_publisher(nombre='Ana López', telefono='2224445566', genero='Hna.')
        self.agenda_svc.set_status(ana['publisher']['id_todos'], estatus='0')

        active_names = self.agenda_svc.get_official_names(only_active=True)
        self.assertEqual(active_names, ['Carlos Méndez'])

        dup = self.agenda_svc.create_publisher(nombre='Nuevo Hermano', telefono='2221112233', genero='Hno.', force=False)
        self.assertTrue(dup['needs_confirmation'])

        created = self.agenda_svc.create_publisher(nombre='Bernardo Cruz', telefono='2228889999', genero='Hno.', force=True)
        self.assertFalse(created['needs_confirmation'])
        self.assertEqual(created['publisher']['id_todos'], 3)

        self.agenda_svc.update_publisher(
            created['publisher']['id_todos'],
            nombre='Bernardo Cruz Jr',
            telefono='2228880000',
            genero='Hno.',
            estatus='1',
            force=True,
        )
        deleted = self.agenda_svc.delete_publisher(created['publisher']['id_todos'])
        self.assertEqual(deleted['nombre'], 'Bernardo Cruz Jr')

    def test_assignments_and_whatsapp_substitutions(self):
        for nom, tel, gen in [
            ('Matías de Jesús', '2221000001', 'Hno.'),
            ('Ana López', '2221000002', 'Hna.'),
            ('Marta Silva', '2221000003', 'Hna.'),
            ('Rosa Morales', '2221000004', 'Hna.'),
        ]:
            self.agenda_svc.create_publisher(nombre=nom, telefono=tel, genero=gen)

        ind = self.asig_svc.create_individual(
            fecha='2026-12-09',
            asignacion_tipo='Lectura de la Biblia',
            numero='3',
            sala='Sala Principal',
            nombre_titular='Matías de Jesús',
            tiene_ayudante=True,
            nombre_ayudante='Ignorado',
            enlace='https://wol.jw.org/es/wol/d/r4/lp-s/202026405',
        )
        self.assertEqual(ind['inserted'], 1)
        self.assertEqual(ind['rows'][0]['Es titular'], 'Sí')

        pair = self.asig_svc.create_individual(
            fecha='2026-12-09',
            asignacion_tipo='Empiece conversaciones',
            numero='4',
            sala='Sala Principal',
            nombre_titular='Ana López',
            tiene_ayudante=True,
            nombre_ayudante='Rosa Morales',
        )
        self.assertEqual(pair['inserted'], 2)

        # Marcar cobertura sobre Ana López (Titular)
        tit_row_num = pair['rows'][0]['row_num']
        self.asig_svc.set_cover(row_num=tit_row_num, nombre_original='Ana López', quien_cubre='Marta Silva')

        with patch.object(wol_service, 'get_week_program_for_date', return_value={'found': False}):
            res = self.wa_svc.process_assignments(start_date='2026-12-09', end_date='2026-12-09')
            self.assertEqual(res['total'], 3)
            lectura, tit_sub, ayudante = res['items']

            self.assertEqual(lectura['tipo'], 'Individual')
            self.assertEqual(lectura['destinatario_nombre'], 'Matías de Jesús')
            self.assertEqual(lectura['destinatario_tel'], '2221000001')

            self.assertEqual(tit_sub['tipo'], 'Pareja')
            self.assertTrue(tit_sub['es_sustituto'])
            self.assertEqual(tit_sub['destinatario_nombre'], 'Marta Silva')
            self.assertIn('Rosa Morales', tit_sub['mensaje'])

            # El mensaje al ayudante debe apuntar al reemplazo del titular
            self.assertIn('Marta Silva', ayudante['mensaje'])
            self.assertIn('2221000003', ayudante['mensaje'])

    def test_presidents_crud_and_message_builder(self):
        for nom, tel, gen in [
            ('Ana López', '2221000002', 'Hna.'),
            ('Marta Silva', '2221000003', 'Hna.'),
        ]:
            self.agenda_svc.create_publisher(nombre=nom, telefono=tel, genero=gen)

        p1 = self.pres_svc.create(nombre='Carlos Méndez', telefono='2221112233')
        p2 = self.pres_svc.create(nombre='Alberto Díaz', telefono='2229998877')
        self.assertEqual([r['Nombre'] for r in self.pres_svc.read_records()], ['Alberto Díaz', 'Carlos Méndez'])

        dup = self.pres_svc.create(nombre='Otro', telefono='2221112233', force=False)
        self.assertTrue(dup['needs_confirmation'])

        self.asig_svc.create_individual(
            fecha='2026-12-09',
            asignacion_tipo='Curso bíblico',
            numero='7',
            sala='Segunda Sala',
            nombre_titular='Ana López',
            tiene_ayudante=False,
        )
        asig_id = self.asig_svc.read_records()[0]['row_num']
        self.asig_svc.set_cover(row_num=asig_id, nombre_original='Ana López', quien_cubre='Marta Silva')

        msg = self.pres_svc.build_message(
            fecha='2026-12-09',
            sala='Segunda Sala',
            nombre_presidente='Alberto Díaz',
        )
        self.assertEqual(msg['total_asignaciones'], 1)
        self.assertIn('Marta Silva (Cel: 2221000003)', msg['mensaje'])
        self.assertIn('phone=+522229998877', msg['wa_url'])

        self.pres_svc.delete(row_num=p1['president']['row_num'])
        self.assertEqual([r['Nombre'] for r in self.pres_svc.read_records()], ['Alberto Díaz'])

    def test_analytics_kpis_attendance_and_filters(self):
        for nom, tel, gen in [
            ('Matías de Jesús', '2221000001', 'Hno.'),
            ('Ana López', '2221000002', 'Hna.'),
            ('Marta Silva', '2221000003', 'Hna.'),
            ('Rosa Morales', '2221000004', 'Hna.'),
        ]:
            self.agenda_svc.create_publisher(nombre=nom, telefono=tel, genero=gen)

        r1 = self.asig_svc.create_individual(
            fecha='2026-10-21', asignacion_tipo='Lectura de la Biblia', numero='3',
            sala='Sala Principal', nombre_titular='Matías de Jesús',
        )
        r2 = self.asig_svc.create_individual(
            fecha='2026-12-09', asignacion_tipo='Empiece conversaciones', numero='4',
            sala='Segunda Sala', nombre_titular='Ana López',
            tiene_ayudante=True, nombre_ayudante='Rosa Morales',
        )
        self.asig_svc.set_attendance(row_num=r1['rows'][0]['row_num'], presento='Sí')
        self.asig_svc.set_cover(row_num=r2['rows'][0]['row_num'], nombre_original='Ana López', quien_cubre='Marta Silva')

        data = self.analytics_svc.build_dashboard_data()
        self.assertEqual(data['kpis']['total'], 3)
        self.assertEqual(data['kpis']['presentadas'], 1)
        self.assertEqual(data['kpis']['no_presentadas'], 1)
        self.assertEqual(data['kpis']['por_presentar'], 1)
        self.assertEqual(data['kpis']['sala_principal'], 1)
        self.assertEqual(data['kpis']['segunda_sala'], 2)
        self.assertEqual(data['kpis']['responsable'], 2)
        self.assertEqual(data['kpis']['ayudante'], 1)
        self.assertEqual(data['kpis']['con_cobertura'], 1)

        by_marta = self.analytics_svc.build_dashboard_data(nombre='Marta Silva')
        self.assertEqual(by_marta['kpis']['total'], 1)
        self.assertEqual(by_marta['records'][0]['quien_cubre'], 'Marta Silva')

    def test_board_extractor_with_sqlite_and_mocked_vision(self):
        self.agenda_svc.create_publisher(nombre='Matías de Jesús', telefono='2221000001', genero='Hno.')
        self.config.gemini_api_key = 'fake_key'

        fake_ai_payload = {
            'fecha': '16-Septiembre-2026',
            'asignaciones': [
                {
                    'numero': 3,
                    'titulo': '3 Lectura de la Biblia',
                    'auditorio_principal': {'estudiante': 'Matias de Jesus', 'ayudante': None},
                    'sala_auxiliar': None,
                }
            ],
        }
        fake_resp = MagicMock()
        fake_resp.status_code = 200
        fake_resp.json.return_value = {
            'candidates': [{'content': {'parts': [{'text': json.dumps(fake_ai_payload)}]}}]
        }

        with (
            patch('board_extractor_service.requests.post', return_value=fake_resp),
            patch.object(wol_service, 'verify_and_enrich_rows', return_value={
                'manifest_found': True,
                'wol_week': {'week_title': '14-20 sep'},
                'rows': [{
                    'Fecha': '09/16/2026', 'Asignación': '3 Lectura de la Biblia',
                    'Nombre': 'Matías de Jesús', 'Presentó': '', 'Es titular': 'Sí',
                    'Sala': 'Sala Principal', 'Comentarios': '',
                    'Titulo en el Programa': '3 Lectura de la Biblia',
                    '¿Quién cubre?': '', 'Enlace': 'https://wol.jw.org/test',
                }],
                'warnings': [],
                'matched_count': 1,
            }),
        ):
            out = self.board_svc.extract_from_file(b'imgbytes', 'image/png')
            self.assertEqual(out['fecha_formateada'], '09/16/2026')
            self.assertEqual(out['total'], 1)
            self.assertEqual(out['rows'][0]['Nombre'], 'Matías de Jesús')
            self.assertNotIn('tsv', out)

    def test_wol_manifest_service_and_db_backup(self):
        svc = WolManifestService(manifest_path=os.path.join(self._tmp_dir.name, 'manifest.json'))
        matched = svc.match_assignment(
            'Empiecen conversaciones',
            [{'asignacion': '4. Empecemos conversaciones', 'numero': 4, 'enlace_texto': 'https://wol.jw.org/ok'}],
        )
        self.assertIsNotNone(matched)
        backup_bytes = self.db.export_backup_bytes()
        self.assertTrue(backup_bytes.startswith(b'SQLite format 3'))

    def test_phone_digits_cleaned_on_upload_form_and_presidents(self):
        # Formulario de publicadores (create & update)
        created = self.agenda_svc.create_publisher(
            nombre='Pedro Ramírez',
            telefono='(222) 123-45/67',
            genero='Hno.',
        )
        self.assertEqual(created['publisher']['telefono'], '2221234567')

        updated = self.agenda_svc.update_publisher(
            created['publisher']['id_todos'],
            nombre='Pedro Ramírez',
            telefono='222/987\\65.43',
            genero='Hno.',
            estatus='1',
            force=True,
        )
        self.assertEqual(updated['publisher']['telefono'], '2229876543')

        # Subida de archivo CSV (parse + commit_upload)
        csv_bytes = (
            "nombre,telefono,genero\n"
            "Elena Soto,222-333/44-55,Hna.\n"
            "Luis Vega,2226667788.0,Hno.\n"
        ).encode('utf-8')
        analysis = self.agenda_svc.analyze_upload(csv_bytes, 'agenda.csv', mode='append')
        self.assertEqual(analysis['rows'][0]['telefono'], '2223334455')
        self.assertEqual(analysis['rows'][1]['telefono'], '2226667788')
        committed = self.agenda_svc.commit_upload('append', analysis['rows'])
        saved_phones = {r['nombre']: r['telefono'] for r in committed['records']}
        self.assertEqual(saved_phones['Elena Soto'], '2223334455')
        self.assertEqual(saved_phones['Luis Vega'], '2226667788')

        # Formulario de presidentes
        pres = self.pres_svc.create(nombre='Mario Pérez', telefono='(222) 555/00-11')
        self.assertEqual(pres['president']['Telefono'], '2225550011')


if __name__ == '__main__':
    unittest.main(verbosity=2)
