"""Servicios OOP para el CRUD de presidentes y generación de recordatorios en SQLite."""

from typing import Optional
from urllib.parse import quote

from agenda_service import (
    AgendaService,
    AgendaValidationError,
    _build_duplicate_message,
    find_similar_publishers,
    normalize_phone,
    strip_accents_lower,
)
from assignments_service import AssignmentsService, VALID_SALAS, parse_date_iso
from config_service import AppConfig, default_config
from db_service import SQLiteDatabase
from matching_service import NameMatcherService


def _validate_president_fields(nombre: str, telefono: str) -> tuple[str, str]:
    clean_nom = ' '.join(str(nombre or '').strip().split())
    if not clean_nom:
        raise AgendaValidationError("El campo 'Nombre' es obligatorio.")
    clean_tel = normalize_phone(telefono)
    if not clean_tel or not any(ch.isdigit() for ch in clean_tel):
        raise AgendaValidationError("El campo 'Telefono' es obligatorio y debe contener dígitos.")
    return clean_nom, clean_tel


def _to_similarity_pool(records: list[dict]) -> list[dict]:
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


class PresidentsService:
    """Servicio OOP para administrar presidentes de sala y armar sus recordatorios WhatsApp."""

    def __init__(
        self,
        db: Optional[SQLiteDatabase] = None,
        agenda_service: Optional[AgendaService] = None,
        assignments_service: Optional[AssignmentsService] = None,
        config: Optional[AppConfig] = None,
        matcher: Optional[NameMatcherService] = None,
    ):
        self.config = config or default_config
        self.db = db or SQLiteDatabase(self.config.resolved_db_path)
        self.agenda_service = agenda_service or AgendaService(db=self.db, config=self.config)
        self.assignments_service = assignments_service or AssignmentsService(
            db=self.db, agenda_service=self.agenda_service, config=self.config
        )
        self.matcher = matcher or NameMatcherService(aliases=self.config.custom_aliases)

    def read_records(self) -> list[dict]:
        """Lee todos los presidentes de SQLite ordenados A-Z."""
        with self.db.read_connection() as conn:
            rows = conn.execute("SELECT id, nombre, telefono FROM presidentes").fetchall()
        records = [
            {'row_num': int(r['id']), 'Nombre': r['nombre'], 'Telefono': r['telefono']}
            for r in rows
        ]
        records.sort(key=lambda r: strip_accents_lower(r.get('Nombre', '')))
        return records

    def create(self, nombre: str, telefono: str, force: bool = False) -> dict:
        clean_nom, clean_tel = _validate_president_fields(nombre, telefono)
        existing = self.read_records()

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
                    'message': _build_duplicate_message(similar[0], clean_tel, is_edit=False),
                }

        with self.db.transaction() as conn:
            cur = conn.execute(
                "INSERT INTO presidentes (nombre, telefono) VALUES (?, ?)",
                (clean_nom, clean_tel),
            )
            new_id = int(cur.lastrowid)

        return {
            'needs_confirmation': False,
            'president': {
                'row_num': new_id,
                'Nombre': clean_nom,
                'Telefono': clean_tel,
            },
        }

    def _locate_id(self, row_num: int | None, match_hint: dict | None = None) -> int:
        hint = match_hint or {}
        with self.db.read_connection() as conn:
            if row_num is not None and int(row_num) > 0:
                row = conn.execute("SELECT id FROM presidentes WHERE id = ?", (int(row_num),)).fetchone()
                if row:
                    return int(row['id'])
            hint_nom = strip_accents_lower(hint.get('nombre', ''))
            if hint_nom:
                for r in conn.execute("SELECT id, nombre FROM presidentes").fetchall():
                    if strip_accents_lower(r['nombre']) == hint_nom:
                        return int(r['id'])
        raise AgendaValidationError("No se encontró el presidente especificado.")

    def update(
        self,
        row_num: int | None,
        match_hint: dict | None,
        nombre: str,
        telefono: str,
        force: bool = False,
    ) -> dict:
        clean_nom, clean_tel = _validate_president_fields(nombre, telefono)
        target_id = self._locate_id(row_num, match_hint)
        existing = self.read_records()

        if not force:
            similar = find_similar_publishers(
                clean_nom,
                _to_similarity_pool(existing),
                candidate_phone=clean_tel,
                exclude_id=target_id,
            )
            if similar:
                return {
                    'needs_confirmation': True,
                    'similar_matches': similar,
                    'message': _build_duplicate_message(similar[0], clean_tel, is_edit=True),
                }

        with self.db.transaction() as conn:
            conn.execute(
                """
                UPDATE presidentes
                   SET nombre = ?, telefono = ?, updated_at = datetime('now', 'localtime')
                 WHERE id = ?
                """,
                (clean_nom, clean_tel, target_id),
            )

        return {
            'needs_confirmation': False,
            'president': {
                'row_num': target_id,
                'Nombre': clean_nom,
                'Telefono': clean_tel,
            },
        }

    def delete(self, row_num: int | None, match_hint: dict | None = None) -> dict:
        target_id = self._locate_id(row_num, match_hint)
        with self.db.transaction() as conn:
            conn.execute("DELETE FROM presidentes WHERE id = ?", (target_id,))
        return {'deleted_row_num': target_id}

    def build_message(
        self,
        fecha: str,
        sala: str,
        nombre_presidente: str,
        telefono_presidente: str = '',
        sup_nombre: Optional[str] = None,
        sup_tel: Optional[str] = None,
    ) -> dict:
        """Construye el resumen WhatsApp para el presidente de sala leyendo asignaciones y agenda desde SQLite."""
        fecha_iso = parse_date_iso(fecha)
        if not fecha_iso:
            raise AgendaValidationError("Debes seleccionar una fecha o semana válida.")

        sala_clean = str(sala or '').strip()
        if sala_clean not in VALID_SALAS:
            raise AgendaValidationError("La sala debe ser 'Sala Principal' o 'Segunda Sala'.")

        pres_name = ' '.join(str(nombre_presidente or '').strip().split())
        if not pres_name:
            raise AgendaValidationError("Debes seleccionar un presidente.")

        pres_tel = normalize_phone(telefono_presidente)
        if not pres_tel:
            pres_records = self.read_records()
            found_p = next(
                (p for p in pres_records if strip_accents_lower(p['Nombre']) == strip_accents_lower(pres_name)),
                None,
            )
            if found_p:
                pres_tel = found_p['Telefono']

        sup_n = sup_nombre or self.config.coordinator_name
        sup_t = sup_tel or self.config.coordinator_phone

        df_asig = self.assignments_service.read_dataframe().rename(str.lower, axis='columns')
        df_tel = self.agenda_service.read_dataframe().rename(str.lower, axis='columns')

        if df_asig.empty:
            raise AgendaValidationError("No hay asignaciones registradas aún.")

        df_asig['fecha_iso'] = df_asig['fecha'].apply(parse_date_iso)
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
            if official_names:
                matched, _, _ = self.matcher.find_best_match(cleaned, official_names)
            else:
                matched = cleaned
            return matched, tel_by_name.get(matched, '')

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

        fecha_friendly = self.config.format_friendly_date(fecha_iso)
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
            f"Le sugerimos contactar a los hermanos para ver si pueden apoyarles en algún aspecto de su asignación y, en caso de que requieran un reemplazo, favor de notificarlo al hermano {sup_n} al {sup_t}.\n\n"
            f"_Nota: Verán que, en algunos casos, este mensaje indicará que algunos asignados fueron modificados, esto es porque el responsable o ayudante que fue originalmente asignado no podrá presentar la asignación. En caso de que se le notifique alguna modificación adicional al hermano {sup_n} en las asignaciones, él se lo hará saber._\n\n"
            f"Saludos y que Jehová lo bendiga."
        )

        tel_valido = bool(pres_tel and len(pres_tel) >= 10)
        cc = self.config.whatsapp_country_code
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
