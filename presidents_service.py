"""Servicios para el CRUD de la hoja 'Presidentes' y generación de recordatorios para presidentes."""

from datetime import datetime
import time
from urllib.parse import quote

import pandas as pd

import agenda_service
from agenda_service import (
    AgendaValidationError,
    MissingWriteCredentialsError,
    clean_text,
    find_similar_publishers,
    normalize_phone,
    strip_accents_lower,
)
import assignments_service

PRESIDENTES_COLUMNS = ['Nombre', 'Telefono']
SHEET_NAME_PRESIDENTES = 'Presidentes'


def _open_presidents_worksheet(sheet_id: str, sheet_name: str = SHEET_NAME_PRESIDENTES):
    """Abre la pestaña 'Presidentes' vía Service Account; la crea con encabezados si no existe."""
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
            worksheet = spreadsheet.add_worksheet(title=sheet_name, rows=100, cols=4)
            worksheet.update('A1:B1', [PRESIDENTES_COLUMNS])
        return worksheet
    except PermissionError as exc:
        detail = str(exc.__cause__ or exc)
        raise RuntimeError(
            f"Permiso denegado o Google Sheets API deshabilitada para '{client_email}'. Detalle: {detail}"
        ) from exc
    except gspread.exceptions.APIError as exc:
        raise RuntimeError(f"Error de Google Sheets API: {exc}") from exc


def _rows_to_presidents(rows_values: list[list[str]]) -> list[dict]:
    """Convierte matriz de Google Sheets en lista normalizada de presidentes."""
    if not rows_values:
        return []
    headers = [strip_accents_lower(h) for h in rows_values[0]]
    col_nombre = next((i for i, h in enumerate(headers) if 'nombre' in h), 0)
    col_tel = next((i for i, h in enumerate(headers) if 'tel' in h), 1)

    records = []
    for row_num, row in enumerate(rows_values[1:], start=2):
        raw_nom = str(row[col_nombre]).strip() if col_nombre < len(row) else ''
        raw_tel = row[col_tel] if col_tel < len(row) else ''
        nombre = ' '.join(raw_nom.split())
        telefono = normalize_phone(raw_tel)
        if not nombre and not telefono:
            continue
        records.append({
            'row_num': row_num,
            'Nombre': nombre,
            'Telefono': telefono,
        })

    records.sort(key=lambda r: strip_accents_lower(r.get('Nombre', '')))
    return records


def read_presidents_records(sheet_id: str, sheet_name: str = SHEET_NAME_PRESIDENTES) -> list[dict]:
    """Lee todos los presidentes de la hoja 'Presidentes' ordenados A-Z."""
    creds, _ = agenda_service._get_service_account_credentials()
    if creds is not None:
        ws = _open_presidents_worksheet(sheet_id, sheet_name)
        return _rows_to_presidents(ws.get_all_values())

    apps_url = agenda_service._get_apps_script_url()
    if apps_url:
        try:
            data = agenda_service._call_apps_script({
                'action': 'list_raw',
                'sheet_id': sheet_id,
                'sheet_name': sheet_name,
            })
            if isinstance(data.get('values'), list):
                return _rows_to_presidents(data['values'])
        except Exception:
            pass

    url = (
        f"https://docs.google.com/spreadsheets/d/{sheet_id}/gviz/tq"
        f"?tqx=out:csv&sheet={quote(sheet_name)}&_ts={int(time.time())}"
    )
    df = pd.read_csv(url, dtype=str).fillna('')
    rows = [list(df.columns)] + df.values.tolist()
    return _rows_to_presidents(rows)


def _validate_president_fields(nombre: str, telefono: str) -> tuple[str, str]:
    clean_nom = ' '.join(str(nombre or '').strip().split())
    if not clean_nom:
        raise AgendaValidationError("El campo 'Nombre' es obligatorio.")
    clean_tel = normalize_phone(telefono)
    if not clean_tel or not any(ch.isdigit() for ch in clean_tel):
        raise AgendaValidationError("El campo 'Telefono' es obligatorio y debe contener dígitos.")
    return clean_nom, clean_tel


def _to_similarity_pool(records: list[dict]) -> list[dict]:
    """Adapta registros de Presidentes para reutilizar find_similar_publishers."""
    return [
        {
            'id_todos': r['row_num'],
            'nombre': r['Nombre'],
            'telefono': r['Telefono'],
            'estatus': '1',
            'género': 'Hno.',
        }
        for r in records
    ]


def _locate_president_row(all_vals: list[list[str]], target_row_num: int | None, match_hint: dict) -> int:
    if not all_vals:
        raise AgendaValidationError("La hoja 'Presidentes' está vacía.")
    headers = [strip_accents_lower(h) for h in all_vals[0]]
    col_nom = next((i for i, h in enumerate(headers) if 'nombre' in h), 0)
    hint_nom = strip_accents_lower(match_hint.get('nombre', ''))

    if target_row_num and 2 <= int(target_row_num) <= len(all_vals):
        cell_nom = strip_accents_lower(all_vals[int(target_row_num) - 1][col_nom] if col_nom < len(all_vals[int(target_row_num) - 1]) else '')
        if not hint_nom or cell_nom == hint_nom:
            return int(target_row_num)

    for r_idx, row in enumerate(all_vals[1:], start=2):
        cell_nom = strip_accents_lower(row[col_nom] if col_nom < len(row) else '')
        if hint_nom and cell_nom == hint_nom:
            return r_idx

    raise AgendaValidationError("No se encontró el presidente especificado en la hoja 'Presidentes'.")


def create_president(
    sheet_id: str,
    nombre: str,
    telefono: str,
    force: bool = False,
    sheet_name: str = SHEET_NAME_PRESIDENTES,
) -> dict:
    """Agrega un presidente a la hoja 'Presidentes' con validación de duplicidad."""
    clean_nom, clean_tel = _validate_president_fields(nombre, telefono)
    existing = read_presidents_records(sheet_id, sheet_name)

    if not force:
        similar = find_similar_publishers(
            clean_nom,
            _to_similarity_pool(existing),
            candidate_phone=clean_tel,
        )
        if similar:
            return {
                'needs_confirmation': True,
                'similar_matches': similar,
                'message': agenda_service._build_duplicate_message(similar[0], clean_tel, is_edit=False),
            }

    write_status = agenda_service.get_write_status()
    if not write_status['configured']:
        raise MissingWriteCredentialsError(
            "Para modificar la hoja 'Presidentes', configura 'credentials.json' o una URL de Apps Script."
        )

    if write_status['mode'] == 'service_account':
        ws = _open_presidents_worksheet(sheet_id, sheet_name)
        vals = ws.get_all_values()
        if not vals:
            ws.update('A1:B2', [PRESIDENTES_COLUMNS, [clean_nom, clean_tel]], value_input_option='USER_ENTERED')
            new_row_num = 2
        else:
            ws.append_rows([[clean_nom, clean_tel]], value_input_option='USER_ENTERED')
            new_row_num = len(vals) + 1
    else:
        agenda_service._call_apps_script({
            'action': 'append_raw',
            'sheet_id': sheet_id,
            'sheet_name': sheet_name,
            'headers': PRESIDENTES_COLUMNS,
            'rows': [[clean_nom, clean_tel]],
        })
        new_row_num = len(existing) + 2

    return {
        'needs_confirmation': False,
        'president': {'row_num': new_row_num, 'Nombre': clean_nom, 'Telefono': clean_tel},
    }


def update_president(
    sheet_id: str,
    row_num: int | None,
    match_hint: dict,
    nombre: str,
    telefono: str,
    force: bool = False,
    sheet_name: str = SHEET_NAME_PRESIDENTES,
) -> dict:
    """Edita Nombre y Telefono de un presidente existente en 'Presidentes'."""
    clean_nom, clean_tel = _validate_president_fields(nombre, telefono)
    existing = read_presidents_records(sheet_id, sheet_name)
    current = next(
        (r for r in existing if (row_num and int(r['row_num']) == int(row_num)) or strip_accents_lower(r['Nombre']) == strip_accents_lower(match_hint.get('nombre', ''))),
        None,
    )
    if current is None:
        raise AgendaValidationError("No se encontró el presidente a editar.")

    name_changed = clean_text(clean_nom) != clean_text(current['Nombre'])
    phone_changed = not agenda_service._phones_match(clean_tel, current.get('Telefono', ''))
    if not force and (name_changed or phone_changed):
        similar = find_similar_publishers(
            clean_nom,
            _to_similarity_pool(existing),
            candidate_phone=clean_tel,
            exclude_id=current['row_num'],
        )
        if not name_changed:
            similar = [m for m in similar if m.get('same_phone')]
        if similar:
            return {
                'needs_confirmation': True,
                'similar_matches': similar,
                'message': agenda_service._build_duplicate_message(similar[0], clean_tel, is_edit=True),
            }

    write_status = agenda_service.get_write_status()
    if not write_status['configured']:
        raise MissingWriteCredentialsError(
            "Para modificar la hoja 'Presidentes', configura 'credentials.json' o una URL de Apps Script."
        )

    if write_status['mode'] == 'service_account':
        ws = _open_presidents_worksheet(sheet_id, sheet_name)
        resolved = _locate_president_row(ws.get_all_values(), row_num, match_hint)
        ws.update(f"A{resolved}:B{resolved}", [[clean_nom, clean_tel]], value_input_option='USER_ENTERED')
    else:
        resolved = current['row_num']
        agenda_service._call_apps_script({
            'action': 'update_assignment_row',
            'sheet_id': sheet_id,
            'sheet_name': sheet_name,
            'row_num': resolved,
            'match_hint': {'nombre': current['Nombre']},
            'row_values': [clean_nom, clean_tel],
        })

    return {
        'needs_confirmation': False,
        'president': {'row_num': resolved, 'Nombre': clean_nom, 'Telefono': clean_tel},
    }


def delete_president(
    sheet_id: str,
    row_num: int | None,
    match_hint: dict,
    sheet_name: str = SHEET_NAME_PRESIDENTES,
) -> dict:
    """Elimina un presidente de la hoja 'Presidentes'."""
    write_status = agenda_service.get_write_status()
    if not write_status['configured']:
        raise MissingWriteCredentialsError(
            "Para modificar la hoja 'Presidentes', configura 'credentials.json' o una URL de Apps Script."
        )

    if write_status['mode'] == 'service_account':
        ws = _open_presidents_worksheet(sheet_id, sheet_name)
        resolved = _locate_president_row(ws.get_all_values(), row_num, match_hint)
        ws.delete_rows(resolved)
    else:
        resolved = int(row_num or 0)
        agenda_service._call_apps_script({
            'action': 'delete_assignment_row',
            'sheet_id': sheet_id,
            'sheet_name': sheet_name,
            'row_num': resolved,
            'match_hint': match_hint,
        })

    return {'deleted_row_num': resolved}


# ==================== Generación de Mensaje para Presidentes ====================
def _format_spanish_friendly_date(fecha_iso: str) -> str:
    """Convierte 'YYYY-MM-DD' a '30 de octubre 2024' en español."""
    meses = [
        'enero', 'febrero', 'marzo', 'abril', 'mayo', 'junio',
        'julio', 'agosto', 'septiembre', 'octubre', 'noviembre', 'diciembre',
    ]
    dt = datetime.strptime(fecha_iso, '%Y-%m-%d')
    return f"{dt.day} de {meses[dt.month - 1]} {dt.year}"


def build_president_message(
    sheet_id: str,
    fecha: str,
    sala: str,
    nombre_presidente: str,
    telefono_presidente: str = '',
    sup_nombre: str = 'Diego Francisco',
    sup_tel: str = '2227167508',
    match_fn=None,
    sheet_name_assignments: str = 'Asignaciones',
    sheet_name_agenda: str = 'todos',
    sheet_name_presidents: str = SHEET_NAME_PRESIDENTES,
    country_code: str = '52',
    format_date_fn=None,
) -> dict:
    """
    Construye el recordatorio de WhatsApp para el presidente de sala de una semana/fecha dada,
    cruzando las asignaciones con 'todos' (incluyendo cobertura '¿Quién cubre?') y sin asumir
    que todas las asignaciones tienen pareja.
    """
    fecha_iso = assignments_service.parse_date_iso(fecha)
    if not fecha_iso:
        raise AgendaValidationError("Debes seleccionar una fecha o semana válida.")

    sala_clean = str(sala or '').strip()
    if sala_clean not in assignments_service.VALID_SALAS:
        raise AgendaValidationError("La sala debe ser 'Sala Principal' o 'Segunda Sala'.")

    pres_name = ' '.join(str(nombre_presidente or '').strip().split())
    if not pres_name:
        raise AgendaValidationError("Debes seleccionar un presidente.")

    pres_tel = normalize_phone(telefono_presidente)
    if not pres_tel:
        pres_records = read_presidents_records(sheet_id, sheet_name=sheet_name_presidents)
        found_p = next(
            (p for p in pres_records if strip_accents_lower(p['Nombre']) == strip_accents_lower(pres_name)),
            None,
        )
        if found_p:
            pres_tel = found_p['Telefono']

    # Leer Asignaciones y Agenda ('todos') en vivo
    df_asig = assignments_service.read_assignments_dataframe(
        sheet_id, sheet_name_assignments
    ).rename(str.lower, axis='columns')
    df_tel = agenda_service.read_agenda_dataframe(
        sheet_id, sheet_name_agenda
    ).rename(str.lower, axis='columns')

    if df_asig.empty:
        raise AgendaValidationError("No hay asignaciones registradas en la hoja 'Asignaciones'.")

    df_asig['fecha_iso'] = df_asig['fecha'].apply(assignments_service.parse_date_iso)
    df_asig['sala_clean'] = df_asig['sala'].fillna('').astype(str).str.strip()

    df_target = df_asig[
        (df_asig['fecha_iso'] == fecha_iso) &
        (df_asig['sala_clean'].str.lower() == sala_clean.lower())
    ].copy()

    if df_target.empty:
        raise AgendaValidationError(
            f"No se encontraron asignaciones para el {fecha_iso} en '{sala_clean}'."
        )

    df_tel['nombre'] = df_tel['nombre'].fillna('').astype(str).str.strip()
    if 'estatus' in df_tel.columns:
        df_tel['_sort_est'] = df_tel['estatus'].astype(str).apply(lambda s: 0 if s.strip() == '1' else 1)
        df_tel = df_tel.sort_values('_sort_est').drop(columns=['_sort_est'])
    df_tel_unique = df_tel.drop_duplicates(subset=['nombre'], keep='first')
    official_names = [n for n in df_tel_unique['nombre'].tolist() if n]
    tel_by_name = {
        row['nombre']: normalize_phone(row['telefono'])
        for _, row in df_tel_unique.iterrows()
        if row['nombre']
    }

    def resolve_name_and_phone(raw_name: str) -> tuple[str, str]:
        cleaned = str(raw_name or '').strip()
        if not cleaned:
            return '', ''
        if match_fn is not None and official_names:
            matched, _, _ = match_fn(cleaned, official_names)
        else:
            matched = cleaned
        return matched, tel_by_name.get(matched, '')

    # Agrupar preservando el orden de aparición por asignación ('titulo en el programa' / 'asignación')
    grouped: list[tuple[str, list[dict]]] = []
    group_index: dict[str, int] = {}

    for _, r in df_target.iterrows():
        titulo = str(r.get('titulo en el programa') or r.get('asignación') or '').strip()
        nom_orig = str(r.get('nombre') or '').strip()
        cubre_orig = str(r.get('¿quién cubre?') or '').strip()
        es_tit = str(r.get('es titular') or '').strip()
        presento = str(r.get('presentó') or '').strip()

        nom_oficial, tel_oficial = resolve_name_and_phone(nom_orig)
        cubre_oficial, tel_cubre = resolve_name_and_phone(cubre_orig)

        entry = {
            'titulo': titulo,
            'nombre': nom_oficial,
            'nombre_original': nom_orig,
            'telefono': tel_oficial,
            'quien_cubre': cubre_oficial,
            'telefono_quien_cubre': tel_cubre,
            'es_titular': es_tit,
            'presento': presento,
        }

        key = titulo.lower()
        if key not in group_index:
            group_index[key] = len(grouped)
            grouped.append((titulo, []))
        grouped[group_index[key]][1].append(entry)

    fecha_friendly = format_date_fn(fecha_iso) if format_date_fn else _format_spanish_friendly_date(fecha_iso)
    asignaciones_texto = ''
    resumen_items = []

    for titulo, rows_grp in grouped:
        asignaciones_texto += f"\n*Asignación: {titulo}*\n"
        is_individual = (
            'lectura' in titulo.lower()
            or 'discurso' in titulo.lower()
            or len(rows_grp) == 1
        )

        if is_individual:
            r0 = rows_grp[0]
            if r0['quien_cubre']:
                asignaciones_texto += (
                    f"{r0['quien_cubre']} (Cel: {r0['telefono_quien_cubre'] or 'Sin teléfono'}). "
                    f"_No asignado originalmente (cubre a {r0['nombre']})_\n"
                )
                resumen_items.append({
                    'titulo': titulo,
                    'tipo': 'Individual',
                    'titular': r0['quien_cubre'],
                    'titular_tel': r0['telefono_quien_cubre'],
                    'titular_modificado': True,
                })
            else:
                asignaciones_texto += f"{r0['nombre']} (Cel: {r0['telefono'] or 'Sin teléfono'})\n"
                resumen_items.append({
                    'titulo': titulo,
                    'tipo': 'Individual',
                    'titular': r0['nombre'],
                    'titular_tel': r0['telefono'],
                    'titular_modificado': False,
                })
        else:
            tit_row = next((x for x in rows_grp if x['es_titular'] == 'Sí'), rows_grp[0])
            ayu_row = next((x for x in rows_grp if x is not tit_row), rows_grp[1])

            tit_eff = tit_row['quien_cubre'] or tit_row['nombre']
            tit_tel = tit_row['telefono_quien_cubre'] if tit_row['quien_cubre'] else tit_row['telefono']
            tit_mod = bool(tit_row['quien_cubre'])

            ayu_eff = ayu_row['quien_cubre'] or ayu_row['nombre']
            ayu_tel = ayu_row['telefono_quien_cubre'] if ayu_row['quien_cubre'] else ayu_row['telefono']
            ayu_mod = bool(ayu_row['quien_cubre'])

            if tit_mod or ayu_mod:
                asignaciones_texto += "_Asignados modificados de la siguiente manera:_\n"
            tit_note = f" _(cubre a {tit_row['nombre']})_" if tit_mod else ""
            ayu_note = f" _(cubre a {ayu_row['nombre']})_" if ayu_mod else ""

            asignaciones_texto += (
                f"Responsable: {tit_eff} (Cel: {tit_tel or 'Sin teléfono'}){tit_note}\n"
                f"Ayudante: {ayu_eff} (Cel: {ayu_tel or 'Sin teléfono'}){ayu_note}\n"
            )
            resumen_items.append({
                'titulo': titulo,
                'tipo': 'Pareja',
                'titular': tit_eff,
                'titular_tel': tit_tel,
                'titular_modificado': tit_mod,
                'ayudante': ayu_eff,
                'ayudante_tel': ayu_tel,
                'ayudante_modificado': ayu_mod,
            })

    message = (
        f"*Asunto: Recordatorio de asignación como presidente - {fecha_friendly}*\n\n"
        f"Hola Hno. {pres_name}.\n\n"
        f"Este es un mensaje de recordatorio de su asignación como *presidente de la {sala_clean}* el *{fecha_friendly}*.\n\n"
        f"Las asignaciones que deberá tener presente son:\n"
        f"{asignaciones_texto}\n"
        f"Le sugerimos contactar a los hermanos para ver si pueden apoyarles en algún aspecto de su asignación y, en caso de que requieran un reemplazo, favor de notificarlo al hermano {sup_nombre} al {sup_tel}.\n\n"
        f"_Nota: Verán que, en algunos casos, este mensaje indicará que algunos asignados fueron modificados, esto es porque el responsable o ayudante que fue originalmente asignado no podrá presentar la asignación. En caso de que se le notifique alguna modificación adicional al hermano {sup_nombre} en las asignaciones, él se lo hará saber._\n\n"
        f"Saludos y que Jehová lo bendiga."
    )

    tel_valido = bool(pres_tel and len(pres_tel) >= 10)
    cc = ''.join(ch for ch in str(country_code or '52') if ch.isdigit()) or '52'
    wa_url = f"https://web.whatsapp.com/send?phone=+{cc}{pres_tel}&text={quote(message)}" if tel_valido else ""

    return {
        'fecha_iso': fecha_iso,
        'fecha_friendly': fecha_friendly,
        'sala': sala_clean,
        'nombre_presidente': pres_name,
        'telefono_presidente': pres_tel,
        'tel_valido': tel_valido,
        'asignaciones': resumen_items,
        'total_asignaciones': len(resumen_items),
        'mensaje': message,
        'wa_url': wa_url,
    }


class PresidentsService:
    """Servicio OOP para el CRUD de presidentes y generación de sus recordatorios."""

    def __init__(self, config=None, matcher=None):
        if config is None:
            from config_service import default_config
            config = default_config
        self.config = config
        self.matcher = matcher

    def _sheet_id(self, sheet_id: str | None) -> str:
        return self.config.resolve_sheet_id(sheet_id)

    def read_records(self, sheet_id: str | None = None) -> list[dict]:
        return read_presidents_records(
            self._sheet_id(sheet_id),
            sheet_name=self.config.sheet_name_presidents,
        )

    def create(
        self,
        sheet_id: str | None,
        nombre: str,
        telefono: str,
        force: bool = False,
    ) -> dict:
        return create_president(
            sheet_id=self._sheet_id(sheet_id),
            nombre=nombre,
            telefono=telefono,
            force=force,
            sheet_name=self.config.sheet_name_presidents,
        )

    def update(
        self,
        sheet_id: str | None,
        row_num: int | None,
        match_hint: dict | None,
        nombre: str,
        telefono: str,
        force: bool = False,
    ) -> dict:
        return update_president(
            sheet_id=self._sheet_id(sheet_id),
            row_num=row_num,
            match_hint=match_hint,
            nombre=nombre,
            telefono=telefono,
            force=force,
            sheet_name=self.config.sheet_name_presidents,
        )

    def delete(
        self,
        sheet_id: str | None,
        row_num: int | None,
        match_hint: dict | None = None,
    ) -> dict:
        return delete_president(
            sheet_id=self._sheet_id(sheet_id),
            row_num=row_num,
            match_hint=match_hint,
            sheet_name=self.config.sheet_name_presidents,
        )

    def build_message(
        self,
        sheet_id: str | None,
        fecha: str,
        sala: str,
        nombre_presidente: str,
        telefono_presidente: str = '',
        sup_nombre: str | None = None,
        sup_tel: str | None = None,
    ) -> dict:
        match_fn = self.matcher.find_best_match if self.matcher is not None else None
        return build_president_message(
            sheet_id=self._sheet_id(sheet_id),
            fecha=fecha,
            sala=sala,
            nombre_presidente=nombre_presidente,
            telefono_presidente=telefono_presidente,
            sup_nombre=sup_nombre or self.config.coordinator_name,
            sup_tel=sup_tel or self.config.coordinator_phone,
            match_fn=match_fn,
            sheet_name_assignments=self.config.sheet_name_assignments,
            sheet_name_agenda=self.config.sheet_name_agenda,
            sheet_name_presidents=self.config.sheet_name_presidents,
            country_code=self.config.whatsapp_country_code,
            format_date_fn=self.config.format_friendly_date,
        )

