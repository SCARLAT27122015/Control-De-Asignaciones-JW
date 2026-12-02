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
    """Devuelve un DataFrame compatible con process_assignments en app.py."""
    records = read_assignments_records(sheet_id, sheet_name)
    if not records:
        return pd.DataFrame(columns=ASIGNACIONES_COLUMNS)
    df = pd.DataFrame(records)
    for col in ASIGNACIONES_COLUMNS:
        if col not in df.columns:
            df[col] = ''
    return df[ASIGNACIONES_COLUMNS]


def get_current_week_bounds(ref_date: date | None = None) -> tuple[date, date]:
    """Devuelve el lunes y domingo de la semana actual (o de ref_date)."""
    today = ref_date or date.today()
    week_start = today - timedelta(days=today.weekday())
    week_end = week_start + timedelta(days=6)
    return week_start, week_end


def list_assignments_view(
    sheet_id: str,
    scope: str = 'current_week',
    sheet_name: str = 'Asignaciones',
    ref_date: date | None = None,
) -> dict:
    """Lista las asignaciones filtradas por semana actual, próximas o todas."""
    all_records = read_assignments_records(sheet_id, sheet_name)
    week_start, week_end = get_current_week_bounds(ref_date)
    ws_iso = week_start.strftime('%Y-%m-%d')
    we_iso = week_end.strftime('%Y-%m-%d')
    today = ref_date or date.today()
    today_iso = today.strftime('%Y-%m-%d')

    scope_clean = (scope or 'current_week').strip().lower()
    if scope_clean == 'current_week':
        filtered = [r for r in all_records if ws_iso <= (r.get('fecha_iso') or '') <= we_iso]
    elif scope_clean == 'upcoming':
        filtered = [r for r in all_records if (r.get('fecha_iso') or '') >= ws_iso]
    else:
        filtered = list(all_records)

    return {
        'records': filtered,
        'total_in_sheet': len(all_records),
        'filtered_count': len(filtered),
        'scope': scope_clean,
        'week_start': ws_iso,
        'week_end': we_iso,
        'week_label': f"{week_start.strftime('%d/%m/%Y')} - {week_end.strftime('%d/%m/%Y')}",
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
