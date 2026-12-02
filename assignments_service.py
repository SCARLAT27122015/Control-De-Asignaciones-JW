"""Servicios para lectura, inserción individual y carga masiva en la hoja 'Asignaciones'."""

from datetime import date, datetime, timedelta
from urllib.parse import quote
import time

import pandas as pd

import agenda_service
from agenda_service import (
    AgendaValidationError,
    MissingWriteCredentialsError,
    read_agenda_records,
    strip_accents_lower,
)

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
            dt = datetime.strptime(raw, fmt)
            return dt.strftime('%m/%d/%Y')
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
    """Convierte una fecha de la hoja a 'YYYY-MM-DD' para filtrado y ordenamiento."""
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


def _open_assignments_worksheet(sheet_id: str, sheet_name: str = 'Asignaciones'):
    """Abre la hoja 'Asignaciones' vía Service Account; la crea con encabezados si no existe."""
    import gspread

    creds, client_email = agenda_service._get_service_account_credentials()
    if creds is None:
        raise MissingWriteCredentialsError(
            "No hay credenciales configuradas para modificar Google Sheets."
        )
    client = gspread.authorize(creds)
    try:
        spreadsheet = client.open_by_key(sheet_id)
        try:
            worksheet = spreadsheet.worksheet(sheet_name)
        except gspread.WorksheetNotFound:
            worksheet = spreadsheet.add_worksheet(title=sheet_name, rows=500, cols=12)
            worksheet.update('A1:J1', [ASIGNACIONES_COLUMNS])
        return worksheet
    except PermissionError as exc:
        detail = str(exc.__cause__ or exc)
        raise RuntimeError(
            f"Permiso denegado o Google Sheets API deshabilitada para '{client_email}'. Detalle: {detail}"
        ) from exc
    except gspread.exceptions.APIError as exc:
        raise RuntimeError(f"Error de Google Sheets API: {exc}") from exc


def _rows_to_assignment_records(rows_values: list[list[str]]) -> list[dict]:
    """Convierte la matriz de Google Sheets en una lista de diccionarios normalizados."""
    if not rows_values:
        return []

    headers = [strip_accents_lower(h) for h in rows_values[0]]
    col_map = {}
    aliases = {
        'fecha': 'Fecha',
        'asignacion': 'Asignación',
        'nombre': 'Nombre',
        'presento': 'Presentó',
        'es titular': 'Es titular',
        'sala': 'Sala',
        'comentarios': 'Comentarios',
        'titulo en el programa': 'Titulo en el Programa',
        '¿quien cubre?': '¿Quién cubre?',
        'quien cubre': '¿Quién cubre?',
        'enlace': 'Enlace',
    }
    for idx, h in enumerate(headers):
        clean_h = h.replace('¿', '').replace('?', '').strip()
        if h in aliases:
            col_map[aliases[h]] = idx
        elif clean_h in aliases:
            col_map[aliases[clean_h]] = idx

    records = []
    for row_num, row in enumerate(rows_values[1:], start=2):
        def get_col(col_name: str) -> str:
            i = col_map.get(col_name)
            if i is None or i >= len(row):
                return ''
            return str(row[i]).strip()

        fecha = get_col('Fecha')
        asignacion = get_col('Asignación')
        nombre = get_col('Nombre')
        if not fecha and not asignacion and not nombre:
            continue

        records.append({
            'row_num': row_num,
            'Fecha': fecha,
            'fecha_iso': parse_date_iso(fecha),
            'Asignación': asignacion,
            'Nombre': nombre,
            'Presentó': get_col('Presentó'),
            'Es titular': get_col('Es titular'),
            'Sala': get_col('Sala'),
            'Comentarios': get_col('Comentarios'),
            'Titulo en el Programa': get_col('Titulo en el Programa'),
            '¿Quién cubre?': get_col('¿Quién cubre?'),
            'Enlace': get_col('Enlace'),
        })

    return records


def read_assignments_records(sheet_id: str, sheet_name: str = 'Asignaciones') -> list[dict]:
    """Lee todas las asignaciones de la hoja 'Asignaciones' (en vivo si hay Service Account)."""
    creds, _ = agenda_service._get_service_account_credentials()
    if creds is not None:
        ws = _open_assignments_worksheet(sheet_id, sheet_name)
        return _rows_to_assignment_records(ws.get_all_values())

    apps_url = agenda_service._get_apps_script_url()
    if apps_url:
        try:
            data = agenda_service._call_apps_script({
                'action': 'list_raw',
                'sheet_id': sheet_id,
                'sheet_name': sheet_name,
            })
            if isinstance(data.get('values'), list):
                return _rows_to_assignment_records(data['values'])
        except Exception:
            pass

    url_asig = (
        f"https://docs.google.com/spreadsheets/d/{sheet_id}/gviz/tq"
        f"?tqx=out:csv&sheet={quote(sheet_name)}&_ts={int(time.time())}"
    )
    df = pd.read_csv(url_asig, dtype=str).fillna('')
    rows = [list(df.columns)] + df.values.tolist()
    return _rows_to_assignment_records(rows)


def read_assignments_dataframe(sheet_id: str, sheet_name: str = 'Asignaciones') -> pd.DataFrame:
    """Devuelve un DataFrame compatible con process_assignments en app.py (incluyendo row_num)."""
    records = read_assignments_records(sheet_id, sheet_name)
    cols = ASIGNACIONES_COLUMNS + ['row_num']
    if not records:
        return pd.DataFrame(columns=cols)
    df = pd.DataFrame(records)
    for col in cols:
        if col not in df.columns:
            df[col] = ''
    return df[cols]


def get_current_week_bounds(ref_date: date | None = None) -> tuple[date, date]:
    """Devuelve el lunes y domingo de la semana actual (o de ref_date)."""
    today = ref_date or date.today()
    week_start = today - timedelta(days=today.weekday())
    week_end = week_start + timedelta(days=6)
    return week_start, week_end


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
    """Agrupa las asignaciones existentes por semana (lunes-domingo) para el filtro semanal."""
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

    weeks = []
    for ws_iso, info in buckets.items():
        dates_sorted = sorted(info['dates'])
        weeks.append({
            'week_start': ws_iso,
            'week_end': info['week_end'],
            'label': info['label'],
            'dates_label': ', '.join(dates_sorted),
            'count': info['count'],
        })
    weeks.sort(key=lambda w: w['week_start'], reverse=True)
    return weeks


def list_assignments_view(
    sheet_id: str,
    scope: str = 'current_week',
    week: str = '',
    page: int | None = None,
    page_size: int = 50,
    sheet_name: str = 'Asignaciones',
    ref_date: date | None = None,
) -> dict:
    """Lista las asignaciones filtradas por semana actual, semana específica, próximas o todas."""
    all_records = read_assignments_records(sheet_id, sheet_name)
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


def _append_assignment_rows(sheet_id: str, rows_dicts: list[dict], sheet_name: str = 'Asignaciones'):
    """Agrega filas al final de 'Asignaciones'."""
    if not rows_dicts:
        return
    write_status = agenda_service.get_write_status()
    if not write_status['configured']:
        raise MissingWriteCredentialsError(
            "Para guardar asignaciones en Google Sheets, configura 'credentials.json' "
            "o una URL de Google Apps Script."
        )

    matrix_rows = [
        [str(r.get(col, '') or '') for col in ASIGNACIONES_COLUMNS]
        for r in rows_dicts
    ]

    if write_status['mode'] == 'service_account':
        ws = _open_assignments_worksheet(sheet_id, sheet_name)
        existing_vals = ws.get_all_values()
        if not existing_vals:
            ws.update('A1', [ASIGNACIONES_COLUMNS] + matrix_rows, value_input_option='USER_ENTERED')
        else:
            ws.append_rows(matrix_rows, value_input_option='USER_ENTERED')
    else:
        agenda_service._call_apps_script({
            'action': 'append_raw',
            'sheet_id': sheet_id,
            'sheet_name': sheet_name,
            'headers': ASIGNACIONES_COLUMNS,
            'rows': matrix_rows,
        })


def _overwrite_assignment_rows(sheet_id: str, rows_dicts: list[dict], sheet_name: str = 'Asignaciones'):
    """Sobreescribe toda la hoja 'Asignaciones' conservando los encabezados."""
    write_status = agenda_service.get_write_status()
    if not write_status['configured']:
        raise MissingWriteCredentialsError(
            "Para guardar asignaciones en Google Sheets, configura 'credentials.json' "
            "o una URL de Google Apps Script."
        )

    matrix = [ASIGNACIONES_COLUMNS] + [
        [str(r.get(col, '') or '') for col in ASIGNACIONES_COLUMNS]
        for r in rows_dicts
    ]

    if write_status['mode'] == 'service_account':
        ws = _open_assignments_worksheet(sheet_id, sheet_name)
        ws.clear()
        ws.update('A1', matrix, value_input_option='USER_ENTERED')
    else:
        agenda_service._call_apps_script({
            'action': 'replace_raw',
            'sheet_id': sheet_id,
            'sheet_name': sheet_name,
            'matrix': matrix,
        })


def create_individual_assignment(
    sheet_id: str,
    fecha: str,
    asignacion_tipo: str,
    sala: str,
    nombre_titular: str,
    numero: str = '',
    tiene_ayudante: bool = False,
    nombre_ayudante: str = '',
    comentarios: str = '',
    enlace: str = '',
    titulo_programa: str = '',
    sheet_name: str = 'Asignaciones',
) -> dict:
    """
    Crea una asignación individual (1 fila si es Lectura/Discurso o sin ayudante;
    2 filas consecutivas Titular + Ayudante si lleva ayudante) en la hoja 'Asignaciones'.
    """
    fecha_fmt = format_date_mmddyyyy(fecha)

    tipo_clean = ' '.join(str(asignacion_tipo or '').strip().split())
    if not tipo_clean:
        raise AgendaValidationError("El tipo de asignación es obligatorio.")

    num_clean = str(numero or '').strip().rstrip('.')
    if num_clean and not tipo_clean.startswith(num_clean):
        asignacion_full = f"{num_clean} {tipo_clean}"
    else:
        asignacion_full = tipo_clean

    titulo_final = ' '.join(str(titulo_programa or '').strip().split()) or asignacion_full

    sala_clean = str(sala or '').strip()
    if sala_clean not in VALID_SALAS:
        raise AgendaValidationError("La sala debe ser 'Sala Principal' o 'Segunda Sala'.")

    # Validar contra publicadores activos de la agenda ('todos')
    agenda_records = read_agenda_records(sheet_id)
    active_names = {
        r['nombre']: r
        for r in agenda_records
        if str(r.get('estatus', '1')) == '1' and r.get('nombre')
    }

    titular_clean = ' '.join(str(nombre_titular or '').strip().split())
    if not titular_clean:
        raise AgendaValidationError("Debes seleccionar al publicador titular.")
    if titular_clean not in active_names:
        raise AgendaValidationError(
            f"El publicador '{titular_clean}' no figura como activo (estatus = 1) en la agenda 'todos'."
        )

    is_individual_only = is_individual_assignment_type(asignacion_full)
    has_assistant = False if is_individual_only else bool(tiene_ayudante)

    ayudante_clean = ''
    if has_assistant:
        ayudante_clean = ' '.join(str(nombre_ayudante or '').strip().split())
        if not ayudante_clean:
            raise AgendaValidationError("Debes seleccionar al segundo publicador (Ayudante).")
        if ayudante_clean not in active_names:
            raise AgendaValidationError(
                f"El ayudante '{ayudante_clean}' no figura como activo (estatus = 1) en la agenda 'todos'."
            )
        if ayudante_clean == titular_clean:
            raise AgendaValidationError("El ayudante no puede ser el mismo publicador que el titular.")

    comentarios_clean = str(comentarios or '').strip()
    enlace_clean = str(enlace or '').strip()
    if not enlace_clean:
        try:
            import wol_service
            wk_lookup = wol_service.get_week_program_for_date(fecha_fmt, auto_fetch=False)
            if wk_lookup.get('found') and wk_lookup.get('week'):
                matched_wol = wol_service.match_assignment_to_wol(
                    asignacion_full, wk_lookup['week'].get('assignments') or []
                )
                if matched_wol and matched_wol.get('match'):
                    enlace_clean = matched_wol['match'].get('enlace_texto', '')
        except Exception:
            pass

    rows_to_insert = [
        {
            'Fecha': fecha_fmt,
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

    _append_assignment_rows(sheet_id, rows_to_insert, sheet_name=sheet_name)
    return {
        'inserted': len(rows_to_insert),
        'rows': rows_to_insert,
        'has_assistant': has_assistant,
    }


def upload_board_assignments(
    sheet_id: str,
    rows: list[dict],
    mode: str = '',
    sheet_name: str = 'Asignaciones',
) -> dict:
    """
    Sube las asignaciones extraídas (PDF/Foto) a la hoja 'Asignaciones'.
    Si ya existen datos en la hoja y no se especificó modo, solicita elegir entre 'append' (default) o 'overwrite'.
    """
    if not rows:
        raise AgendaValidationError("No hay filas de asignaciones para subir.")

    validated_rows = []
    for idx, r in enumerate(rows, start=1):
        fecha_fmt = format_date_mmddyyyy(r.get('Fecha', ''))
        asignacion = ' '.join(str(r.get('Asignación', '')).strip().split())
        nombre = ' '.join(str(r.get('Nombre', '')).strip().split())
        es_titular = str(r.get('Es titular', 'Sí')).strip() or 'Sí'
        sala = str(r.get('Sala', 'Sala Principal')).strip() or 'Sala Principal'
        titulo_prog = ' '.join(str(r.get('Titulo en el Programa', '')).strip().split()) or asignacion

        if not asignacion:
            raise AgendaValidationError(f"Fila {idx}: falta el campo 'Asignación'.")
        if not nombre:
            raise AgendaValidationError(f"Fila {idx}: falta el campo 'Nombre'.")

        validated_rows.append({
            'Fecha': fecha_fmt,
            'Asignación': asignacion,
            'Nombre': nombre,
            'Presentó': str(r.get('Presentó', '') or '').strip(),
            'Es titular': es_titular,
            'Sala': sala,
            'Comentarios': str(r.get('Comentarios', '') or '').strip(),
            'Titulo en el Programa': titulo_prog,
            '¿Quién cubre?': str(r.get('¿Quién cubre?', '') or '').strip(),
            'Enlace': str(r.get('Enlace', '') or '').strip(),
        })

    existing_records = read_assignments_records(sheet_id, sheet_name=sheet_name)
    existing_count = len(existing_records)
    mode_clean = strip_accents_lower(mode)

    if existing_count > 0 and mode_clean not in ('append', 'overwrite'):
        return {
            'step': 'choose_mode',
            'existing_count': existing_count,
            'parsed_count': len(validated_rows),
            'default_mode': 'append',
        }

    effective_mode = mode_clean if mode_clean in ('append', 'overwrite') else 'append'

    if effective_mode == 'overwrite':
        _overwrite_assignment_rows(sheet_id, validated_rows, sheet_name=sheet_name)
    else:
        _append_assignment_rows(sheet_id, validated_rows, sheet_name=sheet_name)

    return {
        'step': 'committed',
        'mode': effective_mode,
        'inserted': len(validated_rows),
        'rows': validated_rows,
    }


def _col_index_to_letter(col_idx_zero_based: int) -> str:
    """Convierte índice 0-based de columna a letra de Google Sheets (0 -> A, 8 -> I)."""
    num = col_idx_zero_based + 1
    letters = ''
    while num > 0:
        num, rem = divmod(num - 1, 26)
        letters = chr(65 + rem) + letters
    return letters


def _locate_assignment_row(
    all_vals: list[list[str]],
    target_row_num: int | None,
    match_hint: dict,
) -> tuple[int, dict]:
    """Localiza el índice de fila (1-based) y las posiciones de columnas en 'Asignaciones'."""
    if not all_vals:
        raise AgendaValidationError("La hoja 'Asignaciones' está vacía.")

    headers = [strip_accents_lower(h) for h in all_vals[0]]
    col_idx = {
        'fecha': next((i for i, h in enumerate(headers) if h == 'fecha'), 0),
        'asignacion': next((i for i, h in enumerate(headers) if h == 'asignacion'), 1),
        'nombre': next((i for i, h in enumerate(headers) if h == 'nombre'), 2),
        'presento': next((i for i, h in enumerate(headers) if h == 'presento'), 3),
        'es_titular': next((i for i, h in enumerate(headers) if h == 'es titular'), 4),
        'sala': next((i for i, h in enumerate(headers) if h == 'sala'), 5),
        'quien_cubre': next((i for i, h in enumerate(headers) if 'quien cubre' in h.replace('¿', '').replace('?', '')), 8),
    }

    def _row_matches(row_vals: list[str]) -> bool:
        def cell(idx: int) -> str:
            return str(row_vals[idx]).strip() if idx < len(row_vals) else ''

        hint_nombre = strip_accents_lower(match_hint.get('nombre', ''))
        hint_sala = strip_accents_lower(match_hint.get('sala', ''))
        hint_tit = strip_accents_lower(match_hint.get('es_titular', ''))
        hint_fecha_iso = parse_date_iso(match_hint.get('fecha', ''))
        row_fecha_iso = parse_date_iso(cell(col_idx['fecha']))

        if hint_nombre and strip_accents_lower(cell(col_idx['nombre'])) != hint_nombre:
            return False
        if hint_fecha_iso and row_fecha_iso and row_fecha_iso != hint_fecha_iso:
            return False
        if hint_sala and strip_accents_lower(cell(col_idx['sala'])) != hint_sala:
            return False
        if hint_tit and strip_accents_lower(cell(col_idx['es_titular'])) != hint_tit:
            return False
        hint_asig = strip_accents_lower(match_hint.get('asignacion', ''))
        if hint_asig and strip_accents_lower(cell(col_idx['asignacion'])) != hint_asig:
            return False
        return True

    resolved_row = None
    if target_row_num and 2 <= int(target_row_num) <= len(all_vals):
        if _row_matches(all_vals[int(target_row_num) - 1]):
            resolved_row = int(target_row_num)

    if resolved_row is None:
        for r_idx, row_vals in enumerate(all_vals[1:], start=2):
            if _row_matches(row_vals):
                resolved_row = r_idx
                break

    if resolved_row is None:
        raise AgendaValidationError(
            "No se encontró la fila correspondiente en 'Asignaciones'. Recarga la lista e intenta de nuevo."
        )
    return resolved_row, col_idx


def _write_assignment_cover_in_sheet(
    sheet_id: str,
    target_row_num: int | None,
    match_hint: dict,
    presento: str,
    quien_cubre: str,
    sheet_name: str = 'Asignaciones',
) -> int:
    """Actualiza las columnas 'Presentó' y '¿Quién cubre?' de una fila específica en 'Asignaciones'."""
    write_status = agenda_service.get_write_status()
    if not write_status['configured']:
        raise MissingWriteCredentialsError(
            "Para guardar cambios en Google Sheets, configura 'credentials.json' "
            "o una URL de Google Apps Script."
        )

    if write_status['mode'] != 'service_account':
        resp = agenda_service._call_apps_script({
            'action': 'update_assignment_cover',
            'sheet_id': sheet_id,
            'sheet_name': sheet_name,
            'row_num': target_row_num,
            'match_hint': match_hint,
            'presento': presento,
            'quien_cubre': quien_cubre,
        })
        return int(resp.get('row_num') or target_row_num or 0)

    ws = _open_assignments_worksheet(sheet_id, sheet_name)
    resolved_row, col_idx = _locate_assignment_row(ws.get_all_values(), target_row_num, match_hint)

    pres_cell = f"{_col_index_to_letter(col_idx['presento'])}{resolved_row}"
    cubre_cell = f"{_col_index_to_letter(col_idx['quien_cubre'])}{resolved_row}"
    ws.batch_update([
        {'range': pres_cell, 'values': [[presento]]},
        {'range': cubre_cell, 'values': [[quien_cubre]]},
    ], value_input_option='USER_ENTERED')
    return resolved_row


def update_assignment_row(
    sheet_id: str,
    row_num: int | None,
    match_hint: dict,
    updated_data: dict,
    sheet_name: str = 'Asignaciones',
) -> dict:
    """Edita todos los campos de una fila existente en 'Asignaciones'."""
    write_status = agenda_service.get_write_status()
    if not write_status['configured']:
        raise MissingWriteCredentialsError(
            "Para editar asignaciones en Google Sheets, configura 'credentials.json' "
            "o una URL de Google Apps Script."
        )

    fecha_fmt = format_date_mmddyyyy(updated_data.get('Fecha', ''))
    asignacion = ' '.join(str(updated_data.get('Asignación', '')).strip().split())
    if not asignacion:
        raise AgendaValidationError("El campo 'Asignación' es obligatorio.")

    nombre = ' '.join(str(updated_data.get('Nombre', '')).strip().split())
    if not nombre:
        raise AgendaValidationError("El campo 'Nombre' es obligatorio.")

    es_titular = str(updated_data.get('Es titular', 'Sí')).strip()
    if es_titular not in ('Sí', 'No'):
        raise AgendaValidationError("El campo 'Es titular' debe ser 'Sí' o 'No'.")

    sala = str(updated_data.get('Sala', '')).strip()
    if sala not in VALID_SALAS:
        raise AgendaValidationError("La sala debe ser 'Sala Principal' o 'Segunda Sala'.")

    presento = str(updated_data.get('Presentó', '') or '').strip()
    if presento not in ('', 'Sí', 'No'):
        raise AgendaValidationError("El campo 'Presentó' debe ser 'Sí', 'No' o vacío.")

    titulo_prog = ' '.join(str(updated_data.get('Titulo en el Programa', '')).strip().split()) or asignacion
    quien_cubre = ' '.join(str(updated_data.get('¿Quién cubre?', '') or '').strip().split())
    comentarios = str(updated_data.get('Comentarios', '') or '').strip()
    enlace = str(updated_data.get('Enlace', '') or '').strip()

    if quien_cubre:
        agenda_records = read_agenda_records(sheet_id)
        active_names = {
            r['nombre']
            for r in agenda_records
            if str(r.get('estatus', '1')) == '1' and r.get('nombre')
        }
        if quien_cubre not in active_names:
            raise AgendaValidationError(
                f"El publicador '{quien_cubre}' no figura como activo (estatus = 1) en la agenda 'todos'."
            )
        if strip_accents_lower(quien_cubre) == strip_accents_lower(nombre):
            raise AgendaValidationError("Quien cubre no puede ser el mismo publicador asignado.")

    row_dict = {
        'Fecha': fecha_fmt,
        'Asignación': asignacion,
        'Nombre': nombre,
        'Presentó': presento,
        'Es titular': es_titular,
        'Sala': sala,
        'Comentarios': comentarios,
        'Titulo en el Programa': titulo_prog,
        '¿Quién cubre?': quien_cubre,
        'Enlace': enlace,
    }
    row_values = [row_dict[col] for col in ASIGNACIONES_COLUMNS]

    if write_status['mode'] != 'service_account':
        resp = agenda_service._call_apps_script({
            'action': 'update_assignment_row',
            'sheet_id': sheet_id,
            'sheet_name': sheet_name,
            'row_num': row_num,
            'match_hint': match_hint,
            'row_values': row_values,
        })
        resolved_row = int(resp.get('row_num') or row_num or 0)
    else:
        ws = _open_assignments_worksheet(sheet_id, sheet_name)
        resolved_row, _ = _locate_assignment_row(ws.get_all_values(), row_num, match_hint)
        ws.update(f"A{resolved_row}:J{resolved_row}", [row_values], value_input_option='USER_ENTERED')

    return {'row_num': resolved_row, 'record': row_dict}


def delete_assignment_row(
    sheet_id: str,
    row_num: int | None,
    match_hint: dict,
    sheet_name: str = 'Asignaciones',
) -> dict:
    """Elimina permanentemente una fila de la hoja 'Asignaciones'."""
    write_status = agenda_service.get_write_status()
    if not write_status['configured']:
        raise MissingWriteCredentialsError(
            "Para eliminar asignaciones en Google Sheets, configura 'credentials.json' "
            "o una URL de Google Apps Script."
        )

    if write_status['mode'] != 'service_account':
        resp = agenda_service._call_apps_script({
            'action': 'delete_assignment_row',
            'sheet_id': sheet_id,
            'sheet_name': sheet_name,
            'row_num': row_num,
            'match_hint': match_hint,
        })
        resolved_row = int(resp.get('row_num') or row_num or 0)
    else:
        ws = _open_assignments_worksheet(sheet_id, sheet_name)
        resolved_row, _ = _locate_assignment_row(ws.get_all_values(), row_num, match_hint)
        ws.delete_rows(resolved_row)

    return {'deleted_row_num': resolved_row}


def set_assignment_cover(
    sheet_id: str,
    row_num: int | None = None,
    fecha: str = '',
    asignacion: str = '',
    nombre_original: str = '',
    es_titular: str = '',
    sala: str = '',
    quien_cubre: str = '',
    presento: str | None = None,
    sheet_name: str = 'Asignaciones',
) -> dict:
    """
    Asigna o limpia el reemplazo ('¿Quién cubre?' y 'Presentó') de una fila en 'Asignaciones'.
    Valida que quien cubre sea un publicador activo ('estatus = 1') en la agenda 'todos'.
    """
    cubre_clean = ' '.join(str(quien_cubre or '').strip().split())
    orig_clean = ' '.join(str(nombre_original or '').strip().split())

    if cubre_clean:
        agenda_records = read_agenda_records(sheet_id)
        active_names = {
            r['nombre']
            for r in agenda_records
            if str(r.get('estatus', '1')) == '1' and r.get('nombre')
        }
        if cubre_clean not in active_names:
            raise AgendaValidationError(
                f"El publicador '{cubre_clean}' no figura como activo (estatus = 1) en la agenda 'todos'."
            )
        if orig_clean and strip_accents_lower(cubre_clean) == strip_accents_lower(orig_clean):
            raise AgendaValidationError("Quien cubre no puede ser la misma persona asignada originalmente.")
        presento_final = 'No' if presento is None else str(presento).strip()
    else:
        presento_final = '' if presento is None else str(presento).strip()

    match_hint = {
        'fecha': fecha,
        'asignacion': asignacion,
        'nombre': orig_clean,
        'es_titular': es_titular,
        'sala': sala,
    }
    resolved_row = _write_assignment_cover_in_sheet(
        sheet_id=sheet_id,
        target_row_num=row_num,
        match_hint=match_hint,
        presento=presento_final,
        quien_cubre=cubre_clean,
        sheet_name=sheet_name,
    )
    return {
        'row_num': resolved_row,
        'presento': presento_final,
        'quien_cubre': cubre_clean,
    }


def set_assignment_attendance(
    sheet_id: str,
    row_num: int | None = None,
    fecha: str = '',
    asignacion: str = '',
    nombre: str = '',
    es_titular: str = '',
    sala: str = '',
    presento: str = '',
    quien_cubre_actual: str = '',
    sheet_name: str = 'Asignaciones',
) -> dict:
    """Marca 'Presentó' ('Sí', 'No' o '') de una fila en 'Asignaciones' sin alterar otros campos."""
    raw = strip_accents_lower(presento)
    if raw == 'si':
        presento_val = 'Sí'
    elif raw == 'no':
        presento_val = 'No'
    elif raw == '':
        presento_val = ''
    else:
        raise AgendaValidationError("El valor de 'Presentó' debe ser 'Sí', 'No' o vacío.")

    match_hint = {
        'fecha': fecha,
        'asignacion': asignacion,
        'nombre': ' '.join(str(nombre or '').strip().split()),
        'es_titular': es_titular,
        'sala': sala,
    }
    resolved_row = _write_assignment_cover_in_sheet(
        sheet_id=sheet_id,
        target_row_num=row_num,
        match_hint=match_hint,
        presento=presento_val,
        quien_cubre=' '.join(str(quien_cubre_actual or '').strip().split()),
        sheet_name=sheet_name,
    )
    return {'row_num': resolved_row, 'presento': presento_val}


class AssignmentsService:
    """Servicio OOP para gestionar las asignaciones semanales ('Asignaciones')."""

    def __init__(self, config=None, sheet_name: str | None = None):
        if config is None:
            from config_service import default_config
            config = default_config
        self.config = config
        self.sheet_name = sheet_name or config.sheet_name_assignments

    def _sheet_id(self, sheet_id: str | None) -> str:
        return self.config.resolve_sheet_id(sheet_id)

    def read_records(self, sheet_id: str | None = None) -> list[dict]:
        return read_assignments_records(self._sheet_id(sheet_id), sheet_name=self.sheet_name)

    def read_dataframe(self, sheet_id: str | None = None) -> pd.DataFrame:
        return read_assignments_dataframe(self._sheet_id(sheet_id), sheet_name=self.sheet_name)

    def list_view(
        self,
        sheet_id: str | None = None,
        scope: str = 'current_week',
        week: str = '',
        page: int | None = None,
        page_size: int = 50,
    ) -> dict:
        return list_assignments_view(
            sheet_id=self._sheet_id(sheet_id),
            scope=scope,
            week=week,
            page=page,
            page_size=page_size,
            sheet_name=self.sheet_name,
        )

    def create_individual(
        self,
        sheet_id: str | None,
        fecha: str,
        asignacion_tipo: str,
        numero: str,
        sala: str,
        nombre_titular: str,
        tiene_ayudante: bool = False,
        nombre_ayudante: str = '',
        comentarios: str = '',
        enlace: str = '',
        titulo_programa: str = '',
    ) -> dict:
        return create_individual_assignment(
            sheet_id=self._sheet_id(sheet_id),
            fecha=fecha,
            asignacion_tipo=asignacion_tipo,
            numero=numero,
            sala=sala,
            nombre_titular=nombre_titular,
            tiene_ayudante=tiene_ayudante,
            nombre_ayudante=nombre_ayudante,
            comentarios=comentarios,
            enlace=enlace,
            titulo_programa=titulo_programa,
            sheet_name=self.sheet_name,
        )

    def upload_board(
        self,
        sheet_id: str | None,
        rows: list[dict],
        mode: str = 'append',
    ) -> dict:
        return upload_board_assignments(
            sheet_id=self._sheet_id(sheet_id),
            rows=rows,
            mode=mode,
            sheet_name=self.sheet_name,
        )

    def set_cover(
        self,
        sheet_id: str | None,
        row_num: int | None = None,
        fecha: str = '',
        asignacion: str = '',
        nombre_original: str = '',
        es_titular: str = '',
        sala: str = '',
        quien_cubre: str = '',
        presento: str | None = None,
    ) -> dict:
        return set_assignment_cover(
            sheet_id=self._sheet_id(sheet_id),
            row_num=row_num,
            fecha=fecha,
            asignacion=asignacion,
            nombre_original=nombre_original,
            es_titular=es_titular,
            sala=sala,
            quien_cubre=quien_cubre,
            presento=presento,
            sheet_name=self.sheet_name,
        )

    def update_row(
        self,
        sheet_id: str | None,
        row_num: int | None = None,
        match_hint: dict | None = None,
        updated_data: dict | None = None,
    ) -> dict:
        return update_assignment_row(
            sheet_id=self._sheet_id(sheet_id),
            row_num=row_num,
            match_hint=match_hint,
            updated_data=updated_data,
            sheet_name=self.sheet_name,
        )

    def delete_row(
        self,
        sheet_id: str | None,
        row_num: int | None = None,
        match_hint: dict | None = None,
    ) -> dict:
        return delete_assignment_row(
            sheet_id=self._sheet_id(sheet_id),
            row_num=row_num,
            match_hint=match_hint,
            sheet_name=self.sheet_name,
        )

    def set_attendance(
        self,
        sheet_id: str | None,
        row_num: int | None = None,
        fecha: str = '',
        asignacion: str = '',
        nombre: str = '',
        es_titular: str = '',
        sala: str = '',
        presento: str = '',
        quien_cubre_actual: str = '',
    ) -> dict:
        return set_assignment_attendance(
            sheet_id=self._sheet_id(sheet_id),
            row_num=row_num,
            fecha=fecha,
            asignacion=asignacion,
            nombre=nombre,
            es_titular=es_titular,
            sala=sala,
            presento=presento,
            quien_cubre_actual=quien_cubre_actual,
            sheet_name=self.sheet_name,
        )

