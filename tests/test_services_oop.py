"""Pruebas unitarias OOP para Agenda, Asignaciones, WhatsApp, Presidentes, Extractor y WOL."""

import json
import os
import sys
import tempfile
import unittest
from unittest.mock import MagicMock, patch

import pandas as pd

SCRIPTS_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if SCRIPTS_DIR not in sys.path:
    sys.path.insert(0, SCRIPTS_DIR)

import agenda_service
from agenda_service import AgendaService, AgendaValidationError
from analytics_service import AnalyticsService
import assignments_service
from assignments_service import AssignmentsService
from board_extractor_service import BoardExtractorService
from config_service import AppConfig
from matching_service import NameMatcherService
import presidents_service
from presidents_service import PresidentsService
from whatsapp_service import WhatsAppService
import wol_service
from wol_service import WolManifestService


class FakeWorksheet:
    def __init__(self, rows):
        self.rows = [list(r) for r in rows]

    def get_all_values(self):
        return [list(r) for r in self.rows]

    def update(self, rng, values, value_input_option=None):
        if rng.startswith('A1'):
            self.rows = [list(r) for r in values]
            return
        start_row = int(''.join(ch for ch in rng.split(':')[0] if ch.isdigit()))
        for idx, row_vals in enumerate(values):
            target = start_row - 1 + idx
            while len(self.rows) <= target:
                self.rows.append([])
            self.rows[target] = list(row_vals)

    def append_rows(self, values, value_input_option=None):
        for r in values:
            self.rows.append(list(r))

    def delete_rows(self, row_num):
        self.rows.pop(row_num - 1)


class TestServicesOOP(unittest.TestCase):
    def setUp(self):
        self.config = AppConfig(
            congregation_name='Balcones Test',
            sheet_id='sheet_test',
            coordinator_name='Diego Test',
            coordinator_phone='2227167508',
            whatsapp_country_code='52',
        )
        self.matcher = NameMatcherService(aliases=self.config.custom_aliases)
        self.agenda_svc = AgendaService(config=self.config)
        self.asig_svc = AssignmentsService(config=self.config)
        self.wa_svc = WhatsAppService(config=self.config, matcher=self.matcher)
        self.pres_svc = PresidentsService(config=self.config, matcher=self.matcher)
        self.board_svc = BoardExtractorService(config=self.config, matcher=self.matcher)

    def test_agenda_service_crud_and_duplicate_lock(self):
        fake_ws = FakeWorksheet([
            ['id_todos', 'nombre', 'telefono', 'estatus', 'género'],
            ['1', 'Carlos Méndez', '2221112233', '1', 'Hno.'],
            ['2', 'Ana López', '2224445566', '0', 'Hna.'],
        ])
        with (
            patch.object(agenda_service, '_get_service_account_credentials', return_value=(object(), 'svc@test')),
            patch.object(agenda_service, '_open_gspread_worksheet', return_value=fake_ws),
            patch.object(agenda_service, 'get_write_status', return_value={'configured': True, 'mode': 'service_account'}),
        ):
            active_names = self.agenda_svc.get_official_names(only_active=True)
            self.assertEqual(active_names, ['Carlos Méndez'])

            dup = self.agenda_svc.create_publisher(
                None, nombre='Nuevo Hermano', telefono='2221112233', genero='Hno.', force=False
            )
            self.assertTrue(dup['needs_confirmation'])

            created = self.agenda_svc.create_publisher(
                None, nombre='Bernardo Cruz', telefono='2228889999', genero='Hno.', force=True
            )
            self.assertFalse(created['needs_confirmation'])
            self.assertEqual(created['publisher']['id_todos'], 3)

    def test_whatsapp_service_pair_single_and_substitutions(self):
        df_asig = pd.DataFrame([
            {
                'Fecha': '12/09/2026', 'Asignación': '3 Lectura de la Biblia', 'Nombre': 'Matias de Jesus',
                'Presentó': '', 'Es titular': 'Sí', 'Sala': 'Sala Principal',
                'Comentarios': '', 'Titulo en el Programa': '3 Lectura de la Biblia',
                '¿Quién cubre?': '', 'Enlace': 'https://wol.jw.org/es/wol/d/r4/lp-s/202026405',
            },
            {
                'Fecha': '12/09/2026', 'Asignación': '4 Empiece conversaciones', 'Nombre': 'Ana López',
                'Presentó': 'No', 'Es titular': 'Sí', 'Sala': 'Sala Principal',
                'Comentarios': '', 'Titulo en el Programa': '4 Empiece conversaciones',
                '¿Quién cubre?': 'Marta Silva', 'Enlace': '',
            },
            {
                'Fecha': '12/09/2026', 'Asignación': '4 Empiece conversaciones', 'Nombre': 'Rosa Morales',
                'Presentó': '', 'Es titular': 'No', 'Sala': 'Sala Principal',
                'Comentarios': '', 'Titulo en el Programa': '4 Empiece conversaciones',
                '¿Quién cubre?': '', 'Enlace': '',
            },
        ])
        df_tel = pd.DataFrame([
            {'id_todos': '1', 'nombre': 'Matías de Jesús', 'telefono': '2221000001', 'estatus': '1', 'género': 'Hno.'},
            {'id_todos': '2', 'nombre': 'Ana López', 'telefono': '2221000002', 'estatus': '1', 'género': 'Hna.'},
            {'id_todos': '3', 'nombre': 'Marta Silva', 'telefono': '2221000003', 'estatus': '1', 'género': 'Hna.'},
            {'id_todos': '4', 'nombre': 'Rosa Morales', 'telefono': '2221000004', 'estatus': '1', 'género': 'Hna.'},
        ])

        with (
            patch.object(assignments_service, 'read_assignments_dataframe', return_value=df_asig),
            patch.object(agenda_service, 'read_agenda_dataframe', return_value=df_tel),
            patch.object(wol_service, 'get_week_program_for_date', return_value={'found': False}),
        ):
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

            # El mensaje al ayudante debe apuntar a quien cubre como titular
            self.assertIn('Marta Silva', ayudante['mensaje'])
            self.assertIn('2221000003', ayudante['mensaje'])

    def test_presidents_service_builds_message_and_handles_single_row(self):
        df_asig = pd.DataFrame([
            {
                'Fecha': '2026-12-09', 'Asignación': '7 Curso bíblico', 'Nombre': 'Ana López',
                'Presentó': '', 'Es titular': 'Sí', 'Sala': 'Segunda Sala',
                'Comentarios': '', 'Titulo en el Programa': '7 Curso bíblico',
                '¿Quién cubre?': 'Marta Silva', 'Enlace': '',
            }
        ])
        df_tel = pd.DataFrame([
            {'nombre': 'Ana López', 'telefono': '2221000002', 'estatus': '1'},
            {'nombre': 'Marta Silva', 'telefono': '2221000003', 'estatus': '1'},
        ])
        with (
            patch.object(assignments_service, 'read_assignments_dataframe', return_value=df_asig),
            patch.object(agenda_service, 'read_agenda_dataframe', return_value=df_tel),
        ):
            msg_res = self.pres_svc.build_message(
                sheet_id=None,
                fecha='2026-12-09',
                sala='Segunda Sala',
                nombre_presidente='Josué Bautista',
                telefono_presidente='2228652453',
            )
            self.assertEqual(msg_res['total_asignaciones'], 1)
            self.assertIn('Marta Silva (Cel: 2221000003)', msg_res['mensaje'])
            self.assertIn('phone=+522228652453', msg_res['wa_url'])

    def test_board_extractor_service_with_mocked_vision_and_wol(self):
        fake_ai_payload = {
            'fecha': '16-Septiembre-2026',
            'asignaciones': [
                {
                    'numero': 3,
                    'titulo': '3 Lectura de la Biblia',
                    'auditorio_principal': {'estudiante': 'Matias de Jesus', 'ayudante': None},
                    'sala_auxiliar': {'estudiante': 'Alberto', 'ayudante': None},
                }
            ],
        }
        fake_resp = MagicMock()
        fake_resp.status_code = 200
        fake_resp.json.return_value = {
            'candidates': [{'content': {'parts': [{'text': json.dumps(fake_ai_payload)}]}}]
        }
        df_tel = pd.DataFrame([
            {'nombre': 'Matías de Jesús', 'telefono': '2221000001', 'estatus': '1'},
            {'nombre': 'Alberto Vicente', 'telefono': '2221000009', 'estatus': '1'},
        ])
        self.config.gemini_api_key = 'fake_key'

        with (
            patch('board_extractor_service.requests.post', return_value=fake_resp),
            patch.object(agenda_service, 'read_agenda_dataframe', return_value=df_tel),
            patch.object(wol_service, 'verify_and_enrich_rows', return_value={
                'manifest_found': True, 'wol_week': {'week_title': '14-20 sep'}, 'rows': [
                    {
                        'Fecha': '09/16/2026', 'Asignación': '3 Lectura de la Biblia',
                        'Nombre': 'Matías de Jesús', 'Presentó': '', 'Es titular': 'Sí',
                        'Sala': 'Sala Principal', 'Comentarios': '',
                        'Titulo en el Programa': '3 Lectura de la Biblia',
                        '¿Quién cubre?': '', 'Enlace': 'https://wol.jw.org/test',
                    }
                ], 'warnings': [], 'matched_count': 1,
            }),
        ):
            out = self.board_svc.extract_from_file(b'imgbytes', 'image/png')
            self.assertEqual(out['fecha_formateada'], '09/16/2026')
            self.assertEqual(out['total'], 1)
            self.assertIn('https://wol.jw.org/test', out['tsv'])

    def test_wol_manifest_service_fuzzy_match(self):
        with tempfile.TemporaryDirectory() as tmp:
            mpath = os.path.join(tmp, 'manifest.json')
            svc = WolManifestService(manifest_path=mpath)
            matched = svc.match_assignment(
                'Empiecen conversaciones',
                [{'asignacion': '4. Empecemos conversaciones', 'numero': 4, 'enlace_texto': 'https://wol.jw.org/ok'}],
            )
            self.assertIsNotNone(matched)
            self.assertEqual(matched['match']['asignacion'], '4. Empecemos conversaciones')

    def test_assignments_service_individual_and_list_pagination(self):
        fake_ws = FakeWorksheet([
            ['Fecha', 'Asignación', 'Nombre', 'Presentó', 'Es titular', 'Sala', 'Comentarios', 'Titulo en el Programa', '¿Quién cubre?', 'Enlace'],
        ])
        agenda_recs = [{'id_todos': 1, 'nombre': 'Matías de Jesús', 'telefono': '2221000001', 'estatus': '1', 'género': 'Hno.'}]
        with (
            patch.object(agenda_service, 'read_agenda_records', return_value=agenda_recs),
            patch.object(assignments_service, 'read_agenda_records', return_value=agenda_recs),
            patch.object(agenda_service, 'get_write_status', return_value={'configured': True, 'mode': 'service_account'}),
            patch.object(assignments_service, '_open_assignments_worksheet', return_value=fake_ws),
        ):
            res = self.asig_svc.create_individual(
                sheet_id=None,
                fecha='2026-12-09',
                asignacion_tipo='Lectura de la Biblia',
                numero='3',
                sala='Sala Principal',
                nombre_titular='Matías de Jesús',
                tiene_ayudante=True,
                nombre_ayudante='Ignorado',
            )
            self.assertEqual(res['inserted'], 1)
            self.assertEqual(res['rows'][0]['Es titular'], 'Sí')

            with (
                patch.object(agenda_service, '_get_service_account_credentials', return_value=(object(), 'svc@test')),
            ):
                view = self.asig_svc.list_view(scope='all', page=1, page_size=50)
                self.assertEqual(view['filtered_count'], 1)
                self.assertEqual(view['records'][0]['Nombre'], 'Matías de Jesús')

    def test_analytics_service_kpis_filters_and_charts(self):
        asig_records = [
            {
                'row_num': 2, 'Fecha': '10/21/2026', 'fecha_iso': '2026-10-21',
                'Asignación': '3 Lectura de la Biblia', 'Titulo en el Programa': '3 Lectura de la Biblia',
                'Nombre': 'Matias de Jesus', 'Presentó': 'Sí', 'Es titular': 'Sí',
                'Sala': 'Sala Principal', 'Comentarios': '', '¿Quién cubre?': '', 'Enlace': '',
            },
            {
                'row_num': 3, 'Fecha': '10/21/2026', 'fecha_iso': '2026-10-21',
                'Asignación': '4 Empiece conversaciones', 'Titulo en el Programa': '4 Empiece conversaciones',
                'Nombre': 'Ana Lopez', 'Presentó': 'No', 'Es titular': 'Sí',
                'Sala': 'Segunda Sala', 'Comentarios': '', '¿Quién cubre?': 'Marta Silva', 'Enlace': '',
            },
            {
                'row_num': 4, 'Fecha': '12/09/2026', 'fecha_iso': '2026-12-09',
                'Asignación': '4 Empiece conversaciones', 'Titulo en el Programa': '4 Empiece conversaciones',
                'Nombre': 'Rosa Morales', 'Presentó': '', 'Es titular': 'No',
                'Sala': 'Segunda Sala', 'Comentarios': '', '¿Quién cubre?': '', 'Enlace': '',
            },
        ]
        agenda_records = [
            {'id_todos': 1, 'nombre': 'Matías de Jesús', 'telefono': '2221000001', 'estatus': '1', 'género': 'Hno.'},
            {'id_todos': 2, 'nombre': 'Ana López', 'telefono': '2221000002', 'estatus': '1', 'género': 'Hna.'},
            {'id_todos': 3, 'nombre': 'Marta Silva', 'telefono': '2221000003', 'estatus': '1', 'género': 'Hna.'},
            {'id_todos': 4, 'nombre': 'Rosa Morales', 'telefono': '2221000004', 'estatus': '1', 'género': 'Hna.'},
        ]
        svc = AnalyticsService(config=self.config, matcher=self.matcher)
        with (
            patch.object(assignments_service, 'read_assignments_records', return_value=asig_records),
            patch.object(agenda_service, 'read_agenda_records', return_value=agenda_records),
        ):
            all_data = svc.build_dashboard_data()
            self.assertEqual(all_data['kpis']['total'], 3)
            self.assertEqual(all_data['kpis']['presentadas'], 1)
            self.assertEqual(all_data['kpis']['no_presentadas'], 1)
            self.assertEqual(all_data['kpis']['por_presentar'], 1)
            self.assertEqual(all_data['kpis']['sala_principal'], 1)
            self.assertEqual(all_data['kpis']['segunda_sala'], 2)
            self.assertEqual(all_data['kpis']['responsable'], 2)
            self.assertEqual(all_data['kpis']['ayudante'], 1)
            self.assertEqual(all_data['kpis']['con_cobertura'], 1)
            self.assertEqual(all_data['charts']['top_substitutes']['labels'], ['Marta Silva'])

            # Filtrado por publicador incluyendo quien cubre
            by_marta = svc.build_dashboard_data(nombre='Marta Silva')
            self.assertEqual(by_marta['kpis']['total'], 1)
            self.assertEqual(by_marta['records'][0]['quien_cubre'], 'Marta Silva')


if __name__ == '__main__':
    unittest.main(verbosity=2)
