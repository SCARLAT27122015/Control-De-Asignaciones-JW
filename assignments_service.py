"""Servicios OOP para gestión de asignaciones semanales en SQLite local."""

from datetime import date, datetime, timedelta
from typing import Optional

import pandas as pd

from agenda_service import AgendaService, AgendaValidationError, strip_accents_lower
from config_service import AppConfig, default_config
from db_service import SQLiteDatabase

ASIGNACIONES_COLUMNS = [
    'Fecha',
    'Asignación',
    'Nombre',
    'Presentó',
    'Es titular',
    'Sala',
    'Comentarios',
    'Titulo en el Programa',
    '¿Quién cubre?',
    'Enlace',
]

INDIVIDUAL_ONLY_TYPES = ('lectura', 'discurso')
VALID_SALAS = ('Sala Principal', 'Segunda Sala')


def is_individual_assignment_type(asignacion_text: str) -> bool:
    """Determina si la asignación es individual obligatoria (Lectura de la Biblia o Discurso)."""
    low = strip_accents_lower(asignacion_text)
    return any(kw in low for kw in INDIVIDUAL_ONLY_TYPES)


def format_date_mmddyyyy(date_str: str) -> str:
    """Convierte 'YYYY-MM-DD' o 'mm/dd/yyyy' a formato estándar 'mm/dd/yyyy'."""
    raw = str(date_str or '').strip()
    if not raw:
        raise AgendaValidationError("La fecha es obligatoria.")

    for fmt in ('%Y-%m-%d', '%m/%d/%Y', '%d/%m/%Y'):
        try:
            return datetime.strptime(raw, fmt).strftime('%m/%d/%Y')
        except ValueError:
            continue

    try:
        dt = pd.to_datetime(raw)
        if pd.isna(dt):
            raise ValueError("Fecha NaT")
        return dt.strftime('%m/%d/%Y')
    except Exception as exc:
        raise AgendaValidationError(f"Formato de fecha inválido: '{raw}'.") from exc


def parse_date_iso(date_str: str) -> str:
    """Convierte una fecha a 'YYYY-MM-DD' para filtrado y ordenamiento."""
    raw = str(date_str or '').strip()
    if not raw:
        return ''
    for fmt in ('%m/%d/%Y', '%Y-%m-%d', '%d/%m/%Y'):
        try:
            return datetime.strptime(raw, fmt).strftime('%Y-%m-%d')
        except ValueError:
            continue
    try:
        dt = pd.to_datetime(raw)
        return '' if pd.isna(dt) else dt.strftime('%Y-%m-%d')
    except Exception:
        return ''


def get_current_week_bounds(ref_date: date | None = None) -> tuple[date, date]:
    """Devuelve el lunes y domingo de la semana actual (o de ref_date)."""
    today = ref_date or date.today()
    week_start = today - timedelta(days=today.weekday())
    return week_start, week_start + timedelta(days=6)


def parse_week_bounds(week_str: str) -> tuple[date, date] | None:
    """Convierte 'YYYY-Www' o 'YYYY-MM-DD' a los límites lunes-domingo de esa semana."""
    raw = str(week_str or '').strip()
    if not raw:
        return None
    if '-W' in raw.upper():
        try:
            year_s, week_s = raw.upper().split('-W', 1)
            ws = date.fromisocalendar(int(year_s), int(week_s), 1)
            return ws, ws + timedelta(days=6)
        except Exception as exc:
            raise AgendaValidationError(f"Semana inválida: '{raw}'.") from exc
    for fmt in ('%Y-%m-%d', '%m/%d/%Y', '%d/%m/%Y'):
        try:
            d = datetime.strptime(raw, fmt).date()
            return get_current_week_bounds(d)
        except ValueError:
            continue
    raise AgendaValidationError(f"Formato de semana inválido: '{raw}'.")


def _build_available_weeks(records: list[dict]) -> list[dict]:
    """Agrupa las asignaciones existentes por semana (lunes-domingo)."""
    buckets: dict[str, dict] = {}
    for rec in records:
        iso = rec.get('fecha_iso') or ''
        if not iso:
            continue
        try:
            d = datetime.strptime(iso, '%Y-%m-%d').date()
        except ValueError:
            continue
        ws, we = get_current_week_bounds(d)
        ws_iso = ws.strftime('%Y-%m-%d')
        if ws_iso not in buckets:
            buckets[ws_iso] = {
                'week_start': ws_iso,
                'week_end': we.strftime('%Y-%m-%d'),
                'label': f"{ws.strftime('%d/%m/%Y')} - {we.strftime('%d/%m/%Y')}",
                'count': 0,
                'dates': set(),
            }
        buckets[ws_iso]['count'] += 1
        buckets[ws_iso]['dates'].add(d.strftime('%d/%m/%Y'))

    weeks = [
        {
            'week_start': ws_iso,
            'week_end': info['week_end'],
            'label': info['label'],
            'dates_label': ', '.join(sorted(info['dates'])),
            'count': info['count'],
        }
        for ws_iso, info in buckets.items()
    ]
    weeks.sort(key=lambda w: w['week_start'], reverse=True)
    return weeks


class AssignmentsService:
    """Servicio OOP para administrar las asignaciones semanales en SQLite."""

    def __init__(
        self,
        db: Optional[SQLiteDatabase] = None,
        agenda_service: Optional[AgendaService] = None,
        config: Optional[AppConfig] = None,
    ):
        self.config = config or default_config
        self.db = db or SQLiteDatabase(self.config.resolved_db_path)
        self.agenda_service = agenda_service or AgendaService(db=self.db, config=self.config)

    @staticmethod
    def _row_to_dict(row) -> dict:
        return {
            'row_num': int(row['id']),
            'Fecha': row['fecha'],
            'fecha_iso': row['fecha_iso'],
            'Asignación': row['asignacion'],
            'Nombre': row['nombre'],
            'Presentó': row['presento'],
            'Es titular': row['es_titular'],
            'Sala': row['sala'],
            'Comentarios': row['comentarios'],
            'Titulo en el Programa': row['titulo_programa'],
            '¿Quién cubre?': row['quien_cubre'],
            'Enlace': row['enlace'],
        }

    def read_records(self) -> list[dict]:
        """Lee todas las asignaciones desde SQLite ordenadas por aparición."""
        with self.db.read_connection() as conn:
            rows = conn.execute(
                """
                SELECT id, fecha, fecha_iso, asignacion, nombre, presento,
                       es_titular, sala, comentarios, titulo_programa, quien_cubre, enlace
                  FROM asignaciones
                 ORDER BY id ASC
                """
            ).fetchall()
        return [self._row_to_dict(r) for r in rows]

    def read_dataframe(self) -> pd.DataFrame:
        records = self.read_records()
        cols = ASIGNACIONES_COLUMNS + ['row_num']
        if not records:
            return pd.DataFrame(columns=cols)
        df = pd.DataFrame(records)
        for col in cols:
            if col not in df.columns:
                df[col] = ''
        return df[cols]

    def list_view(
        self,
        scope: str = 'current_week',
        week: str = '',
        page: int | None = None,
        page_size: int = 50,
        ref_date: date | None = None,
    ) -> dict:
        all_records = self.read_records()
        available_weeks = _build_available_weeks(all_records)
        week_start, week_end = get_current_week_bounds(ref_date)
        ws_iso = week_start.strftime('%Y-%m-%d')
        we_iso = week_end.strftime('%Y-%m-%d')
        today = ref_date or date.today()
        today_iso = today.strftime('%Y-%m-%d')

        scope_clean = (scope or 'current_week').strip().lower()
        active_week_label = f"{week_start.strftime('%d/%m/%Y')} - {week_end.strftime('%d/%m/%Y')}"

        if scope_clean == 'week':
            parsed = parse_week_bounds(week) if week else None
            target_ws, target_we = parsed if parsed else (week_start, week_end)
            t_ws_iso = target_ws.strftime('%Y-%m-%d')
            t_we_iso = target_we.strftime('%Y-%m-%d')
            active_week_label = f"{target_ws.strftime('%d/%m/%Y')} - {target_we.strftime('%d/%m/%Y')}"
            filtered = [r for r in all_records if t_ws_iso <= (r.get('fecha_iso') or '') <= t_we_iso]
        elif scope_clean == 'current_week':
            filtered = [r for r in all_records if ws_iso <= (r.get('fecha_iso') or '') <= we_iso]
        elif scope_clean == 'upcoming':
            filtered = [r for r in all_records if (r.get('fecha_iso') or '') >= ws_iso]
        else:
            filtered = list(all_records)

        total_filtered = len(filtered)
        if page is not None and page >= 1 and page_size >= 1:
            start_idx = (page - 1) * page_size
            paged_records = filtered[start_idx:start_idx + page_size]
        else:
            paged_records = filtered

        return {
            'records': paged_records,
            'total_in_sheet': len(all_records),
            'filtered_count': total_filtered,
            'scope': scope_clean,
            'week_start': ws_iso,
            'week_end': we_iso,
            'week_label': active_week_label,
            'available_weeks': available_weeks,
            'today': today_iso,
        }

    def create_individual(
        self,
        fecha: str,
        asignacion_tipo: str,
        numero: str | int = '',
        sala: str = 'Sala Principal',
        nombre_titular: str = '',
        tiene_ayudante: bool = False,
        nombre_ayudante: str = '',
        comentarios: str = '',
        enlace: str = '',
        titulo_programa: str = '',
    ) -> dict:
        fecha_fmt = format_date_mmddyyyy(fecha)
        fecha_iso = parse_date_iso(fecha_fmt)
        tipo_clean = ' '.join(str(asignacion_tipo or '').strip().split())
        if not tipo_clean:
            raise AgendaValidationError("El tipo/nombre de asignación es obligatorio.")

        num_str = str(numero or '').strip().rstrip('.')
        if num_str and not tipo_clean[0].isdigit():
            asignacion_full = f"{num_str} {tipo_clean}"
        else:
            asignacion_full = tipo_clean

        titulo_final = ' '.join(str(titulo_programa or '').strip().split()) or asignacion_full
        sala_clean = str(sala or '').strip()
        if sala_clean not in VALID_SALAS:
            raise AgendaValidationError("La sala debe ser 'Sala Principal' o 'Segunda Sala'.")

        titular_clean = ' '.join(str(nombre_titular or '').strip().split())
        if not titular_clean:
            raise AgendaValidationError("Debes seleccionar un publicador titular.")

        agenda_records = self.agenda_service.read_records()
        active_names = {
            r['nombre']
            for r in agenda_records
            if str(r.get('estatus', '1')) == '1' and r.get('nombre')
        }
        if titular_clean not in active_names:
            raise AgendaValidationError(
                f"El publicador titular '{titular_clean}' no figura como activo en la agenda."
            )

        is_ind_only = is_individual_assignment_type(asignacion_full)
        has_assistant = bool(tiene_ayudante) and not is_ind_only

        ayudante_clean = ' '.join(str(nombre_ayudante or '').strip().split())
        if has_assistant:
            if not ayudante_clean:
                raise AgendaValidationError("Debes seleccionar al segundo publicador (ayudante).")
            if ayudante_clean not in active_names:
                raise AgendaValidationError(
                    f"El ayudante '{ayudante_clean}' no figura como activo en la agenda."
                )
            if strip_accents_lower(ayudante_clean) == strip_accents_lower(titular_clean):
                raise AgendaValidationError("El ayudante no puede ser la misma persona que el titular.")

        comentarios_clean = str(comentarios or '').strip()
        enlace_clean = str(enlace or '').strip()

        rows_to_insert = [
            {
                'Fecha': fecha_fmt,
                'fecha_iso': fecha_iso,
                'Asignación': asignacion_full,
                'Nombre': titular_clean,
                'Presentó': '',
                'Es titular': 'Sí',
                'Sala': sala_clean,
                'Comentarios': comentarios_clean,
                'Titulo en el Programa': titulo_final,
                '¿Quién cubre?': '',
                'Enlace': enlace_clean,
            }
        ]
        if has_assistant:
            rows_to_insert.append({
                'Fecha': fecha_fmt,
                'fecha_iso': fecha_iso,
                'Asignación': asignacion_full,
                'Nombre': ayudante_clean,
                'Presentó': '',
                'Es titular': 'No',
                'Sala': sala_clean,
                'Comentarios': comentarios_clean,
                'Titulo en el Programa': titulo_final,
                '¿Quién cubre?': '',
                'Enlace': enlace_clean,
            })

        with self.db.transaction() as conn:
            for item in rows_to_insert:
                cur = conn.execute(
                    """
                    INSERT INTO asignaciones (
                        fecha, fecha_iso, asignacion, nombre, presento,
                        es_titular, sala, comentarios, titulo_programa, quien_cubre, enlace
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        item['Fecha'], item['fecha_iso'], item['Asignación'], item['Nombre'],
                        item['Presentó'], item['Es titular'], item['Sala'], item['Comentarios'],
                        item['Titulo en el Programa'], item['¿Quién cubre?'], item['Enlace'],
                    ),
                )
                item['row_num'] = int(cur.lastrowid)

        return {
            'inserted': len(rows_to_insert),
            'rows': rows_to_insert,
            'has_assistant': has_assistant,
        }

    def upload_board(self, rows: list[dict], mode: str = '') -> dict:
        if not rows:
            raise AgendaValidationError("No hay filas para guardar en la base de datos.")

        normalized_rows = []
        for idx, r in enumerate(rows, start=1):
            fecha_raw = str(r.get('Fecha', '')).strip()
            fecha_fmt = format_date_mmddyyyy(fecha_raw) if fecha_raw else ''
            fecha_iso = parse_date_iso(fecha_fmt)
            asig = str(r.get('Asignación', '')).strip()
            nombre = str(r.get('Nombre', '')).strip()
            sala = str(r.get('Sala', '')).strip() or 'Sala Principal'
            es_titular = str(r.get('Es titular', 'Sí')).strip() or 'Sí'
            if not fecha_fmt or not asig or not nombre:
                raise AgendaValidationError(
                    f"Fila {idx}: Fecha, Asignación y Nombre son obligatorios."
                )
            normalized_rows.append({
                'Fecha': fecha_fmt,
                'fecha_iso': fecha_iso,
                'Asignación': asig,
                'Nombre': nombre,
                'Presentó': str(r.get('Presentó', '')).strip(),
                'Es titular': es_titular,
                'Sala': sala,
                'Comentarios': str(r.get('Comentarios', '')).strip(),
                'Titulo en el Programa': str(r.get('Titulo en el Programa', '')).strip() or asig,
                '¿Quién cubre?': str(r.get('¿Quién cubre?', '')).strip(),
                'Enlace': str(r.get('Enlace', '')).strip(),
            })

        existing_records = self.read_records()
        existing_count = len(existing_records)
        mode_clean = strip_accents_lower(mode)

        if existing_count > 0 and mode_clean not in ('append', 'overwrite'):
            return {
                'step': 'choose_mode',
                'existing_count': existing_count,
                'upload_count': len(normalized_rows),
                'default_mode': 'append',
            }

        effective_mode = mode_clean if mode_clean in ('append', 'overwrite') else 'append'
        with self.db.transaction() as conn:
            if effective_mode == 'overwrite':
                conn.execute("DELETE FROM asignaciones")
                conn.execute("DELETE FROM sqlite_sequence WHERE name='asignaciones'")
            for item in normalized_rows:
                conn.execute(
                    """
                    INSERT INTO asignaciones (
                        fecha, fecha_iso, asignacion, nombre, presento,
                        es_titular, sala, comentarios, titulo_programa, quien_cubre, enlace
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        item['Fecha'], item['fecha_iso'], item['Asignación'], item['Nombre'],
                        item['Presentó'], item['Es titular'], item['Sala'], item['Comentarios'],
                        item['Titulo en el Programa'], item['¿Quién cubre?'], item['Enlace'],
                    ),
                )

        return {
            'step': 'committed',
            'mode': effective_mode,
            'inserted': len(normalized_rows),
        }

    def _locate_row_id(self, row_num: int | None, match_hint: dict | None = None) -> int:
        hint = match_hint or {}
        with self.db.read_connection() as conn:
            if row_num is not None and int(row_num) > 0:
                found = conn.execute(
                    "SELECT id FROM asignaciones WHERE id = ?",
                    (int(row_num),),
                ).fetchone()
                if found:
                    return int(found['id'])

            hint_nom = strip_accents_lower(hint.get('nombre', ''))
            hint_asig = strip_accents_lower(hint.get('asignacion', ''))
            hint_sala = strip_accents_lower(hint.get('sala', ''))
            hint_fecha = parse_date_iso(hint.get('fecha', ''))
            hint_tit = strip_accents_lower(hint.get('es_titular', ''))

            all_rows = conn.execute("SELECT * FROM asignaciones").fetchall()
            for r in all_rows:
                if hint_nom and strip_accents_lower(r['nombre']) != hint_nom:
                    continue
                if hint_asig and strip_accents_lower(r['asignacion']) != hint_asig:
                    continue
                if hint_sala and strip_accents_lower(r['sala']) != hint_sala:
                    continue
                if hint_fecha and r['fecha_iso'] != hint_fecha:
                    continue
                if hint_tit and strip_accents_lower(r['es_titular']) != hint_tit:
                    continue
                return int(r['id'])

        raise AgendaValidationError("No se encontró la asignación especificada.")

    def set_cover(
        self,
        row_num: int | None = None,
        fecha: str = '',
        asignacion: str = '',
        nombre_original: str = '',
        es_titular: str = '',
        sala: str = '',
        quien_cubre: str = '',
        presento: str | None = None,
    ) -> dict:
        cubre_clean = ' '.join(str(quien_cubre or '').strip().split())
        orig_clean = ' '.join(str(nombre_original or '').strip().split())

        if cubre_clean:
            active_names = set(self.agenda_service.get_official_names(only_active=True))
            if cubre_clean not in active_names:
                raise AgendaValidationError(
                    f"El publicador '{cubre_clean}' no figura como activo en la agenda."
                )
            if orig_clean and strip_accents_lower(cubre_clean) == strip_accents_lower(orig_clean):
                raise AgendaValidationError("Quien cubre no puede ser la misma persona asignada originalmente.")
            presento_final = 'No' if presento is None else str(presento).strip()
        else:
            presento_final = '' if presento is None else str(presento).strip()

        target_id = self._locate_row_id(
            row_num,
            {
                'fecha': fecha,
                'asignacion': asignacion,
                'nombre': orig_clean,
                'es_titular': es_titular,
                'sala': sala,
            },
        )
        with self.db.transaction() as conn:
            conn.execute(
                """
                UPDATE asignaciones
                   SET presento = ?, quien_cubre = ?, updated_at = datetime('now', 'localtime')
                 WHERE id = ?
                """,
                (presento_final, cubre_clean, target_id),
            )
        return {'row_num': target_id, 'presento': presento_final, 'quien_cubre': cubre_clean}

    def set_attendance(
        self,
        row_num: int | None = None,
        fecha: str = '',
        asignacion: str = '',
        nombre: str = '',
        es_titular: str = '',
        sala: str = '',
        presento: str = '',
        quien_cubre_actual: str = '',
    ) -> dict:
        raw = strip_accents_lower(presento)
        if raw == 'si':
            presento_val = 'Sí'
        elif raw == 'no':
            presento_val = 'No'
        elif raw == '':
            presento_val = ''
        else:
            raise AgendaValidationError("El valor de 'Presentó' debe ser 'Sí', 'No' o vacío.")

        target_id = self._locate_row_id(
            row_num,
            {
                'fecha': fecha,
                'asignacion': asignacion,
                'nombre': nombre,
                'es_titular': es_titular,
                'sala': sala,
            },
        )
        with self.db.transaction() as conn:
            conn.execute(
                """
                UPDATE asignaciones
                   SET presento = ?, updated_at = datetime('now', 'localtime')
                 WHERE id = ?
                """,
                (presento_val, target_id),
            )
        return {'row_num': target_id, 'presento': presento_val}

    def update_row(
        self,
        row_num: int | None,
        match_hint: dict | None = None,
        updated_data: dict | None = None,
    ) -> dict:
        payload = updated_data or {}
        fecha_fmt = format_date_mmddyyyy(payload.get('Fecha') or payload.get('fecha', ''))
        fecha_iso = parse_date_iso(fecha_fmt)
        asig = ' '.join(str(payload.get('Asignación') or payload.get('asignacion', '')).strip().split())
        nombre = ' '.join(str(payload.get('Nombre') or payload.get('nombre', '')).strip().split())
        if not asig:
            raise AgendaValidationError("El campo 'Asignación' es obligatorio.")
        if not nombre:
            raise AgendaValidationError("El campo 'Nombre' es obligatorio.")

        sala = str(payload.get('Sala') or payload.get('sala', 'Sala Principal')).strip()
        if sala not in VALID_SALAS:
            raise AgendaValidationError("La sala debe ser 'Sala Principal' o 'Segunda Sala'.")

        es_tit_raw = str(payload.get('Es titular') or payload.get('es_titular', 'Sí')).strip()
        es_titular = 'Sí' if strip_accents_lower(es_tit_raw) in ('si', 'sí', 'true', '1') else 'No'

        presento_raw = str(payload.get('Presentó') or payload.get('presento', '')).strip()
        if strip_accents_lower(presento_raw) in ('si', 'sí'):
            presento = 'Sí'
        elif strip_accents_lower(presento_raw) == 'no':
            presento = 'No'
        else:
            presento = ''

        cubre = ' '.join(str(payload.get('¿Quién cubre?') or payload.get('quien_cubre', '')).strip().split())
        if cubre:
            active_names = set(self.agenda_service.get_official_names(only_active=True))
            if cubre not in active_names:
                raise AgendaValidationError(
                    f"El publicador '{cubre}' no figura como activo en la agenda."
                )
            if strip_accents_lower(cubre) == strip_accents_lower(nombre):
                raise AgendaValidationError("Quien cubre no puede ser la misma persona asignada.")
            if not presento:
                presento = 'No'

        comentarios = str(payload.get('Comentarios') or payload.get('comentarios', '')).strip()
        titulo_prog = ' '.join(
            str(payload.get('Titulo en el Programa') or payload.get('titulo_programa', '')).strip().split()
        ) or asig
        enlace = str(payload.get('Enlace') or payload.get('enlace', '')).strip()

        target_id = self._locate_row_id(row_num, match_hint)
        with self.db.transaction() as conn:
            conn.execute(
                """
                UPDATE asignaciones
                   SET fecha = ?, fecha_iso = ?, asignacion = ?, nombre = ?,
                       presento = ?, es_titular = ?, sala = ?, comentarios = ?,
                       titulo_programa = ?, quien_cubre = ?, enlace = ?,
                       updated_at = datetime('now', 'localtime')
                 WHERE id = ?
                """,
                (
                    fecha_fmt, fecha_iso, asig, nombre,
                    presento, es_titular, sala, comentarios,
                    titulo_prog, cubre, enlace, target_id,
                ),
            )
            row = conn.execute("SELECT * FROM asignaciones WHERE id = ?", (target_id,)).fetchone()

        return {'row_num': target_id, 'record': self._row_to_dict(row)}

    def delete_row(self, row_num: int | None, match_hint: dict | None = None) -> dict:
        target_id = self._locate_row_id(row_num, match_hint)
        with self.db.transaction() as conn:
            conn.execute("DELETE FROM asignaciones WHERE id = ?", (target_id,))
        return {'deleted_row_num': target_id}
