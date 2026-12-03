"""Servicios OOP para gestión de la agenda de publicadores en SQLite local."""

import csv
import io
import os
import re
import unicodedata
from difflib import SequenceMatcher
from typing import Optional

import pandas as pd

from config_service import AppConfig, default_config
from db_service import SQLiteDatabase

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
    return re.sub(r'[\s\-\(\)]+', '', raw)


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
    return re.sub(r'\D', '', normalize_phone(value))


def _phones_match(phone_a: str, phone_b: str) -> bool:
    """Compara dos teléfonos considerando igualdad exacta o últimos 10 dígitos."""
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
    """Busca duplicidades en existing_records por nombre similar y/o teléfono coincidente."""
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


def _read_csv_bytes(file_bytes: bytes) -> pd.DataFrame:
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
    """Lee un archivo Excel o CSV validando columnas nombre, telefono y genero."""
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
                if strip_accents_lower(sheet_title) in ('todos', 'agenda', 'publicadores'):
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

    cols_to_drop = []
    for col in df.columns:
        col_str = str(col).strip()
        if col_str.lower().startswith('unnamed:'):
            if df[col].dropna().astype(str).str.strip().eq('').all():
                cols_to_drop.append(col)
            else:
                raise AgendaValidationError(
                    "El archivo contiene columnas sin encabezado con datos. "
                    "Asegúrate de usar únicamente: nombre, telefono y (opcionalmente) genero."
                )
    if cols_to_drop:
        df = df.drop(columns=cols_to_drop)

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
            "Asegúrate de usar únicamente: nombre, telefono y (opcionalmente) genero."
        )

    missing_required = [req for req in ('nombre', 'telefono') if req not in seen]
    if missing_required:
        raise AgendaValidationError(
            f"Faltan columnas obligatorias: {', '.join(missing_required)}."
        )

    df.columns = canonical_cols
    df = df.fillna('').astype(str)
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


def validate_publisher_payload(nombre: str, telefono: str, genero: str = '', estatus: str = '1') -> dict:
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


def _build_duplicate_message(top: dict, candidate_phone: str, is_edit: bool = False) -> str:
    action = 'guardar los cambios' if is_edit else 'agregar este registro'
    if top.get('match_type') == 'name_and_phone':
        return (
            f"Ya existe un registro con nombre muy parecido y el mismo teléfono ({top['telefono']}): "
            f"\"{top['nombre']}\" (#{top['id_todos']}). ¿Aún así deseas {action}?"
        )
    if top.get('match_type') == 'phone':
        return (
            f"El número telefónico {candidate_phone} ya pertenece a \"{top['nombre']}\" "
            f"(#{top['id_todos']}). ¿Aún así deseas {action}?"
        )
    return (
        f"Existe un nombre parecido en la agenda: \"{top['nombre']}\" "
        f"(#{top['id_todos']}, similitud {top['similarity_pct']}%). ¿Aún así deseas {action}?"
    )


class AgendaService:
    """Servicio OOP para gestionar el directorio de publicadores sobre SQLite."""

    def __init__(self, db: Optional[SQLiteDatabase] = None, config: Optional[AppConfig] = None):
        self.config = config or default_config
        self.db = db or SQLiteDatabase(self.config.resolved_db_path)

    def read_records(self) -> list[dict]:
        """Devuelve todos los publicadores ordenados alfabéticamente (A-Z)."""
        with self.db.read_connection() as conn:
            rows = conn.execute(
                "SELECT id_todos, nombre, telefono, estatus, genero FROM publicadores"
            ).fetchall()
        records = [
            {
                'id_todos': int(r['id_todos']),
                'nombre': r['nombre'],
                'telefono': r['telefono'],
                'estatus': str(r['estatus']),
                'género': r['genero'],
            }
            for r in rows
        ]
        records.sort(key=lambda r: strip_accents_lower(r.get('nombre', '')))
        return records

    def read_dataframe(self) -> pd.DataFrame:
        records = self.read_records()
        if not records:
            return pd.DataFrame(columns=AGENDA_COLUMNS)
        df = pd.DataFrame(records)
        for col in AGENDA_COLUMNS:
            if col not in df.columns:
                df[col] = ''
        return df[AGENDA_COLUMNS]

    def get_official_names(self, only_active: bool = False) -> list[str]:
        records = self.read_records()
        if only_active:
            names = [r['nombre'] for r in records if str(r.get('estatus', '1')) == '1' and r.get('nombre')]
        else:
            names = [r['nombre'] for r in records if r.get('nombre')]
        return sorted(set(names), key=strip_accents_lower)

    @staticmethod
    def build_template_file(fmt: str = 'xlsx') -> tuple[bytes, str, str]:
        fmt_clean = (fmt or 'xlsx').lower().strip()
        sample_df = pd.DataFrame([
            {'nombre': 'Juan Perez Lopez', 'telefono': '2221234567', 'genero': 'Hno.'},
            {'nombre': 'Maria Garcia Hernandez', 'telefono': '2229876543', 'genero': 'Hna.'},
        ])
        if fmt_clean == 'csv':
            return (
                sample_df.to_csv(index=False).encode('utf-8-sig'),
                'text/csv; charset=utf-8',
                'plantilla_agenda.csv',
            )
        buf = io.BytesIO()
        with pd.ExcelWriter(buf, engine='openpyxl') as writer:
            sample_df.to_excel(writer, sheet_name='Publicadores', index=False)
        return (
            buf.getvalue(),
            'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
            'plantilla_agenda.xlsx',
        )

    def analyze_upload(self, file_bytes: bytes, filename: str, mode: str = '') -> dict:
        parsed_rows = parse_uploaded_agenda_file(file_bytes, filename)
        existing_records = self.read_records()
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

    def commit_upload(self, mode: str = 'append', rows_to_upload: list[dict] | None = None) -> dict:
        mode_clean = strip_accents_lower(mode)
        if mode_clean not in ('overwrite', 'append'):
            raise AgendaValidationError("Modo de carga inválido. Usa 'overwrite' o 'append'.")
        if not rows_to_upload:
            raise AgendaValidationError("No hay registros seleccionados para subir a la agenda.")

        validated = [
            validate_publisher_payload(
                nombre=item.get('nombre', ''),
                telefono=item.get('telefono', ''),
                genero=item.get('genero', item.get('género', '')),
                estatus=item.get('estatus', '1'),
            )
            for item in rows_to_upload
        ]

        inserted_records = []
        with self.db.transaction() as conn:
            if mode_clean == 'overwrite':
                conn.execute("DELETE FROM publicadores")
                conn.execute("DELETE FROM sqlite_sequence WHERE name='publicadores'")

            for pub in validated:
                cur = conn.execute(
                    """
                    INSERT INTO publicadores (nombre, telefono, estatus, genero)
                    VALUES (?, ?, ?, ?)
                    """,
                    (pub['nombre'], pub['telefono'], pub['estatus'], pub['género']),
                )
                inserted_records.append({
                    'id_todos': int(cur.lastrowid),
                    'nombre': pub['nombre'],
                    'telefono': pub['telefono'],
                    'estatus': pub['estatus'],
                    'género': pub['género'],
                })

            total = conn.execute("SELECT COUNT(*) FROM publicadores").fetchone()[0]

        return {
            'mode': mode_clean,
            'inserted': len(inserted_records),
            'total': total,
            'records': inserted_records,
        }

    def create_publisher(
        self,
        nombre: str,
        telefono: str,
        genero: str = '',
        force: bool = False,
    ) -> dict:
        pub = validate_publisher_payload(nombre=nombre, telefono=telefono, genero=genero, estatus='1')
        existing_records = self.read_records()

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

        with self.db.transaction() as conn:
            cur = conn.execute(
                """
                INSERT INTO publicadores (nombre, telefono, estatus, genero)
                VALUES (?, ?, '1', ?)
                """,
                (pub['nombre'], pub['telefono'], pub['género']),
            )
            new_id = int(cur.lastrowid)

        return {
            'needs_confirmation': False,
            'publisher': {
                'id_todos': new_id,
                'nombre': pub['nombre'],
                'telefono': pub['telefono'],
                'estatus': '1',
                'género': pub['género'],
            },
        }

    def update_publisher(
        self,
        id_todos: int,
        nombre: str,
        telefono: str,
        genero: str = '',
        estatus: str = '1',
        force: bool = False,
    ) -> dict:
        existing_records = self.read_records()
        current = next((r for r in existing_records if int(r['id_todos']) == int(id_todos)), None)
        if current is None:
            raise AgendaValidationError(f"No se encontró el publicador con ID {id_todos}.")

        pub = validate_publisher_payload(nombre=nombre, telefono=telefono, genero=genero, estatus=estatus)
        if not force:
            similar = find_similar_publishers(
                pub['nombre'],
                existing_records,
                candidate_phone=pub['telefono'],
                exclude_id=int(id_todos),
            )
            if similar:
                return {
                    'needs_confirmation': True,
                    'similar_matches': similar,
                    'message': _build_duplicate_message(similar[0], pub['telefono'], is_edit=True),
                }

        with self.db.transaction() as conn:
            conn.execute(
                """
                UPDATE publicadores
                   SET nombre = ?, telefono = ?, estatus = ?, genero = ?,
                       updated_at = datetime('now', 'localtime')
                 WHERE id_todos = ?
                """,
                (pub['nombre'], pub['telefono'], pub['estatus'], pub['género'], int(id_todos)),
            )

        return {
            'needs_confirmation': False,
            'publisher': {
                'id_todos': int(id_todos),
                'nombre': pub['nombre'],
                'telefono': pub['telefono'],
                'estatus': pub['estatus'],
                'género': pub['género'],
            },
        }

    def set_status(self, id_todos: int, estatus: str = '0') -> dict:
        clean_status = normalize_status(estatus, default='0')
        with self.db.transaction() as conn:
            row = conn.execute(
                "SELECT id_todos, nombre, telefono, estatus, genero FROM publicadores WHERE id_todos = ?",
                (int(id_todos),),
            ).fetchone()
            if row is None:
                raise AgendaValidationError(f"No se encontró el publicador con ID {id_todos}.")
            conn.execute(
                """
                UPDATE publicadores
                   SET estatus = ?, updated_at = datetime('now', 'localtime')
                 WHERE id_todos = ?
                """,
                (clean_status, int(id_todos)),
            )

        return {
            'id_todos': int(row['id_todos']),
            'nombre': row['nombre'],
            'telefono': row['telefono'],
            'estatus': clean_status,
            'género': row['genero'],
        }

    def delete_publisher(self, id_todos: int) -> dict:
        with self.db.transaction() as conn:
            row = conn.execute(
                "SELECT id_todos, nombre, telefono, estatus, genero FROM publicadores WHERE id_todos = ?",
                (int(id_todos),),
            ).fetchone()
            if row is None:
                raise AgendaValidationError(f"No se encontró el publicador con ID {id_todos}.")
            conn.execute("DELETE FROM publicadores WHERE id_todos = ?", (int(id_todos),))

        return {
            'id_todos': int(row['id_todos']),
            'nombre': row['nombre'],
            'telefono': row['telefono'],
            'estatus': str(row['estatus']),
            'género': row['genero'],
        }
