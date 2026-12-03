"""Servicio OOP para generación y envío automatizado de recordatorios WhatsApp."""

import time
from typing import Optional
from urllib.parse import quote
import webbrowser

import numpy as np
import pandas as pd
import pyautogui

from agenda_service import AgendaService, AgendaValidationError, strip_accents_lower
from assignments_service import AssignmentsService, parse_date_iso
from config_service import AppConfig, default_config
from matching_service import NameMatcherService
import wol_service


class WhatsAppService:
    """Procesa asignaciones, resuelve parejas/reemplazos y envía mensajes vía WhatsApp Web."""

    def __init__(
        self,
        agenda_service: Optional[AgendaService] = None,
        assignments_service: Optional[AssignmentsService] = None,
        config: Optional[AppConfig] = None,
        matcher: Optional[NameMatcherService] = None,
    ):
        self.config = config or default_config
        self.agenda_service = agenda_service or AgendaService(config=self.config)
        self.assignments_service = assignments_service or AssignmentsService(
            agenda_service=self.agenda_service, config=self.config
        )
        self.matcher = matcher or NameMatcherService(aliases=self.config.custom_aliases)

    @staticmethod
    def format_enlace_for_whatsapp(enlace: str) -> str:
        """Formatea uno o múltiples enlaces (programa semanal + sub-enlaces) para WhatsApp."""
        raw = str(enlace or '').strip()
        if not raw:
            return ''
        lines = [ln.strip() for ln in raw.splitlines() if ln.strip()]
        if len(lines) == 1:
            return f" {lines[0]}"
        first = lines[0]
        rest = "\n".join(lines[1:])
        if first.startswith('http'):
            return f"\n• Programa semanal: {first}\n{rest}"
        return "\n" + "\n".join(lines)

    @staticmethod
    def enrich_enlace_from_manifest(fecha_iso: str, titulo: str, current_enlace: str) -> str:
        """Si la fila no tiene enlace guardado, intenta completarlo localmente desde wol_manifest.json."""
        if str(current_enlace or '').strip() or not fecha_iso:
            return str(current_enlace or '').strip()
        try:
            lookup = wol_service.get_week_program_for_date(fecha_iso, auto_fetch=False)
            if lookup.get('found') and lookup.get('week'):
                matched = wol_service.match_assignment_to_wol(
                    titulo, lookup['week'].get('assignments') or []
                )
                if matched and matched.get('match'):
                    return matched['match'].get('enlace_texto', '')
        except Exception:
            pass
        return ''

    @staticmethod
    def find_partner_record(records: list[dict], idx: int) -> Optional[dict]:
        """Encuentra el registro pareja (Titular <-> Ayudante) de la misma fecha, sala y asignación."""
        row = records[idx]
        es_titular = str(row.get('es titular', '')).strip()
        expected_partner_role = 'No' if es_titular == 'Sí' else 'Sí'
        key_fecha = row.get('fecha_iso', '')
        key_sala = str(row.get('sala', '')).strip().lower()
        key_asig = str(row.get('asignación', '') or row.get('titulo en el programa', '')).strip().lower()

        def _matches(cand: dict) -> bool:
            if str(cand.get('es titular', '')).strip() != expected_partner_role:
                return False
            if cand.get('fecha_iso', '') != key_fecha:
                return False
            if str(cand.get('sala', '')).strip().lower() != key_sala:
                return False
            cand_asig = str(cand.get('asignación', '') or cand.get('titulo en el programa', '')).strip().lower()
            return cand_asig == key_asig

        neighbor_idx = idx + 1 if es_titular == 'Sí' else idx - 1
        if 0 <= neighbor_idx < len(records) and _matches(records[neighbor_idx]):
            return records[neighbor_idx]

        for j, cand in enumerate(records):
            if j != idx and _matches(cand):
                return cand
        return None

    @staticmethod
    def effective_person(rec: dict) -> tuple[str, str, str, bool, bool]:
        """
        Devuelve (nombre_efectivo, telefono_efectivo, genero_efectivo, es_sustituto, falta_reemplazo)
        considerando las columnas '¿Quién cubre?' y 'Presentó'.
        """
        quien_cubre = str(rec.get('¿quién cubre?', '')).strip()
        presento = str(rec.get('presentó', '')).strip().lower()
        if quien_cubre:
            return (
                quien_cubre,
                str(rec.get('telefono_quien_cubre', '')).strip(),
                str(rec.get('género_quien_cubre', '')).strip(),
                True,
                False,
            )
        if presento == 'no':
            return ('', '', '', True, True)
        return (
            str(rec.get('nombre', '')).strip(),
            str(rec.get('telefono', '')).strip(),
            str(rec.get('género_del_asignado', '')).strip(),
            False,
            False,
        )

    def _build_message_text(
        self,
        *,
        is_individual: bool,
        es_titular: str,
        es_sustituto: bool,
        sin_reemplazo: bool,
        destinatario_genero: str,
        destinatario_nombre: str,
        nombre_original: str,
        titulo_programa: str,
        fecha_nueva: str,
        sala: str,
        enlace_wa: str,
        row_partner: str,
        row_partner_tel: str,
        sup_nombre: str,
        sup_tel: str,
    ) -> tuple[str, str]:
        """Genera el texto final del mensaje WhatsApp y el nombre visible si falta reemplazo."""
        if is_individual:
            if es_sustituto:
                if sin_reemplazo:
                    label = f"Sin reemplazo asignado (cancela {nombre_original})"
                    msg = (
                        f"⚠️ {nombre_original} marcó que no presentará '{titulo_programa}' el {fecha_nueva} ({sala}), "
                        f"pero aún no se ha asignado quién cubre en la columna '¿Quién cubre?'."
                    )
                    return msg, label
                msg = (
                    f"*Asunto: Recordatorio para cubrir asignación el {fecha_nueva}.* \n\n"
                    f"Hola {destinatario_genero} {destinatario_nombre}. \n\n"
                    f"El motivo de este mensaje es hacerle un recordatorio de su disponibilidad para cubrir a {nombre_original} al presentar en la *{sala}* la siguiente asignación:\n\n"
                    f"*{titulo_programa}* \n*Fecha:* {fecha_nueva}\n*Enlace a la asignación:*{enlace_wa} \n\n"
                    f"En caso de no poder presentar esta asignación, favor de avisarle al hermano {sup_nombre} al  {sup_tel} para poder buscar el reemplazo correspondiente. \n\n"
                    f"Muchas gracias y que Jehová le bendiga. "
                )
                return msg, destinatario_nombre
            msg = (
                f"*Asunto: Recordatorio para presentar asignación el {fecha_nueva}.* \n\n"
                f"Hola {destinatario_genero} {destinatario_nombre}. \n\n"
                f"El motivo de este mensaje es hacerle un recordatorio para presentar en la *{sala}* la siguiente asignación:\n\n"
                f"*{titulo_programa}* \n*Fecha:* {fecha_nueva}\n*Enlace a la asignación:*{enlace_wa} \n\n"
                f"En caso de no poder presentar esta asignación, favor de avisarle al hermano {sup_nombre} al  {sup_tel} para poder buscar el reemplazo correspondiente. \n\n"
                f"Muchas gracias y que Jehová le bendiga. "
            )
            return msg, destinatario_nombre

        if es_titular == 'Sí':
            if es_sustituto:
                if sin_reemplazo:
                    label = f"Sin reemplazo asignado (cancela {nombre_original})"
                    msg = (
                        f"⚠️ {nombre_original} (Titular) marcó que no presentará '{titulo_programa}' el {fecha_nueva} ({sala}), "
                        f"pero aún no se ha asignado quién cubre."
                    )
                    return msg, label
                msg = (
                    f"*Asunto: Recordatorio para cubrir asignación el {fecha_nueva}.* \n\n"
                    f"Hola {destinatario_genero} {destinatario_nombre}. \n\n "
                    f"El motivo de este mensaje es hacerle un recordatorio de su disponibilidad para cubrir a {nombre_original} en la *{sala}* para presentar la siguiente asignación: \n\n"
                    f"*{titulo_programa}* \n*Fecha:* {fecha_nueva} \n*Ayudante:* {row_partner}.\n*Enlace a la asignación:*{enlace_wa}\n"
                    f"Puede contactar a {row_partner} en el siguiente *número:* {row_partner_tel}. \n\n"
                    f"En caso de no poder presentar esta asignación, favor de avisarle al hermano {sup_nombre} al  {sup_tel}. \n\n"
                    f"Muchas gracias por su apoyo al cubrir la asignación y que Jehová le bendiga. "
                )
                return msg, destinatario_nombre
            msg = (
                f"*Asunto: Recordatorio para presentar asignación el {fecha_nueva}.* \n\n"
                f"Hola {destinatario_genero} {destinatario_nombre}. \n\n"
                f"El motivo de este mensaje es hacerle un recordatorio para presentar en la *{sala}* la siguiente asignación: \n\n"
                f"*{titulo_programa}* \n*Fecha:* {fecha_nueva} \n*Ayudante:* {row_partner}.\n*Enlace a la asignación:*{enlace_wa} \n"
                f"Puede contactar a {row_partner} en el siguiente *número:* {row_partner_tel}. \n\n"
                f"En caso de no poder presentar esta asignación, favor de avisarle al hermano {sup_nombre} al  {sup_tel} y a {row_partner} con antelación _ya que dicho ayudante tendría que presentar la asignación por usted_. \n\n"
                f"Muchas gracias por su apoyo al presentar la asignación y que Jehová le bendiga. "
            )
            return msg, destinatario_nombre

        if es_sustituto:
            if sin_reemplazo:
                label = f"Sin reemplazo asignado (cancela {nombre_original})"
                msg = (
                    f"⚠️ {nombre_original} (Ayudante) marcó que no presentará '{titulo_programa}' el {fecha_nueva} ({sala}), "
                    f"pero aún no se ha asignado quién cubre."
                )
                return msg, label
            msg = (
                f"*Asunto: Recordatorio para cubrir asignación el {fecha_nueva}.* \n\n"
                f"Hola {destinatario_genero} {destinatario_nombre}. \n\n"
                f"El motivo de este mensaje es hacerle un recordatorio de su disponibilidad para cubrir como *AYUDANTE de {row_partner}* para presentar la asignación: \n\n"
                f"*{titulo_programa}* \n*Sala:* {sala}\n*Fecha:* {fecha_nueva}\n*Enlace a la asignación:*{enlace_wa}\n\n"
                f"Puede contactar a {row_partner} en el siguiente *número:* {row_partner_tel}. \n\n"
                f"En caso de no poder presentar esta asignación, favor de avisarle al hermano {sup_nombre} al  {sup_tel}. \n\n"
                f"Muchas gracias por su apoyo al cubrir la asignación y que Jehová le bendiga. "
            )
            return msg, destinatario_nombre

        msg = (
            f"*Asunto: Recordatorio para presentar asignación el {fecha_nueva}.* \n\n"
            f"Hola {destinatario_genero} {destinatario_nombre}. \n\n"
            f"El motivo de este mensaje es hacerle un recordatorio de que se le ha asignado como *AYUDANTE de {row_partner}* para presentar la asignación: \n\n"
            f"*{titulo_programa}* \n*Sala:* {sala}\n*Fecha:* {fecha_nueva}\n"
            f"Puede contactar a {row_partner} en el siguiente *número:* {row_partner_tel}.\n*Enlace a la asignación:*{enlace_wa} \n\n"
            f"En caso de no poder presentar esta asignación, favor de avisarle al hermano {sup_nombre} al  {sup_tel} y a {row_partner} con antelación para buscar el reemplazo correspondiente. \n\n"
            f"Muchas gracias por su apoyo al presentar la asignación y que Jehová le bendiga. "
        )
        return msg, destinatario_nombre

    def process_assignments(
        self,
        start_date: Optional[str] = None,
        end_date: Optional[str] = None,
        sup_nombre: Optional[str] = None,
        sup_tel: Optional[str] = None,
    ) -> dict:
        """Lee asignaciones y directorio desde SQLite, resuelve parejas/reemplazos y genera los recordatorios."""
        if not start_date or not end_date:
            default_start, default_end = self.config.get_default_dates()
            start_date = start_date or default_start
            end_date = end_date or default_end

        superintendente = {
            'nombre': sup_nombre or self.config.coordinator_name,
            'telefono': sup_tel or self.config.coordinator_phone,
        }

        df_asignaciones = self.assignments_service.read_dataframe().rename(str.lower, axis='columns')
        df_telefonos = self.agenda_service.read_dataframe().rename(str.lower, axis='columns')

        df_asignaciones.drop(
            columns=[col for col in df_asignaciones.columns if 'unnamed' in col],
            inplace=True,
            errors='ignore',
        )
        df_telefonos.drop(
            columns=[col for col in df_telefonos.columns if 'unnamed' in col],
            inplace=True,
            errors='ignore',
        )

        df_asignaciones['nombre'] = df_asignaciones['nombre'].fillna('').astype(str).str.strip()
        if '¿quién cubre?' in df_asignaciones.columns:
            df_asignaciones['¿quién cubre?'] = df_asignaciones['¿quién cubre?'].fillna('').astype(str).str.strip()
        else:
            df_asignaciones['¿quién cubre?'] = ''

        df_telefonos['nombre'] = df_telefonos['nombre'].fillna('').astype(str).str.strip()
        official_names = [n for n in df_telefonos['nombre'].tolist() if n]

        match_logs: list[dict] = []
        df_asignaciones['nombre_original'] = df_asignaciones['nombre']
        df_asignaciones['nombre'] = df_asignaciones['nombre'].apply(
            lambda x: self.matcher.match_with_log(x, official_names, 'Asignado', match_logs)
        )
        df_asignaciones['quien_cubre_original'] = df_asignaciones['¿quién cubre?']
        df_asignaciones['¿quién cubre?'] = df_asignaciones['¿quién cubre?'].apply(
            lambda x: self.matcher.match_with_log(x, official_names, '¿Quién cubre?', match_logs)
        )

        df_asignaciones['fecha_raw'] = df_asignaciones['fecha'].fillna('').astype(str).str.strip()
        df_asignaciones['fecha'] = pd.to_datetime(df_asignaciones['fecha'], errors='coerce')
        df_telefonos['telefono'] = df_telefonos['telefono'].astype('object')
        if 'estatus' in df_telefonos.columns:
            df_telefonos['_sort_estatus'] = df_telefonos['estatus'].astype(str).apply(
                lambda s: 0 if s.strip() == '1' else 1
            )
            df_telefonos = df_telefonos.sort_values('_sort_estatus').drop(columns=['_sort_estatus'])
        df_telefonos_unique = df_telefonos.drop_duplicates(subset=['nombre'], keep='first')

        df_compilado = pd.merge(df_asignaciones, df_telefonos_unique, on='nombre', how='left')
        df_compilado['telefono'] = df_compilado['telefono'].apply(
            lambda x: '' if pd.isna(x) else str(x).replace('.0', '')
        )

        dt_start = pd.to_datetime(start_date)
        dt_end = pd.to_datetime(end_date)
        df_to_send = df_compilado[(df_compilado['fecha'] >= dt_start) & (df_compilado['fecha'] <= dt_end)].copy()

        df_to_send['fecha_iso'] = df_to_send['fecha'].dt.strftime('%Y-%m-%d')
        df_to_send['fecha_nueva'] = df_to_send['fecha_iso'].apply(self.config.format_friendly_date)

        df_to_send['¿quién cubre?'] = df_to_send['¿quién cubre?'].fillna('').astype(str).str.strip()
        df_telefonos_cubre = df_telefonos_unique[['nombre', 'género', 'telefono']].copy()
        df_telefonos_cubre['nombre'] = df_telefonos_cubre['nombre'].fillna('').astype(str).str.strip()

        df_to_send = pd.merge(
            left=df_to_send,
            right=df_telefonos_cubre,
            how='left',
            left_on='¿quién cubre?',
            right_on='nombre',
        )
        df_to_send.drop(labels=['nombre_y', 'id_todos', 'estatus'], axis='columns', inplace=True, errors='ignore')
        df_to_send.rename(columns={
            'nombre_x': 'nombre',
            'género_y': 'género_quien_cubre',
            'género_x': 'género_del_asignado',
            'telefono_x': 'telefono',
            'telefono_y': 'telefono_quien_cubre',
        }, inplace=True)
        df_to_send['telefono_quien_cubre'] = df_to_send['telefono_quien_cubre'].apply(
            lambda x: '' if pd.isna(x) else str(x).replace('.0', '')
        )
        df_to_send = df_to_send.astype(object).fillna('')

        records = df_to_send.to_dict('records')
        items = []
        cc = self.config.whatsapp_country_code

        for i, row in enumerate(records):
            fecha_nueva = row.get('fecha_nueva', '')
            nombre = row.get('nombre', '')
            nombre_orig = row.get('nombre_original', nombre)
            es_titular = row.get('es titular', '')
            presento = row.get('presentó', '')
            sala = row.get('sala', '')
            titulo_programa = row.get('titulo en el programa', '') or row.get('asignación', '')
            asignacion_col = row.get('asignación', '') or titulo_programa
            quien_cubre = row.get('¿quién cubre?', '')
            quien_cubre_orig = row.get('quien_cubre_original', quien_cubre)
            enlace = self.enrich_enlace_from_manifest(row.get('fecha_iso', ''), titulo_programa, row.get('enlace', ''))
            enlace_wa = self.format_enlace_for_whatsapp(enlace)

            titulo_lower = titulo_programa.lower()
            destinatario_nombre, destinatario_tel, destinatario_genero, es_sustituto, sin_reemplazo = self.effective_person(row)
            partner = (
                None
                if ('lectura' in titulo_lower or 'discurso' in titulo_lower)
                else self.find_partner_record(records, i)
            )
            is_individual = 'lectura' in titulo_lower or 'discurso' in titulo_lower or partner is None
            tipo_asignacion = 'Individual' if is_individual else 'Pareja'

            row_partner = ''
            row_partner_tel = ''
            if not is_individual and partner is not None:
                row_partner, row_partner_tel, _, _, partner_sin_reemplazo = self.effective_person(partner)
                if partner_sin_reemplazo:
                    row_partner = f"Reemplazo pendiente de {partner.get('nombre', '')}"
                    row_partner_tel = ''

            mensaje, destinatario_nombre = self._build_message_text(
                is_individual=is_individual,
                es_titular=es_titular,
                es_sustituto=es_sustituto,
                sin_reemplazo=sin_reemplazo,
                destinatario_genero=destinatario_genero,
                destinatario_nombre=destinatario_nombre,
                nombre_original=nombre,
                titulo_programa=titulo_programa,
                fecha_nueva=fecha_nueva,
                sala=sala,
                enlace_wa=enlace_wa,
                row_partner=row_partner,
                row_partner_tel=row_partner_tel,
                sup_nombre=superintendente['nombre'],
                sup_tel=superintendente['telefono'],
            )

            destinatario_tel = str(destinatario_tel).strip()
            tel_valido = bool(
                not sin_reemplazo and destinatario_tel and destinatario_tel != 'nan' and len(destinatario_tel) >= 10
            )
            wa_url = (
                f"https://web.whatsapp.com/send?phone=+{cc}{destinatario_tel}&text={quote(mensaje)}"
                if tel_valido
                else ''
            )

            items.append({
                'index': i,
                'row_num': row.get('row_num', ''),
                'fecha': row.get('fecha_iso', ''),
                'fecha_raw': row.get('fecha_raw', ''),
                'fecha_formato': fecha_nueva,
                'sala': sala,
                'tipo': tipo_asignacion,
                'asignacion': asignacion_col,
                'titulo': titulo_programa,
                'nombre_asignado': nombre,
                'nombre_original': nombre_orig,
                'es_titular': es_titular,
                'presento': presento,
                'quien_cubre': quien_cubre,
                'quien_cubre_original': quien_cubre_orig,
                'destinatario_nombre': destinatario_nombre,
                'destinatario_genero': destinatario_genero,
                'destinatario_tel': destinatario_tel,
                'tel_valido': tel_valido,
                'es_sustituto': es_sustituto,
                'sin_reemplazo': sin_reemplazo,
                'enlace': enlace,
                'mensaje': mensaje,
                'wa_url': wa_url,
            })

        return {
            'items': items,
            'match_logs': match_logs,
            'rango': {'inicio': start_date, 'fin': end_date},
            'superintendente': superintendente,
            'total': len(items),
        }

    def preview_single_assignment(
        self,
        *,
        fecha_raw: str = '',
        row_num: Optional[int | str] = None,
        nombre: str = '',
        sala: str = '',
        es_titular: str = '',
        asignacion: str = '',
        sup_nombre: Optional[str] = None,
        sup_tel: Optional[str] = None,
    ) -> dict:
        """Genera la vista previa de WhatsApp para un registro específico de asignación."""
        fecha_iso = parse_date_iso(fecha_raw)
        if not fecha_iso:
            raise AgendaValidationError("La asignación no tiene una fecha válida para generar el mensaje.")

        processed = self.process_assignments(
            start_date=fecha_iso,
            end_date=fecha_iso,
            sup_nombre=sup_nombre,
            sup_tel=sup_tel,
        )
        items = processed.get('items') or []
        matched_item = None

        if row_num is not None and str(row_num).strip():
            matched_item = next(
                (it for it in items if str(it.get('row_num', '')).strip() == str(row_num).strip()),
                None,
            )

        if matched_item is None:
            req_nombre = strip_accents_lower(nombre)
            req_sala = strip_accents_lower(sala)
            req_tit = strip_accents_lower(es_titular)
            req_asig = strip_accents_lower(asignacion)
            for it in items:
                it_nom = strip_accents_lower(it.get('nombre_original') or it.get('nombre_asignado', ''))
                if req_nombre and it_nom != req_nombre:
                    continue
                if req_sala and strip_accents_lower(it.get('sala', '')) != req_sala:
                    continue
                if req_tit and strip_accents_lower(it.get('es_titular', '')) != req_tit:
                    continue
                if req_asig and strip_accents_lower(it.get('asignacion', '')) != req_asig:
                    continue
                matched_item = it
                break

        if matched_item is None:
            raise AgendaValidationError("No se encontró la asignación para generar el mensaje de WhatsApp.")
        return matched_item

    def send_automated(
        self,
        msg: str,
        phone: str,
        waiting_time: int = 18,
        tab_close: bool = True,
        close_time: int = 3,
    ) -> bool:
        """Abre WhatsApp Web y presiona el botón verde de enviar automáticamente."""
        cc = self.config.whatsapp_country_code
        clean_phone = ''.join(filter(str.isdigit, str(phone)))
        if not clean_phone.startswith(cc):
            clean_phone = f"{cc}{clean_phone}"

        url = f"https://web.whatsapp.com/send?phone={clean_phone}&text={quote(msg)}"
        webbrowser.open(url)
        time.sleep(waiting_time)

        sent = False
        try:
            screenshot = pyautogui.screenshot()
            arr = np.array(screenshot.convert('RGB'))
            h, w, _ = arr.shape
            start_x = int(w * 0.70)
            start_y = int(h * 0.82)
            chat_bottom_right = arr[start_y:, start_x:, :]

            mask = (
                (chat_bottom_right[:, :, 0] < 80) &
                (chat_bottom_right[:, :, 1] > 130) &
                (chat_bottom_right[:, :, 2] < 150) &
                (chat_bottom_right[:, :, 1] > chat_bottom_right[:, :, 0] + 50)
            )
            y_indices, x_indices = np.where(mask)
            if len(x_indices) > 30:
                btn_x = start_x + int(np.median(x_indices))
                btn_y = start_y + int(np.median(y_indices))
                pyautogui.click(btn_x, btn_y)
                sent = True
        except Exception as exc:
            print(f"Error en detección visual: {exc}")

        if not sent:
            screen_w, screen_h = pyautogui.size()
            pyautogui.click(int(screen_w * 0.70), int(screen_h * 0.95))
            time.sleep(0.5)
            pyautogui.press('enter')

        time.sleep(close_time)
        if tab_close:
            pyautogui.hotkey('ctrl', 'w')
        return True
