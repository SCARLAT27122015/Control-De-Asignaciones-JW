"""Servicio OOP para lectura inteligente de tableros semanales (Foto / PDF)."""

import base64
from datetime import date
import json
import re
import time
from typing import Optional

import pandas as pd
import requests

import agenda_service
from config_service import AppConfig, default_config
from matching_service import NameMatcherService
import wol_service


class BoardExtractorService:
    """Extrae asignaciones desde una foto o PDF, empareja nombres y verifica con jw.org."""

    VALID_KEYWORDS = (
        'lectura', 'empiece conversaciones', 'haga revisitas',
        'primera conversacion', 'primera conversación',
        'segunda conversacion', 'segunda conversación',
        'tercera conversacion', 'tercera conversación',
        'curso biblico', 'curso bíblico',
        'escenificacion', 'escenificación',
        'haga discipulos', 'haga discípulos', 'discurso',
    )

    def __init__(
        self,
        config: Optional[AppConfig] = None,
        matcher: Optional[NameMatcherService] = None,
    ):
        self.config = config or default_config
        self.matcher = matcher or NameMatcherService(aliases=self.config.custom_aliases)

    @staticmethod
    def parse_date_to_mmddyyyy(date_str: str) -> str:
        """Convierte texto como '16-Septiembre-2026' o '16/09/2026' a formato mm/dd/yyyy."""
        if not date_str:
            return date.today().strftime('%m/%d/%Y')

        meses = {
            'enero': '01', 'febrero': '02', 'marzo': '03', 'abril': '04', 'mayo': '05', 'junio': '06',
            'julio': '07', 'agosto': '08', 'septiembre': '09', 'octubre': '10', 'noviembre': '11', 'diciembre': '12',
        }
        clean = str(date_str).lower().strip()
        for m_name, m_num in meses.items():
            if m_name in clean:
                nums = re.findall(r'\d+', clean)
                if len(nums) >= 2:
                    day = nums[0].zfill(2)
                    year = nums[1] if len(nums[1]) == 4 else nums[0]
                    if len(nums[0]) == 4:
                        day = nums[1].zfill(2)
                        year = nums[0]
                    return f'{m_num}/{day}/{year}'

        try:
            dt = pd.to_datetime(date_str)
            return dt.strftime('%m/%d/%Y')
        except Exception:
            return str(date_str)

    @staticmethod
    def _canonical_base_name(tit: str, tit_lower: str) -> str:
        if 'lectura' in tit_lower:
            return 'Lectura de la Biblia'
        if 'empiece' in tit_lower:
            return 'Empiece conversaciones'
        if 'revisitas' in tit_lower:
            return 'Haga revisitas'
        if 'discípulos' in tit_lower or 'discipulos' in tit_lower:
            return 'Haga discípulos'
        if 'primera conversaci' in tit_lower:
            return 'Primera conversación'
        if 'segunda conversaci' in tit_lower:
            return 'Segunda conversación'
        if 'tercera conversaci' in tit_lower:
            return 'Tercera conversación'
        if 'curso' in tit_lower:
            return 'Curso bíblico'
        if 'escenificación' in tit_lower or 'escenificacion' in tit_lower:
            return 'Escenificación'
        if 'discurso' in tit_lower:
            return 'Discurso'
        return tit.split('.')[1].split('(')[0].strip() if '.' in tit else tit

    def _call_vision_api(self, file_bytes: bytes, mime_type: str) -> dict:
        api_key = self.config.get_gemini_api_key()
        if not api_key:
            raise ValueError(
                "No se encontró la clave GEMINI_API_KEY. Agrégala en config.json o en .env."
            )

        b64_data = base64.b64encode(file_bytes).decode('utf-8')
        prompt = (
            "Eres un extractor experto de asignaciones para la reunión Vida y Ministerio de los Testigos de Jehová.\n"
            "Analiza este documento (foto o PDF del programa semanal) y extrae:\n"
            "1. La fecha de la reunión (ejemplo: '16-Septiembre-2026').\n"
            "2. La asignación de 'Lectura de la Biblia' y todas las asignaciones de la sección 'SEAMOS MEJORES MAESTROS' "
            "(ejemplos: 'Empiece conversaciones', 'Haga revisitas', 'Haga discípulos', 'Primera conversación', "
            "'Segunda conversación', 'Tercera conversación', 'Curso bíblico', 'Escenificación', 'Discurso').\n"
            "Ignora cualquier otra sección (canciones, presidente, oraciones, tesoros perlas, nuestra vida cristiana).\n\n"
            "Para cada asignación, extrae:\n"
            "- numero: el número de asignación (ej. 3, 4, 5, 6, 7).\n"
            "- titulo: el número de asignación concatenado con el nombre de la asignación (ej. '3 Lectura de la Biblia').\n"
            "- sala_auxiliar (columna izquierda o Sala Auxiliar): estudiante y ayudante (null si no hay).\n"
            "- auditorio_principal (columna derecha o Auditorio Principal): estudiante y ayudante (null si no hay).\n\n"
            "Responde ÚNICAMENTE un JSON válido con esta estructura:\n"
            "{\n"
            '  "fecha": "16-Septiembre-2026",\n'
            '  "asignaciones": [\n'
            "    {\n"
            '      "numero": 3,\n'
            '      "titulo": "3 Lectura de la Biblia",\n'
            '      "sala_auxiliar": {"estudiante": "Alberto Vicente", "ayudante": null},\n'
            '      "auditorio_principal": {"estudiante": "Matias de Jesus", "ayudante": null}\n'
            "    }\n"
            "  ]\n"
            "}"
        )

        last_error = None
        for _ in range(3):
            for model_name in self.config.gemini_models:
                url = (
                    f"https://generativelanguage.googleapis.com/v1beta/models/"
                    f"{model_name}:generateContent?key={api_key}"
                )
                payload = {
                    'contents': [{
                        'parts': [
                            {'text': prompt},
                            {'inline_data': {'mime_type': mime_type, 'data': b64_data}},
                        ],
                    }],
                    'generationConfig': {'response_mime_type': 'application/json'},
                }
                try:
                    res = requests.post(url, json=payload, timeout=40)
                    if res.status_code == 200:
                        content = res.json()['candidates'][0]['content']['parts'][0]['text']
                        return json.loads(content)
                    if res.status_code in (503, 429):
                        last_error = f"{model_name} ({res.status_code}): alta demanda temporal, reintentando..."
                        time.sleep(2)
                    else:
                        last_error = f"{model_name} ({res.status_code}): {res.text}"
                except Exception as exc:
                    last_error = f"{model_name}: {exc}"
                    time.sleep(1)

        raise ValueError(f"Error de lectura automática del documento: {last_error}")

    def extract_from_file(
        self,
        file_bytes: bytes,
        mime_type: str,
        sheet_id: Optional[str] = None,
    ) -> dict:
        """Extrae asignaciones desde un PDF o imagen y las cruza con el directorio."""
        resolved_sheet_id = self.config.resolve_sheet_id(sheet_id)
        extracted_json = self._call_vision_api(file_bytes, mime_type)

        fecha_cruda = extracted_json.get('fecha', '')
        fecha_formateada = self.parse_date_to_mmddyyyy(fecha_cruda)

        df_tel = agenda_service.read_agenda_dataframe(
            resolved_sheet_id, self.config.sheet_name_agenda
        ).rename(str.lower, axis='columns')
        official_names = [n for n in df_tel['nombre'].dropna().tolist() if n]

        rows = []
        audit_logs = []

        for asig in extracted_json.get('asignaciones', []):
            tit = str(asig.get('titulo', '')).strip()
            tit_lower = tit.lower()
            if not any(kw in tit_lower for kw in self.VALID_KEYWORDS):
                continue

            num = asig.get('numero')
            if num is not None and str(num).strip():
                num_str = str(num).strip().rstrip('.')
            else:
                m = re.match(r'^\s*(\d+)', tit)
                num_str = m.group(1) if m else ''

            base_nombre = self._canonical_base_name(tit, tit_lower)
            asig_nombre = f"{num_str} {base_nombre}" if num_str else base_nombre

            for sala_key, sala_nombre in [
                ('auditorio_principal', 'Sala Principal'),
                ('sala_auxiliar', 'Segunda Sala'),
            ]:
                info = asig.get(sala_key)
                if not info:
                    continue

                estudiante = info.get('estudiante')
                ayudante = info.get('ayudante')

                if estudiante and str(estudiante).strip():
                    est_clean = str(estudiante).strip()
                    matched_est, score_est, type_est = self.matcher.find_best_match(est_clean, official_names)
                    if matched_est != est_clean or type_est == 'no_encontrado':
                        audit_logs.append({
                            'original': est_clean,
                            'matched': matched_est,
                            'score': score_est,
                            'type': type_est,
                        })
                    rows.append({
                        'Fecha': fecha_formateada,
                        'Asignación': asig_nombre,
                        'Nombre': matched_est,
                        'Nombre_Original': est_clean,
                        'Presentó': '',
                        'Es titular': 'Sí',
                        'Sala': sala_nombre,
                        'Comentarios': '',
                        'Titulo en el Programa': asig_nombre,
                        '¿Quién cubre?': '',
                        'Enlace': '',
                    })

                if ayudante and str(ayudante).strip():
                    ayu_clean = str(ayudante).strip()
                    matched_ayu, score_ayu, type_ayu = self.matcher.find_best_match(ayu_clean, official_names)
                    if matched_ayu != ayu_clean or type_ayu == 'no_encontrado':
                        audit_logs.append({
                            'original': ayu_clean,
                            'matched': matched_ayu,
                            'score': score_ayu,
                            'type': type_ayu,
                        })
                    rows.append({
                        'Fecha': fecha_formateada,
                        'Asignación': asig_nombre,
                        'Nombre': matched_ayu,
                        'Nombre_Original': ayu_clean,
                        'Presentó': '',
                        'Es titular': 'No',
                        'Sala': sala_nombre,
                        'Comentarios': '',
                        'Titulo en el Programa': asig_nombre,
                        '¿Quién cubre?': '',
                        'Enlace': '',
                    })

        wol_check = wol_service.verify_and_enrich_rows(fecha_formateada, rows, auto_fetch=False)
        rows = wol_check['rows']

        tsv_lines = [
            "\t".join([
                r['Fecha'],
                r['Asignación'],
                r['Nombre'],
                r['Presentó'],
                r['Es titular'],
                r['Sala'],
                r['Comentarios'],
                r['Titulo en el Programa'],
                r['¿Quién cubre?'],
                r['Enlace'],
            ])
            for r in rows
        ]

        return {
            'fecha_cruda': fecha_cruda,
            'fecha_formateada': fecha_formateada,
            'rows': rows,
            'tsv': "\n".join(tsv_lines),
            'audit_logs': audit_logs,
            'official_names': sorted(list(set(official_names))),
            'total': len(rows),
            'wol_verification': {
                'manifest_found': wol_check['manifest_found'],
                'week': wol_check['wol_week'],
                'warnings': wol_check['warnings'],
                'matched_count': wol_check['matched_count'],
            },
        }
