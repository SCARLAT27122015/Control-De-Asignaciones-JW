"""Servicios para gestión de la agenda de publicadores ('todos') en Google Sheets."""

import csv
import io
import json
import os
import re
import time
import unicodedata
from difflib import SequenceMatcher
from urllib.parse import quote

import pandas as pd
import requests

BASE_DIR = os.path.dirname(os.path.abspath(__file__))

AGENDA_COLUMNS = ['id_todos', 'nombre', 'telefono', 'estatus', 'género']
EXCEL_ENGINES = {
    '.xlsx': 'openpyxl',
    '.xlsm': 'openpyxl',
    '.xltx': 'openpyxl',
    '.xltm': 'openpyxl',
    '.xls': 'xlrd',
    '.xlsb': 'pyxlsb',
    '.ods': 'odf',
}
ALLOWED_EXTENSIONS = set(EXCEL_ENGINES.keys()) | {'.csv'}

SPANISH_CONNECTORS = {'de', 'del', 'la', 'las', 'los', 'y', 'e'}

ABBREVIATIONS = {
    r'\bhdez[a-z]*\.?\b': 'hernandez',
    r'\bmtz[a-z]*\.?\b': 'martinez',
    r'\brmrz[a-z]*\.?\b': 'ramirez',
    r'\bglz[a-z]*\.?\b': 'gonzalez',
    r'\bglez[a-z]*\.?\b': 'gonzalez',
    r'\brdz[a-z]*\.?\b': 'rodriguez',
    r'\blpz[a-z]*\.?\b': 'lopez',
    r'\bdz[a-z]*\.?\b': 'diaz',
    r'\bpz[a-z]*\.?\b': 'perez',
    r'\bsnz[a-z]*\.?\b': 'sanchez',
    r'\bgz[a-z]*\.?\b': 'gonzalez',
    r'\bgtz[a-z]*\.?\b': 'gutierrez',
    r'\bfls[a-z]*\.?\b': 'flores',
    r'\bvmz[a-z]*\.?\b': 'vazquez',
    r'\besc\.?\b': 'escobedo',
    r'\breg\.?\b': 'regoita',
}


class AgendaValidationError(ValueError):
    """Error de validación en archivos o formularios de la agenda."""


class MissingWriteCredentialsError(RuntimeError):
    """Se lanza cuando no hay credenciales configuradas para escribir en Google Sheets."""


def load_config() -> dict:
    """Carga config.json desde la carpeta del proyecto si existe."""
    config_path = os.path.join(BASE_DIR, 'config.json')
    if os.path.exists(config_path):
        try:
            with open(config_path, 'r', encoding='utf-8') as f:
                data = json.load(f)
                return data if isinstance(data, dict) else {}
        except Exception:
            return {}
    return {}


def save_config_updates(updates: dict) -> dict:
    """Actualiza claves en config.json preservando la configuración existente."""
    config_path = os.path.join(BASE_DIR, 'config.json')
    current = load_config()
    current.update(updates)
    with open(config_path, 'w', encoding='utf-8') as f:
        json.dump(current, f, indent=2, ensure_ascii=False)
    return current


def strip_accents_lower(text: str) -> str:
    """Elimina acentos y convierte texto a minúsculas sin espacios extremos."""
    if text is None:
        return ''
    norm = unicodedata.normalize('NFKD', str(text)).encode('ascii', 'ignore').decode('utf-8')
    return norm.lower().strip()


def clean_text(text: str) -> str:
    """Normaliza texto: elimina acentos, signos de puntuación y expande abreviaturas comunes."""
    if not isinstance(text, str):
        return ''
    text = strip_accents_lower(text)
    for pattern, repl in ABBREVIATIONS.items():
        text = re.sub(pattern, repl, text)
    text = re.sub(r'[^a-z0-9\s]', ' ', text)
    return ' '.join(text.split())


def normalize_phone(value) -> str:
    """Limpia un número telefónico quitando sufijos '.0' de Excel, espacios y guiones."""
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return ''
    raw = str(value).strip()
    if raw.lower() in ('nan', 'none', 'null'):
        return ''
    if raw.endswith('.0') and raw[:-2].isdigit():
        raw = raw[:-2]
    cleaned = re.sub(r'[\s\-\(\)]+', '', raw)
    return cleaned


def normalize_gender(value) -> str:
    """Normaliza el género a 'Hno.', 'Hna.' o '' si está vacío."""
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return ''
    raw = str(value).strip()
    if not raw or raw.lower() in ('nan', 'none', 'null'):
        return ''
    key = strip_accents_lower(raw).rstrip('.')
    if key in ('hno', 'hermano', 'm', 'masculino', 'hombre'):
        return 'Hno.'
    if key in ('hna', 'hermana', 'f', 'femenino', 'mujer'):
        return 'Hna.'
    raise AgendaValidationError(
        f"El género '{raw}' no es válido. Usa 'Hno.' o 'Hna.' (o déjalo vacío)."
    )


def normalize_status(value, default: str = '1') -> str:
    """Normaliza estatus a '1' (activo) o '0' (inactivo)."""
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return default
    raw = str(value).strip()
    if not raw or raw.lower() in ('nan', 'none', 'null'):
        return default
    if raw.endswith('.0') and raw[:-2].isdigit():
        raw = raw[:-2]
    key = strip_accents_lower(raw)
    if key in ('1', 'activo', 'si', 'sí', 'true'):
        return '1'
    if key in ('0', 'inactivo', 'no', 'false'):
        return '0'
    raise AgendaValidationError(f"El estatus '{raw}' no es válido. Debe ser '1' o '0'.")


# ==================== Conexión a Google Sheets ====================
def _get_service_account_credentials():
    """Devuelve credenciales de Service Account (ruta o dict) si están configuradas."""
    from google.oauth2.service_account import Credentials

    scopes = ['https://www.googleapis.com/auth/spreadsheets']
    config = load_config()

    # 1. JSON directo en variable de entorno o config.json
    sa_info = os.environ.get('GOOGLE_SERVICE_ACCOUNT_JSON') or config.get('GOOGLE_SERVICE_ACCOUNT_INFO')
    if sa_info:
        info_dict = json.loads(sa_info) if isinstance(sa_info, str) else sa_info
        creds = Credentials.from_service_account_info(info_dict, scopes=scopes)
        return creds, info_dict.get('client_email')

    # 2. Archivo credentials.json
    cred_file = (
        os.environ.get('GOOGLE_CREDENTIALS_FILE')
        or config.get('GOOGLE_CREDENTIALS_FILE')
        or 'credentials.json'
    )
    if not os.path.isabs(cred_file):
        cred_file = os.path.join(BASE_DIR, cred_file)

    if os.path.exists(cred_file):
        with open(cred_file, 'r', encoding='utf-8') as f:
            info_dict = json.load(f)
        creds = Credentials.from_service_account_file(cred_file, scopes=scopes)
        return creds, info_dict.get('client_email')

    return None, None


def _get_apps_script_url() -> str:
    """Obtiene la URL del Web App de Google Apps Script si está configurada."""
    config = load_config()
    return (
        os.environ.get('GOOGLE_APPS_SCRIPT_URL')
        or config.get('GOOGLE_APPS_SCRIPT_URL')
        or ''
    ).strip()


def get_write_status() -> dict:
    """Informa si el sistema puede escribir en Google Sheets y con qué método."""
    try:
        creds, client_email = _get_service_account_credentials()
        if creds is not None:
            return {
                'configured': True,
                'mode': 'service_account',
                'service_account_email': client_email,
            }
    except Exception as exc:
        return {
            'configured': False,
            'mode': 'error',
            'error': f'Error al leer credentials.json: {exc}',
            'service_account_email': None,
        }

    apps_url = _get_apps_script_url()
    if apps_url:
        return {
            'configured': True,
            'mode': 'apps_script',
            'service_account_email': None,
        }

    return {
        'configured': False,
        'mode': 'readonly',
        'service_account_email': None,
    }


def _open_gspread_worksheet(sheet_id: str, sheet_name: str):
    """Abre la hoja de cálculo y pestaña usando gspread; la crea si no existe."""
    import gspread

    creds, client_email = _get_service_account_credentials()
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
            worksheet = spreadsheet.add_worksheet(title=sheet_name, rows=200, cols=10)
            worksheet.update('A1:E1', [AGENDA_COLUMNS])
        return worksheet
    except PermissionError as exc:
        detail = str(exc.__cause__ or exc)
        raise RuntimeError(
            f"Permiso denegado o Google Sheets API deshabilitada para la cuenta '{client_email}'. "
            f"Verifica que la Google Sheets API esté habilitada en Google Cloud y que compartiste la hoja como Editor con ese correo. Detalle: {detail}"
        ) from exc
    except gspread.exceptions.APIError as exc:
        raise RuntimeError(f"Error de Google Sheets API: {exc}") from exc


def _rows_to_records(rows_values: list[list[str]]) -> list[dict]:
    """Convierte matriz de valores (fila 1 = encabezados) a lista normalizada de publicadores."""
    if not rows_values:
        return []

    headers = [strip_accents_lower(h) for h in rows_values[0]]
    col_map = {}
    for idx, h in enumerate(headers):
        if h in ('id_todos', 'id'):
            col_map['id_todos'] = idx
        elif h == 'nombre':
            col_map['nombre'] = idx
        elif h in ('telefono', 'tel'):
            col_map['telefono'] = idx
        elif h in ('estatus', 'status'):
            col_map['estatus'] = idx
        elif h == 'genero':
            col_map['género'] = idx

    records = []
    for row_idx, row in enumerate(rows_values[1:], start=1):
        def get_col(key):
            i = col_map.get(key)
            if i is None or i >= len(row):
                return ''
            return str(row[i]).strip()

        nombre = ' '.join(get_col('nombre').split())
        telefono = normalize_phone(get_col('telefono'))
        raw_id = get_col('id_todos')
        if not nombre and not telefono and not raw_id:
            continue

        try:
            id_val = int(float(raw_id)) if raw_id else row_idx
        except ValueError:
            id_val = row_idx

        estatus_raw = get_col('estatus')
        estatus = estatus_raw if estatus_raw in ('0', '1') else ('0' if estatus_raw.lower() == 'inactivo' else '1')
        genero = get_col('género')

        records.append({
            'id_todos': id_val,
            'nombre': nombre,
            'telefono': telefono,
            'estatus': estatus,
            'género': genero,
        })

    return records


def _call_apps_script(payload: dict) -> dict:
    """Envía una petición al Web App de Google Apps Script configurado."""
    apps_url = _get_apps_script_url()
    if not apps_url:
        raise MissingWriteCredentialsError(
            "No hay credenciales configuradas para modificar Google Sheets."
        )
    resp = requests.post(apps_url, json=payload, timeout=25)
    if resp.status_code >= 400:
        raise RuntimeError(f"Error HTTP {resp.status_code} en Apps Script: {resp.text}")
    try:
        data = resp.json()
    except Exception as exc:
        raise RuntimeError(f"Respuesta inválida de Apps Script: {resp.text[:300]}") from exc
    if not data.get('success'):
        raise RuntimeError(data.get('error', 'Error desconocido en Apps Script'))
    return data


def read_agenda_records(sheet_id: str, sheet_name: str = 'todos') -> list[dict]:
    """Lee todos los publicadores de la pestaña 'todos' (priorizando gspread/Apps Script sobre gviz)."""
    creds, _ = _get_service_account_credentials()
    if creds is not None:
        ws = _open_gspread_worksheet(sheet_id, sheet_name)
        return _rows_to_records(ws.get_all_values())

    apps_url = _get_apps_script_url()
    if apps_url:
        try:
            data = _call_apps_script({
                'action': 'list',
                'sheet_id': sheet_id,
                'sheet_name': sheet_name,
            })
            if isinstance(data.get('records'), list):
                return _rows_to_records(
                    [AGENDA_COLUMNS] + [
                        [
                            r.get('id_todos', ''),
                            r.get('nombre', ''),
                            r.get('telefono', ''),
                            r.get('estatus', '1'),
                            r.get('género', r.get('genero', '')),
                        ]
                        for r in data['records']
                    ]
                )
        except Exception:
            # Si el Apps Script no tiene acción 'list', continúa con gviz CSV público
            pass

    url_agenda = (
        f"https://docs.google.com/spreadsheets/d/{sheet_id}/gviz/tq"
        f"?tqx=out:csv&sheet={quote(sheet_name)}&_ts={int(time.time())}"
    )
    df = pd.read_csv(url_agenda, dtype=str).fillna('')
    rows = [list(df.columns)] + df.values.tolist()
    return _rows_to_records(rows)


def read_agenda_dataframe(sheet_id: str, sheet_name: str = 'todos') -> pd.DataFrame:
    """Devuelve un DataFrame con columnas en minúsculas compatible con app.py."""
    records = read_agenda_records(sheet_id, sheet_name)
    if not records:
        return pd.DataFrame(columns=AGENDA_COLUMNS)
    df = pd.DataFrame(records)
    for col in AGENDA_COLUMNS:
        if col not in df.columns:
            df[col] = ''
    return df[AGENDA_COLUMNS]


def _write_all_records(sheet_id: str, records: list[dict], sheet_name: str = 'todos'):
    """Sobreescribe por completo la pestaña 'todos' en Google Sheets."""
    write_status = get_write_status()
    if not write_status['configured']:
        raise MissingWriteCredentialsError(
            "Para guardar cambios directamente en Google Sheets, configura 'credentials.json' "
            "o una URL de Google Apps Script en la sección de Configuración."
        )

    matrix = [AGENDA_COLUMNS] + [
        [
            int(r['id_todos']),
            str(r['nombre']),
            str(r['telefono']),
            int(r['estatus']) if str(r['estatus']) in ('0', '1') else 1,
            str(r.get('género', '')),
        ]
        for r in records
    ]

    if write_status['mode'] == 'service_account':
        ws = _open_gspread_worksheet(sheet_id, sheet_name)
        ws.clear()
        ws.update('A1', matrix, value_input_option='USER_ENTERED')
    else:
        _call_apps_script({
            'action': 'replace_all',
            'sheet_id': sheet_id,
            'sheet_name': sheet_name,
            'records': records,
        })


def _append_records(sheet_id: str, new_records: list[dict], sheet_name: str = 'todos'):
    """Agrega filas al final de la pestaña 'todos' en Google Sheets."""
    if not new_records:
        return
    write_status = get_write_status()
    if not write_status['configured']:
        raise MissingWriteCredentialsError(
            "Para guardar cambios directamente en Google Sheets, configura 'credentials.json' "
            "o una URL de Google Apps Script en la sección de Configuración."
        )

    rows = [
        [
            int(r['id_todos']),
            str(r['nombre']),
            str(r['telefono']),
            int(r['estatus']) if str(r['estatus']) in ('0', '1') else 1,
            str(r.get('género', '')),
        ]
        for r in new_records
    ]

    if write_status['mode'] == 'service_account':
        ws = _open_gspread_worksheet(sheet_id, sheet_name)
        existing_vals = ws.get_all_values()
        if not existing_vals:
            ws.update('A1', [AGENDA_COLUMNS] + rows, value_input_option='USER_ENTERED')
        else:
            ws.append_rows(rows, value_input_option='USER_ENTERED')
    else:
        _call_apps_script({
            'action': 'append',
            'sheet_id': sheet_id,
            'sheet_name': sheet_name,
            'records': new_records,
        })


def _update_single_row(sheet_id: str, updated_record: dict, sheet_name: str = 'todos'):
    """Actualiza una fila existente por id_todos en Google Sheets."""
    write_status = get_write_status()
    if not write_status['configured']:
        raise MissingWriteCredentialsError(
            "Para guardar cambios directamente en Google Sheets, configura 'credentials.json' "
            "o una URL de Google Apps Script en la sección de Configuración."
        )

    target_id = int(updated_record['id_todos'])
    if write_status['mode'] == 'service_account':
        ws = _open_gspread_worksheet(sheet_id, sheet_name)
        all_vals = ws.get_all_values()
        if not all_vals:
            raise AgendaValidationError(f"No se encontró el publicador con ID {target_id}.")
        headers = [strip_accents_lower(h) for h in all_vals[0]]
        id_col = next((i for i, h in enumerate(headers) if h in ('id_todos', 'id')), 0)
        target_row_num = None
        for r_idx, row in enumerate(all_vals[1:], start=2):
            val = row[id_col].strip() if id_col < len(row) else ''
            try:
                if val and int(float(val)) == target_id:
                    target_row_num = r_idx
                    break
            except ValueError:
                continue
        if target_row_num is None:
            raise AgendaValidationError(f"No se encontró el publicador con ID {target_id}.")

        row_values = [
            target_id,
            str(updated_record['nombre']),
            str(updated_record['telefono']),
            int(updated_record['estatus']) if str(updated_record['estatus']) in ('0', '1') else 1,
            str(updated_record.get('género', '')),
        ]
        ws.update(f"A{target_row_num}:E{target_row_num}", [row_values], value_input_option='USER_ENTERED')
    else:
        _call_apps_script({
            'action': 'update_row',
            'sheet_id': sheet_id,
            'sheet_name': sheet_name,
            'record': updated_record,
        })


def _delete_single_row(sheet_id: str, id_todos: int, sheet_name: str = 'todos'):
    """Elimina una fila por id_todos en Google Sheets."""
    write_status = get_write_status()
    if not write_status['configured']:
        raise MissingWriteCredentialsError(
            "Para guardar cambios directamente en Google Sheets, configura 'credentials.json' "
            "o una URL de Google Apps Script en la sección de Configuración."
        )

    target_id = int(id_todos)
    if write_status['mode'] == 'service_account':
        ws = _open_gspread_worksheet(sheet_id, sheet_name)
        all_vals = ws.get_all_values()
        if not all_vals:
            raise AgendaValidationError(f"No se encontró el publicador con ID {target_id}.")
        headers = [strip_accents_lower(h) for h in all_vals[0]]
        id_col = next((i for i, h in enumerate(headers) if h in ('id_todos', 'id')), 0)
        target_row_num = None
        for r_idx, row in enumerate(all_vals[1:], start=2):
            val = row[id_col].strip() if id_col < len(row) else ''
            try:
                if val and int(float(val)) == target_id:
                    target_row_num = r_idx
                    break
            except ValueError:
                continue
        if target_row_num is None:
            raise AgendaValidationError(f"No se encontró el publicador con ID {target_id}.")
        ws.delete_rows(target_row_num)
    else:
        _call_apps_script({
            'action': 'delete_row',
            'sheet_id': sheet_id,
            'sheet_name': sheet_name,
            'id_todos': target_id,
        })


# ==================== Detección de Nombres Similares ====================
def _meaningful_tokens(cleaned: str) -> list[str]:
    tokens = cleaned.split()
    filtered = [t for t in tokens if t not in SPANISH_CONNECTORS]
    return filtered if filtered else tokens


def _token_coverage(src_tokens: list[str], dst_tokens: list[str]) -> tuple[float, int]:
    """Calcula qué proporción de src_tokens coincide (exacto/prefijo/fuzzy) con dst_tokens."""
    if not src_tokens or not dst_tokens:
        return 0.0, 0
    scores = []
    matched_count = 0
    for st in src_tokens:
        best = 0.0
        for dt in dst_tokens:
            if st == dt or (len(st) >= 3 and dt.startswith(st)) or (len(dt) >= 3 and st.startswith(dt)):
                s = 1.0
            else:
                sim = SequenceMatcher(None, st, dt).ratio()
                s = sim if sim >= 0.78 else 0.0
            if s > best:
                best = s
        if best >= 0.78:
            matched_count += 1
        scores.append(best)
    return sum(scores) / len(scores), matched_count


def _phone_digits(value) -> str:
    """Extrae únicamente los dígitos de un teléfono normalizado."""
    return re.sub(r'\D', '', normalize_phone(value))


def _phones_match(phone_a: str, phone_b: str) -> bool:
    """Compara dos teléfonos considerando igualdad exacta o últimos 10 dígitos (p. ej. con/sin +52)."""
    da = _phone_digits(phone_a)
    db = _phone_digits(phone_b)
    if not da or not db:
        return False
    if da == db:
        return True
    if len(da) >= 10 and len(db) >= 10 and da[-10:] == db[-10:]:
        return True
    return False


def find_similar_publishers(
    candidate_name: str,
    existing_records: list[dict],
    candidate_phone: str = '',
    exclude_id: int | None = None,
    threshold: float = 0.70,
    limit: int = 5,
) -> list[dict]:
    """
    Busca duplicidades en existing_records por nombre similar y/o teléfono coincidente.
    Detecta coincidencias exactas, errores de escritura, nombres parciales/contenidos
    (p. ej. 'Israel Gonzalez' vs 'Jesus Israel Gonzalez Garcia') y teléfonos repetidos.
    """
    cleaned_cand = clean_text(candidate_name)
    has_cand_phone = bool(_phone_digits(candidate_phone))
    if not cleaned_cand and not has_cand_phone:
        return []

    cand_tokens = _meaningful_tokens(cleaned_cand) if cleaned_cand else []
    matches = []

    for rec in existing_records:
        if exclude_id is not None and rec.get('id_todos') == exclude_id:
            continue
        existing_name = str(rec.get('nombre', '')).strip()
        existing_phone = str(rec.get('telefono', '')).strip()
        same_phone = _phones_match(candidate_phone, existing_phone) if has_cand_phone else False

        cleaned_ext = clean_text(existing_name) if existing_name else ''
        name_score = 0.0
        name_reason = ''

        if cleaned_cand and cleaned_ext:
            if cleaned_cand == cleaned_ext:
                name_score = 1.0
                name_reason = 'Nombre idéntico'
            else:
                ext_tokens = _meaningful_tokens(cleaned_ext)
                fwd_score, fwd_hits = _token_coverage(cand_tokens, ext_tokens)
                rev_score, rev_hits = _token_coverage(ext_tokens, cand_tokens)
                dir_token_score = max(fwd_score, rev_score)

                overall_sim = SequenceMatcher(None, cleaned_cand, cleaned_ext).ratio()
                contain_score = (
                    1.0
                    if (len(cleaned_cand) >= 4 and cleaned_cand in cleaned_ext)
                    or (len(cleaned_ext) >= 4 and cleaned_ext in cleaned_cand)
                    else 0.0
                )

                min_len_tokens = min(len(cand_tokens), len(ext_tokens))
                max_hits = max(fwd_hits, rev_hits)
                if not (min_len_tokens >= 2 and max_hits < 2 and overall_sim < 0.75):
                    if min_len_tokens >= 2 and max_hits >= 2 and dir_token_score >= 0.85:
                        name_score = min(0.99, 0.72 * dir_token_score + 0.18 * overall_sim + 0.10 * contain_score)
                    else:
                        name_score = min(0.99, 0.60 * dir_token_score + 0.25 * overall_sim + 0.15 * contain_score)

                if name_score >= threshold:
                    name_reason = (
                        'Nombre parcial / incluido'
                        if contain_score == 1.0 or dir_token_score >= 0.9
                        else 'Nombre muy similar'
                    )

        name_hit = name_score >= threshold
        if not name_hit and not same_phone:
            continue

        if name_hit and same_phone:
            match_type = 'name_and_phone'
            reason = f"{name_reason} y mismo teléfono"
            combined_score = 1.0 if name_score >= 1.0 else max(name_score, 0.98)
        elif same_phone:
            match_type = 'phone'
            reason = 'Mismo número telefónico'
            combined_score = max(name_score, 0.95)
        else:
            match_type = 'name'
            reason = name_reason
            combined_score = name_score

        matches.append({
            'id_todos': rec.get('id_todos'),
            'nombre': existing_name,
            'telefono': existing_phone,
            'estatus': rec.get('estatus', '1'),
            'género': rec.get('género', ''),
            'similarity': round(combined_score, 3),
            'similarity_pct': int(round(combined_score * 100)),
            'name_similarity_pct': int(round(name_score * 100)),
            'same_phone': same_phone,
            'match_type': match_type,
            'reason': reason,
        })

    matches.sort(key=lambda m: m['similarity'], reverse=True)
    return matches[:limit]


# ==================== Parseo y Validación de Archivos Excel / CSV ====================
def _read_csv_bytes(file_bytes: bytes) -> pd.DataFrame:
    """Lee un CSV probando codificaciones comunes y autodetectando delimitador."""
    last_err = None
    for enc in ('utf-8-sig', 'utf-8', 'cp1252', 'latin-1'):
        try:
            text = file_bytes.decode(enc)
            sample = text[:4096]
            try:
                dialect = csv.Sniffer().sniff(sample, delimiters=',;\t|')
                sep = dialect.delimiter
            except Exception:
                sep = ';' if sample.count(';') > sample.count(',') else ','
            return pd.read_csv(io.StringIO(text), sep=sep, dtype=str)
        except Exception as exc:
            last_err = exc
    raise AgendaValidationError(f"No se pudo leer el archivo CSV: {last_err}")


def parse_uploaded_agenda_file(file_bytes: bytes, filename: str) -> list[dict]:
    """
    Lee un archivo Excel (cualquier variante soportada) o CSV y valida estrictamente
    que sus únicas columnas sean nombre, telefono y opcionalmente genero/género.
    """
    if not filename:
        raise AgendaValidationError("No se seleccionó ningún archivo.")

    ext = os.path.splitext(filename.lower())[1]
    if ext not in ALLOWED_EXTENSIONS:
        raise AgendaValidationError(
            f"Extensión '{ext or 'desconocida'}' no soportada. "
            "Usa .xlsx, .xls, .xlsm, .xlsb, .xltx, .xltm, .ods o .csv."
        )

    try:
        if ext == '.csv':
            df = _read_csv_bytes(file_bytes)
        else:
            engine = EXCEL_ENGINES[ext]
            bio = io.BytesIO(file_bytes)
            xls = pd.ExcelFile(bio, engine=engine)
            target_sheet = 0
            for sheet_title in xls.sheet_names:
                if strip_accents_lower(sheet_title) == 'todos':
                    target_sheet = sheet_title
                    break
            bio.seek(0)
            df = pd.read_excel(bio, sheet_name=target_sheet, engine=engine, dtype=str)
    except AgendaValidationError:
        raise
    except Exception as exc:
        raise AgendaValidationError(f"No se pudo abrir el archivo '{filename}': {exc}") from exc

    if df.empty and len(df.columns) == 0:
        raise AgendaValidationError("El archivo está vacío.")

    # Descartar columnas Unnamed que estén completamente vacías (sobrantes comunes de Excel)
    cols_to_drop = []
    for col in df.columns:
        col_str = str(col).strip()
        if col_str.lower().startswith('unnamed:'):
            if df[col].dropna().astype(str).str.strip().eq('').all():
                cols_to_drop.append(col)
            else:
                raise AgendaValidationError(
                    "El archivo contiene columnas sin encabezado con datos. "
                    "Asegúrate de que las únicas columnas tengan encabezado: nombre, telefono y (opcionalmente) genero."
                )
    if cols_to_drop:
        df = df.drop(columns=cols_to_drop)

    # Validar nombres de columnas permitidas
    canonical_cols = []
    seen = set()
    invalid_cols = []
    for col in df.columns:
        raw_col = str(col).strip()
        norm = strip_accents_lower(raw_col)
        if norm in ('nombre', 'telefono', 'genero'):
            if norm in seen:
                raise AgendaValidationError(f"La columna '{raw_col}' está duplicada en el archivo.")
            seen.add(norm)
            canonical_cols.append(norm)
        else:
            invalid_cols.append(raw_col)

    if invalid_cols:
        raise AgendaValidationError(
            f"El archivo contiene columnas no permitidas: {', '.join(invalid_cols)}. "
            "Asegúrate de que las únicas columnas sean: nombre, telefono y (opcionalmente) genero."
        )

    missing_required = [req for req in ('nombre', 'telefono') if req not in seen]
    if missing_required:
        raise AgendaValidationError(
            f"Faltan columnas obligatorias: {', '.join(missing_required)}. "
            "El archivo debe incluir al menos 'nombre' y 'telefono' (y opcionalmente 'genero')."
        )

    df.columns = canonical_cols
    df = df.fillna('').astype(str)

    # Eliminar filas completamente vacías
    non_empty_mask = df.apply(lambda r: any(str(v).strip() != '' for v in r), axis=1)
    df = df[non_empty_mask]

    if df.empty:
        raise AgendaValidationError("El archivo no contiene registros de publicadores.")

    parsed_rows = []
    for row_num, (_, row) in enumerate(df.iterrows(), start=2):
        nombre = ' '.join(row['nombre'].strip().split())
        telefono = normalize_phone(row['telefono'])
        genero_raw = row['genero'].strip() if 'genero' in df.columns else ''

        if not nombre:
            raise AgendaValidationError(f"Fila {row_num}: el campo 'nombre' es obligatorio.")
        if not telefono or not any(ch.isdigit() for ch in telefono):
            raise AgendaValidationError(
                f"Fila {row_num} ({nombre}): el campo 'telefono' es obligatorio y debe contener dígitos."
            )

        try:
            genero = normalize_gender(genero_raw)
        except AgendaValidationError as exc:
            raise AgendaValidationError(f"Fila {row_num} ({nombre}): {exc}") from exc

        parsed_rows.append({
            'nombre': nombre,
            'telefono': telefono,
            'género': genero,
            'estatus': '1',
        })

    return parsed_rows


# ==================== Operaciones de Negocio de la Agenda ====================
def validate_publisher_payload(nombre: str, telefono: str, genero: str = '', estatus: str = '1') -> dict:
    """Valida y normaliza los campos de un publicador enviado desde formulario."""
    clean_nombre = ' '.join(str(nombre or '').strip().split())
    if not clean_nombre:
        raise AgendaValidationError("El campo 'nombre' es obligatorio.")

    clean_tel = normalize_phone(telefono)
    if not clean_tel or not any(ch.isdigit() for ch in clean_tel):
        raise AgendaValidationError("El campo 'telefono' es obligatorio y debe contener dígitos.")

    clean_genero = normalize_gender(genero)
    clean_estatus = normalize_status(estatus, default='1')
    return {
        'nombre': clean_nombre,
        'telefono': clean_tel,
        'género': clean_genero,
        'estatus': clean_estatus,
    }


def analyze_agenda_upload(file_bytes: bytes, filename: str, sheet_id: str, mode: str = '') -> dict:
    """
    Valida un archivo Excel/CSV de agenda, verifica si ya existen datos en 'todos'
    (pidiendo elegir overwrite/append) y detecta posibles duplicados por similitud.
    """
    parsed_rows = parse_uploaded_agenda_file(file_bytes, filename)
    existing_records = read_agenda_records(sheet_id)
    existing_count = len(existing_records)

    mode_clean = strip_accents_lower(mode)
    if existing_count > 0 and mode_clean not in ('overwrite', 'append'):
        return {
            'step': 'choose_mode',
            'existing_count': existing_count,
            'parsed_count': len(parsed_rows),
            'preview_rows': parsed_rows[:5],
            'rows': parsed_rows,
        }

    effective_mode = mode_clean if mode_clean in ('overwrite', 'append') else 'overwrite'

    # Comparar contra existentes (si append) y contra filas previas del propio archivo
    reference_pool = list(existing_records) if effective_mode == 'append' else []
    annotated_rows = []
    conflict_count = 0

    for idx, row in enumerate(parsed_rows):
        similar = find_similar_publishers(
            row['nombre'],
            reference_pool,
            candidate_phone=row['telefono'],
        )
        if similar:
            conflict_count += 1
        annotated_rows.append({
            'temp_index': idx,
            'nombre': row['nombre'],
            'telefono': row['telefono'],
            'género': row['género'],
            'estatus': '1',
            'similar_matches': similar,
            'has_conflict': bool(similar),
        })
        reference_pool.append({
            'id_todos': f"archivo fila {idx + 2}",
            'nombre': row['nombre'],
            'telefono': row['telefono'],
            'estatus': '1',
            'género': row['género'],
        })

    if conflict_count > 0:
        return {
            'step': 'resolve_similar',
            'mode': effective_mode,
            'existing_count': existing_count,
            'parsed_count': len(annotated_rows),
            'conflict_count': conflict_count,
            'rows': annotated_rows,
        }

    return {
        'step': 'ready',
        'mode': effective_mode,
        'existing_count': existing_count,
        'parsed_count': len(annotated_rows),
        'conflict_count': 0,
        'rows': annotated_rows,
    }


def commit_agenda_upload(sheet_id: str, mode: str, rows_to_upload: list[dict]) -> dict:
    """Guarda en la hoja 'todos' las filas aprobadas en modo overwrite o append."""
    mode_clean = strip_accents_lower(mode)
    if mode_clean not in ('overwrite', 'append'):
        raise AgendaValidationError("Modo de carga inválido. Usa 'overwrite' o 'append'.")

    if not rows_to_upload:
        raise AgendaValidationError("No hay registros seleccionados para subir a la agenda.")

    validated = []
    for item in rows_to_upload:
        pub = validate_publisher_payload(
            nombre=item.get('nombre', ''),
            telefono=item.get('telefono', ''),
            genero=item.get('género', item.get('genero', '')),
            estatus='1',
        )
        validated.append(pub)

    if mode_clean == 'overwrite':
        numbered = []
        for idx, pub in enumerate(validated, start=1):
            numbered.append({
                'id_todos': idx,
                'nombre': pub['nombre'],
                'telefono': pub['telefono'],
                'estatus': '1',
                'género': pub['género'],
            })
        _write_all_records(sheet_id, numbered)
        return {'mode': 'overwrite', 'inserted': len(numbered), 'records': numbered}

    existing_records = read_agenda_records(sheet_id)
    max_id = max((int(r['id_todos']) for r in existing_records), default=0)
    appended = []
    for offset, pub in enumerate(validated, start=1):
        appended.append({
            'id_todos': max_id + offset,
            'nombre': pub['nombre'],
            'telefono': pub['telefono'],
            'estatus': '1',
            'género': pub['género'],
        })
    _append_records(sheet_id, appended)
    return {'mode': 'append', 'inserted': len(appended), 'records': appended}


def _build_duplicate_message(top: dict, candidate_phone: str, is_edit: bool = False) -> str:
    """Genera un mensaje descriptivo según si la coincidencia fue por nombre, teléfono o ambos."""
    action = "guardar este registro" if is_edit else "añadirlo"
    if top.get('match_type') == 'name_and_phone':
        return (
            f"Existe un registro con nombre parecido y el mismo teléfono: \"{top['nombre']}\" "
            f"(ID #{top['id_todos']}, Tel: {top['telefono']}). ¿Aún así deseas {action}?"
        )
    if top.get('match_type') == 'phone':
        return (
            f"El número telefónico {candidate_phone} ya está registrado a nombre de \"{top['nombre']}\" "
            f"(ID #{top['id_todos']}). ¿Aún así deseas {action}?"
        )
    return (
        f"Existe un nombre parecido en la agenda: \"{top['nombre']}\" "
        f"(ID #{top['id_todos']}, similitud {top['similarity_pct']}%). ¿Aún así deseas {action}?"
    )


def create_publisher(
    sheet_id: str,
    nombre: str,
    telefono: str,
    genero: str = '',
    force: bool = False,
) -> dict:
    """Da de alta un publicador con estatus '1' por defecto y validación de duplicados (nombre/teléfono)."""
    pub = validate_publisher_payload(nombre=nombre, telefono=telefono, genero=genero, estatus='1')
    existing_records = read_agenda_records(sheet_id)

    if not force:
        similar = find_similar_publishers(
            pub['nombre'],
            existing_records,
            candidate_phone=pub['telefono'],
        )
        if similar:
            return {
                'needs_confirmation': True,
                'similar_matches': similar,
                'message': _build_duplicate_message(similar[0], pub['telefono'], is_edit=False),
            }

    max_id = max((int(r['id_todos']) for r in existing_records), default=0)
    new_record = {
        'id_todos': max_id + 1,
        'nombre': pub['nombre'],
        'telefono': pub['telefono'],
        'estatus': '1',
        'género': pub['género'],
    }
    _append_records(sheet_id, [new_record])
    return {'needs_confirmation': False, 'publisher': new_record}


def update_publisher(
    sheet_id: str,
    id_todos: int,
    nombre: str,
    telefono: str,
    genero: str = '',
    estatus: str = '1',
    force: bool = False,
) -> dict:
    """Actualiza nombre, telefono, género o estatus de un publicador sin modificar su ID."""
    pub = validate_publisher_payload(nombre=nombre, telefono=telefono, genero=genero, estatus=estatus)
    existing_records = read_agenda_records(sheet_id)
    current = next((r for r in existing_records if int(r['id_todos']) == int(id_todos)), None)
    if current is None:
        raise AgendaValidationError(f"No se encontró el publicador con ID {id_todos}.")

    name_changed = clean_text(pub['nombre']) != clean_text(current['nombre'])
    phone_changed = not _phones_match(pub['telefono'], current.get('telefono', ''))
    if not force and (name_changed or phone_changed):
        similar = find_similar_publishers(
            pub['nombre'],
            existing_records,
            candidate_phone=pub['telefono'],
            exclude_id=int(id_todos),
        )
        if not name_changed:
            similar = [m for m in similar if m.get('same_phone')]
        if similar:
            return {
                'needs_confirmation': True,
                'similar_matches': similar,
                'message': _build_duplicate_message(similar[0], pub['telefono'], is_edit=True),
            }

    updated = {
        'id_todos': int(id_todos),
        'nombre': pub['nombre'],
        'telefono': pub['telefono'],
        'estatus': pub['estatus'],
        'género': pub['género'],
    }
    _update_single_row(sheet_id, updated)
    return {'needs_confirmation': False, 'publisher': updated}


def set_publisher_status(sheet_id: str, id_todos: int, estatus: str = '0') -> dict:
    """Cambia el estatus de un publicador ('0' para desactivar, '1' para activar)."""
    clean_status = normalize_status(estatus, default='0')
    existing_records = read_agenda_records(sheet_id)
    current = next((r for r in existing_records if int(r['id_todos']) == int(id_todos)), None)
    if current is None:
        raise AgendaValidationError(f"No se encontró el publicador con ID {id_todos}.")

    updated = dict(current)
    updated['estatus'] = clean_status
    _update_single_row(sheet_id, updated)
    return updated


def delete_publisher(sheet_id: str, id_todos: int) -> dict:
    """Elimina permanentemente un publicador de la hoja 'todos'."""
    existing_records = read_agenda_records(sheet_id)
    current = next((r for r in existing_records if int(r['id_todos']) == int(id_todos)), None)
    if current is None:
        raise AgendaValidationError(f"No se encontró el publicador con ID {id_todos}.")

    _delete_single_row(sheet_id, int(id_todos))
    return current


class AgendaService:
    """Servicio OOP para gestionar el directorio oficial de publicadores ('todos')."""

    def __init__(self, config=None, sheet_name: str | None = None):
        if config is None:
            from config_service import default_config
            config = default_config
        self.config = config
        self.sheet_name = sheet_name or config.sheet_name_agenda

    def _sheet_id(self, sheet_id: str | None) -> str:
        return self.config.resolve_sheet_id(sheet_id)

    def read_records(self, sheet_id: str | None = None) -> list[dict]:
        return read_agenda_records(self._sheet_id(sheet_id), sheet_name=self.sheet_name)

    def read_dataframe(self, sheet_id: str | None = None) -> pd.DataFrame:
        return read_agenda_dataframe(self._sheet_id(sheet_id), sheet_name=self.sheet_name)

    def get_official_names(self, sheet_id: str | None = None, only_active: bool = False) -> list[str]:
        records = self.read_records(sheet_id)
        if only_active:
            names = [r['nombre'] for r in records if str(r.get('estatus', '1')) == '1' and r.get('nombre')]
        else:
            names = [r['nombre'] for r in records if r.get('nombre')]
        return sorted(set(names), key=strip_accents_lower)

    @staticmethod
    def get_write_status() -> dict:
        return get_write_status()

    @staticmethod
    def configure_apps_script(url: str) -> dict:
        save_config_updates({'GOOGLE_APPS_SCRIPT_URL': url})
        return get_write_status()

    @staticmethod
    def build_template_file(fmt: str = 'xlsx', sheet_name: str = 'todos') -> tuple[bytes, str, str]:
        """Genera la plantilla descargable (.xlsx o .csv) para carga masiva de agenda."""
        fmt_clean = (fmt or 'xlsx').lower().strip()
        sample_df = pd.DataFrame([
            {'nombre': 'Juan Perez Lopez', 'telefono': '2221234567', 'genero': 'Hno.'},
            {'nombre': 'Maria Garcia Hernandez', 'telefono': '2229876543', 'genero': 'Hna.'},
        ])
        if fmt_clean == 'csv':
            return (
                sample_df.to_csv(index=False).encode('utf-8-sig'),
                'text/csv; charset=utf-8',
                'plantilla_agenda_todos.csv',
            )
        buf = io.BytesIO()
        with pd.ExcelWriter(buf, engine='openpyxl') as writer:
            sample_df.to_excel(writer, sheet_name=sheet_name, index=False)
        return (
            buf.getvalue(),
            'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
            'plantilla_agenda_todos.xlsx',
        )

    def analyze_upload(
        self,
        file_bytes: bytes,
        filename: str,
        sheet_id: str | None = None,
        mode: str = '',
    ) -> dict:
        return analyze_agenda_upload(file_bytes, filename, self._sheet_id(sheet_id), mode=mode)

    def commit_upload(
        self,
        sheet_id: str | None = None,
        mode: str = 'append',
        rows_to_upload: list[dict] | None = None,
    ) -> dict:
        return commit_agenda_upload(self._sheet_id(sheet_id), mode, rows_to_upload or [])

    def create_publisher(
        self,
        sheet_id: str | None,
        nombre: str,
        telefono: str,
        genero: str = '',
        force: bool = False,
    ) -> dict:
        return create_publisher(
            sheet_id=self._sheet_id(sheet_id),
            nombre=nombre,
            telefono=telefono,
            genero=genero,
            force=force,
        )

    def update_publisher(
        self,
        sheet_id: str | None,
        id_todos: int,
        nombre: str,
        telefono: str,
        estatus: str,
        genero: str,
        force: bool = False,
    ) -> dict:
        return update_publisher(
            sheet_id=self._sheet_id(sheet_id),
            id_todos=id_todos,
            nombre=nombre,
            telefono=telefono,
            estatus=estatus,
            genero=genero,
            force=force,
        )

    def set_status(self, sheet_id: str | None, id_todos: int, estatus: str = '0') -> dict:
        return set_publisher_status(self._sheet_id(sheet_id), id_todos, estatus=estatus)

    def delete_publisher(self, sheet_id: str | None, id_todos: int) -> dict:
        return delete_publisher(self._sheet_id(sheet_id), id_todos)


APPS_SCRIPT_TEMPLATE = r"""function doPost(e) {
  var lock = LockService.getScriptLock();
  lock.waitLock(15000);
  try {
    var req = JSON.parse(e.postData.contents);
    var ss = req.sheet_id ? SpreadsheetApp.openById(req.sheet_id) : SpreadsheetApp.getActiveSpreadsheet();
    var sheetName = req.sheet_name || 'todos';
    var sheet = ss.getSheetByName(sheetName) || ss.insertSheet(sheetName);
    var headers = ['id_todos', 'nombre', 'telefono', 'estatus', 'género'];

    if (req.action === 'list') {
      var vals = sheet.getDataRange().getValues();
      if (vals.length <= 1) return jsonOut({ success: true, records: [] });
      var recs = [];
      for (var i = 1; i < vals.length; i++) {
        if (!vals[i][0] && !vals[i][1]) continue;
        recs.push({
          id_todos: vals[i][0],
          nombre: vals[i][1],
          telefono: vals[i][2],
          estatus: vals[i][3],
          'género': vals[i][4]
        });
      }
      return jsonOut({ success: true, records: recs });
    }

    if (req.action === 'replace_all') {
      sheet.clearContents();
      var rows = [headers];
      (req.records || []).forEach(function(r) {
        rows.push([Number(r.id_todos), r.nombre, String(r.telefono), Number(r.estatus), r['género'] || '']);
      });
      sheet.getRange(1, 1, rows.length, 5).setValues(rows);
      return jsonOut({ success: true });
    }

    if (req.action === 'append') {
      if (sheet.getLastRow() === 0) sheet.appendRow(headers);
      var rows = (req.records || []).map(function(r) {
        return [Number(r.id_todos), r.nombre, String(r.telefono), Number(r.estatus), r['género'] || ''];
      });
      if (rows.length > 0) {
        sheet.getRange(sheet.getLastRow() + 1, 1, rows.length, 5).setValues(rows);
      }
      return jsonOut({ success: true });
    }

    if (req.action === 'update_row') {
      var rec = req.record;
      var data = sheet.getDataRange().getValues();
      for (var i = 1; i < data.length; i++) {
        if (Number(data[i][0]) === Number(rec.id_todos)) {
          sheet.getRange(i + 1, 1, 1, 5).setValues([[
            Number(rec.id_todos), rec.nombre, String(rec.telefono), Number(rec.estatus), rec['género'] || ''
          ]]);
          return jsonOut({ success: true });
        }
      }
      return jsonOut({ success: false, error: 'ID no encontrado: ' + rec.id_todos });
    }

    if (req.action === 'delete_row') {
      var data = sheet.getDataRange().getValues();
      for (var i = 1; i < data.length; i++) {
        if (Number(data[i][0]) === Number(req.id_todos)) {
          sheet.deleteRow(i + 1);
          return jsonOut({ success: true });
        }
      }
      return jsonOut({ success: false, error: 'ID no encontrado: ' + req.id_todos });
    }

    if (req.action === 'list_raw') {
      return jsonOut({ success: true, values: sheet.getDataRange().getValues() });
    }

    if (req.action === 'append_raw') {
      if (sheet.getLastRow() === 0 && req.headers) sheet.appendRow(req.headers);
      var rawRows = req.rows || [];
      if (rawRows.length > 0) {
        sheet.getRange(sheet.getLastRow() + 1, 1, rawRows.length, rawRows[0].length).setValues(rawRows);
      }
      return jsonOut({ success: true });
    }

    if (req.action === 'replace_raw') {
      sheet.clearContents();
      var matrix = req.matrix || [];
      if (matrix.length > 0) {
        sheet.getRange(1, 1, matrix.length, matrix[0].length).setValues(matrix);
      }
      return jsonOut({ success: true });
    }

    if (req.action === 'update_assignment_cover') {
      var data = sheet.getDataRange().getValues();
      var rNum = Number(req.row_num);
      var hint = req.match_hint || {};
      var targetRow = null;
      if (rNum >= 2 && rNum <= data.length) {
        if (!hint.nombre || String(data[rNum - 1][2]).trim().toLowerCase() === String(hint.nombre).trim().toLowerCase()) {
          targetRow = rNum;
        }
      }
      if (!targetRow) {
        for (var i = 1; i < data.length; i++) {
          if (String(data[i][2]).trim().toLowerCase() === String(hint.nombre || '').trim().toLowerCase() &&
              String(data[i][1]).trim().toLowerCase() === String(hint.asignacion || '').trim().toLowerCase() &&
              String(data[i][5]).trim().toLowerCase() === String(hint.sala || '').trim().toLowerCase()) {
            targetRow = i + 1;
            break;
          }
        }
      }
      if (!targetRow) return jsonOut({ success: false, error: 'Fila de asignación no encontrada' });
      sheet.getRange(targetRow, 4).setValue(req.presento || '');
      sheet.getRange(targetRow, 9).setValue(req.quien_cubre || '');
      return jsonOut({ success: true, row_num: targetRow });
    }

    if (req.action === 'update_assignment_row' || req.action === 'delete_assignment_row') {
      var data = sheet.getDataRange().getValues();
      var rNum = Number(req.row_num);
      var hint = req.match_hint || {};
      var targetRow = null;
      if (rNum >= 2 && rNum <= data.length &&
          (!hint.nombre || String(data[rNum - 1][2]).trim().toLowerCase() === String(hint.nombre).trim().toLowerCase())) {
        targetRow = rNum;
      }
      if (!targetRow) {
        for (var i = 1; i < data.length; i++) {
          if (String(data[i][2]).trim().toLowerCase() === String(hint.nombre || '').trim().toLowerCase() &&
              String(data[i][1]).trim().toLowerCase() === String(hint.asignacion || '').trim().toLowerCase() &&
              String(data[i][5]).trim().toLowerCase() === String(hint.sala || '').trim().toLowerCase()) {
            targetRow = i + 1;
            break;
          }
        }
      }
      if (!targetRow) return jsonOut({ success: false, error: 'Fila de asignación no encontrada' });
      if (req.action === 'delete_assignment_row') {
        sheet.deleteRow(targetRow);
      } else {
        sheet.getRange(targetRow, 1, 1, 10).setValues([req.row_values]);
      }
      return jsonOut({ success: true, row_num: targetRow });
    }

    return jsonOut({ success: false, error: 'Acción no soportada: ' + req.action });
  } catch (err) {
    return jsonOut({ success: false, error: err.toString() });
  } finally {
    lock.releaseLock();
  }
}

function jsonOut(obj) {
  return ContentService.createTextOutput(JSON.stringify(obj)).setMimeType(ContentService.MimeType.JSON);
}
"""
