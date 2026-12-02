import base64
import io
import json
import locale
import os
import re
import time
from calendar import WEDNESDAY
from datetime import date, timedelta
from urllib.parse import quote
import webbrowser
import numpy as np
import pandas as pd
import pyautogui
import requests
from flask import Flask, jsonify, render_template, request, send_file

import agenda_service
import assignments_service
from agenda_service import (
    AgendaValidationError,
    MissingWriteCredentialsError,
    clean_text,
)

# Establecer configuración regional en español
try:
    locale.setlocale(locale.LC_TIME, 'es_ES.UTF-8')
except Exception:
    try:
        locale.setlocale(locale.LC_TIME, 'Spanish_Spain.1252')
    except Exception:
        pass

app = Flask(__name__)

# Configuración predeterminada de Google Sheets
SHEET_ID_DEFAULT = "1LN7rjZMv2a0Tm6K-71m18TpHAWctkOe3pkN7oGW7L2E"
SHEET_NAME_ASIGNACIONES = "Asignaciones"
SHEET_NAME_AGENDA = "todos"

SUPERINTENDENTE_DEFAULT = {
    'nombre': 'Diego Francisco',
    'telefono': '2227167508'
}

CUSTOM_ALIASES = {
    'maritza de mtz': 'Maritza Camacho Lopez',
    'maritza de martinez': 'Maritza Camacho Lopez',
    'janahi de jesus': 'Jahaziel Janai González Flores',
    'janai de jesus': 'Jahaziel Janai González Flores',
}


# ==================== Normalización y Emparejamiento Inteligente ====================
def find_best_match(query: str, official_list: list, threshold: float = 0.65):
    """Encuentra el nombre oficial más cercano para un nombre dado."""
    from difflib import SequenceMatcher
    if not query or pd.isna(query):
        return query, 1.0, "vacio"
    q_str = str(query).strip()
    if not q_str:
        return q_str, 1.0, "vacio"
    if q_str in official_list:
        return q_str, 1.0, "exacto"

    cleaned_q = clean_text(q_str)
    if cleaned_q in CUSTOM_ALIASES:
        return CUSTOM_ALIASES[cleaned_q], 1.0, "alias"

    q_tokens = cleaned_q.split()
    best_candidate = None
    best_score = 0.0

    for official in official_list:
        cleaned_off = clean_text(official)
        off_tokens = cleaned_off.split()

        token_match_scores = []
        for qt in q_tokens:
            best_token_score = 0.0
            for ot in off_tokens:
                if ot == qt or (len(qt) >= 3 and ot.startswith(qt)):
                    score = 1.0
                else:
                    sim = SequenceMatcher(None, qt, ot).ratio()
                    score = sim if sim >= 0.8 else 0.0
                if score > best_token_score:
                    best_token_score = score
            token_match_scores.append(best_token_score)

        token_score = sum(token_match_scores) / len(token_match_scores) if token_match_scores else 0.0
        overall_sim = SequenceMatcher(None, cleaned_q, cleaned_off).ratio()
        contain_score = 1.0 if cleaned_q in cleaned_off else 0.0

        total_score = (token_score * 0.6) + (overall_sim * 0.25) + (contain_score * 0.15)
        if token_score >= 0.95:
            total_score += 0.15

        if total_score > best_score:
            best_score = total_score
            best_candidate = official

    if best_score >= threshold and best_candidate:
        return best_candidate, round(best_score, 2), "fuzzy"
    return q_str, round(best_score, 2), "no_encontrado"


# ==================== Procesamiento de Datos y Generación de Mensajes ====================
def get_default_dates():
    today = date.today()
    offset = (today.weekday() - WEDNESDAY) % 7
    closest_wed = today + timedelta(days=offset)
    last_wed = closest_wed + timedelta(days=14)
    return closest_wed.strftime('%Y-%m-%d'), last_wed.strftime('%Y-%m-%d')


def process_assignments(sheet_id=SHEET_ID_DEFAULT, start_date=None, end_date=None, sup_nombre=None, sup_tel=None):
    if not start_date or not end_date:
        start_date, end_date = get_default_dates()

    superintendente = {
        'nombre': sup_nombre or SUPERINTENDENTE_DEFAULT['nombre'],
        'telefono': sup_tel or SUPERINTENDENTE_DEFAULT['telefono']
    }

    df_asignaciones = assignments_service.read_assignments_dataframe(sheet_id, SHEET_NAME_ASIGNACIONES).rename(str.lower, axis='columns')
    df_telefonos = agenda_service.read_agenda_dataframe(sheet_id, SHEET_NAME_AGENDA).rename(str.lower, axis='columns')

    # Eliminar unnamed
    df_asignaciones.drop(columns=[col for col in df_asignaciones.columns if 'unnamed' in col], inplace=True, errors='ignore')
    df_telefonos.drop(columns=[col for col in df_telefonos.columns if 'unnamed' in col], inplace=True, errors='ignore')

    # Tipos string seguros
    df_asignaciones['nombre'] = df_asignaciones['nombre'].fillna('').astype(str).str.strip()
    if '¿quién cubre?' in df_asignaciones.columns:
        df_asignaciones['¿quién cubre?'] = df_asignaciones['¿quién cubre?'].fillna('').astype(str).str.strip()
    else:
        df_asignaciones['¿quién cubre?'] = ''

    df_telefonos['nombre'] = df_telefonos['nombre'].fillna('').astype(str).str.strip()
    official_names = [n for n in df_telefonos['nombre'].tolist() if n]

    # Emparejamiento
    match_logs = []

    def match_name(name, context):
        if not name or not str(name).strip():
            return ''
        matched, score, match_type = find_best_match(name, official_names)
        if matched != name:
            match_logs.append({
                'context': context,
                'original': name,
                'matched': matched,
                'score': score,
                'type': match_type
            })
        elif name not in official_names:
            match_logs.append({
                'context': context,
                'original': name,
                'matched': name,
                'score': score,
                'type': 'alerta'
            })
        return matched

    df_asignaciones['nombre_original'] = df_asignaciones['nombre']
    df_asignaciones['nombre'] = df_asignaciones['nombre'].apply(lambda x: match_name(x, "Asignado"))
    df_asignaciones['quien_cubre_original'] = df_asignaciones['¿quién cubre?']
    df_asignaciones['¿quién cubre?'] = df_asignaciones['¿quién cubre?'].apply(lambda x: match_name(x, "¿Quién cubre?"))

    # Merges
    df_asignaciones["fecha"] = pd.to_datetime(df_asignaciones["fecha"])
    df_telefonos["telefono"] = df_telefonos["telefono"].astype('object')

    df_compilado = pd.merge(df_asignaciones, df_telefonos, on='nombre', how='left')
    df_compilado['telefono'] = df_compilado['telefono'].apply(lambda x: str(x).replace('.0', ''))

    # Filtrar fechas
    dt_start = pd.to_datetime(start_date)
    dt_end = pd.to_datetime(end_date)
    df_to_send = df_compilado[(df_compilado['fecha'] >= dt_start) & (df_compilado['fecha'] <= dt_end)].copy()

    df_to_send['fecha_nueva'] = df_to_send['fecha'].dt.strftime('%d de %B %Y')
    df_to_send['fecha_iso'] = df_to_send['fecha'].dt.strftime('%Y-%m-%d')

    df_to_send['¿quién cubre?'] = df_to_send['¿quién cubre?'].fillna('').astype(str).str.strip()
    df_telefonos_cubre = df_telefonos[['nombre', 'género', 'telefono']].copy()
    df_telefonos_cubre['nombre'] = df_telefonos_cubre['nombre'].fillna('').astype(str).str.strip()

    df_to_send = pd.merge(
        left=df_to_send,
        right=df_telefonos_cubre,
        how='left',
        left_on='¿quién cubre?',
        right_on='nombre'
    )
    df_to_send.drop(labels=['nombre_y', 'id_todos', 'estatus'], axis='columns', inplace=True, errors='ignore')
    df_to_send.rename(columns={
        'nombre_x': 'nombre',
        'género_y': 'género_quien_cubre',
        'género_x': 'género_del_asignado',
        'telefono_x': 'telefono',
        'telefono_y': 'telefono_quien_cubre'
    }, inplace=True)
    df_to_send['telefono_quien_cubre'] = df_to_send['telefono_quien_cubre'].apply(lambda x: str(x).replace('.0', ''))
    df_to_send = df_to_send.astype(object).fillna('')

    records = df_to_send.to_dict('records')
    items = []

    for i, row in enumerate(records):
        fecha_nueva = row.get('fecha_nueva', '')
        nombre = row.get('nombre', '')
        nombre_orig = row.get('nombre_original', nombre)
        es_titular = row.get('es titular', '')
        presento = row.get('presentó', '')
        sala = row.get('sala', '')
        tel = row.get('telefono', '')
        genero = row.get('género_del_asignado', '')
        tituloPrograma = row.get('titulo en el programa', '')
        quien_cubre = row.get('¿quién cubre?', '')
        quien_cubre_orig = row.get('quien_cubre_original', quien_cubre)
        tel_quien_cubre = row.get('telefono_quien_cubre', '')
        genero_quien_cubre = row.get('género_quien_cubre', '')
        enlace = row.get('enlace', '')

        titulo_lower = tituloPrograma.lower()
        destinatario_nombre = nombre
        destinatario_tel = tel
        destinatario_genero = genero
        es_sustituto = False

        # Caso 1: Asignaciones individuales
        if 'lectura' in titulo_lower or 'discurso' in titulo_lower:
            tipo_asignacion = 'Individual'
            if presento == 'No':
                destinatario_tel = tel_quien_cubre
                destinatario_nombre = quien_cubre
                destinatario_genero = genero_quien_cubre
                es_sustituto = True
                mensaje = (
                    f"*Asunto: Recordatorio para cubrir asignación el {fecha_nueva}.* \n\n"
                    f"Hola {genero_quien_cubre} {quien_cubre}. \n\n"
                    f"El motivo de este mensaje es hacerle un recordatorio de su disponibilidad para cubrir a {nombre} al presentar en la *{sala}* la siguiente asignación:\n\n"
                    f"*{tituloPrograma}* \n*Fecha:* {fecha_nueva}\n*Enlace a la asignación:*{enlace} \n\n"
                    f"En caso de no poder presentar esta asignación, favor de avisarle al hermano {superintendente['nombre']} al  {superintendente['telefono']} para poder buscar el reemplazo correspondiente. \n\n"
                    f"Muchas gracias y que Jehová le bendiga. "
                )
            else:
                mensaje = (
                    f"*Asunto: Recordatorio para presentar asignación el {fecha_nueva}.* \n\n"
                    f"Hola {genero} {nombre}. \n\n"
                    f"El motivo de este mensaje es hacerle un recordatorio para presentar en la *{sala}* la siguiente asignación:\n\n"
                    f"*{tituloPrograma}* \n*Fecha:* {fecha_nueva}\n*Enlace a la asignación:*{enlace} \n\n"
                    f"En caso de no poder presentar esta asignación, favor de avisarle al hermano {superintendente['nombre']} al  {superintendente['telefono']} para poder buscar el reemplazo correspondiente. \n\n"
                    f"Muchas gracias y que Jehová le bendiga. "
                )
        # Caso 2: Pareja
        else:
            tipo_asignacion = 'Pareja'
            if es_titular == 'Sí':
                partner = records[i] if i == len(records) - 1 else records[i + 1]

                if presento == 'No':
                    destinatario_tel = tel_quien_cubre
                    destinatario_nombre = quien_cubre
                    destinatario_genero = genero_quien_cubre
                    es_sustituto = True
                    rowPartner = partner.get('¿quién cubre?', '')
                    rowPartnerTel = partner.get('telefono_quien_cubre', '')
                    mensaje = (
                        f"*Asunto: Recordatorio para cubrir asignación el {fecha_nueva}.* \n\n"
                        f"Hola {genero_quien_cubre} {quien_cubre}. \n\n "
                        f"El motivo de este mensaje es hacerle un recordatorio de su disponibilidad para cubrir a {nombre} en la *{sala}* para presentar la siguiente asignación: \n\n"
                        f"*{tituloPrograma}* \n*Fecha:* {fecha_nueva} \n*Ayudante:* {rowPartner}.\n*Enlace a la asignación:*{enlace}\n"
                        f"Puede contactar a {rowPartner} en el siguiente *número:* {rowPartnerTel}. \n\n"
                        f"En caso de no poder presentar esta asignación, favor de avisarle al hermano {superintendente['nombre']} al  {superintendente['telefono']}. \n\n"
                        f"Muchas gracias por su apoyo al cubrir la asignación y que Jehová le bendiga. "
                    )
                else:
                    if partner.get('presentó') == 'No':
                        rowPartner = partner.get('¿quién cubre?', '')
                        rowPartnerTel = partner.get('telefono_quien_cubre', '')
                    else:
                        rowPartner = partner.get('nombre', '')
                        rowPartnerTel = partner.get('telefono', '')

                    mensaje = (
                        f"*Asunto: Recordatorio para presentar asignación el {fecha_nueva}.* \n\n"
                        f"Hola {genero} {nombre}. \n\n"
                        f"El motivo de este mensaje es hacerle un recordatorio para presentar en la *{sala}* la siguiente asignación: \n\n"
                        f"*{tituloPrograma}* \n*Fecha:* {fecha_nueva} \n*Ayudante:* {rowPartner}.\n*Enlace a la asignación:*{enlace} \n"
                        f"Puede contactar a {rowPartner} en el siguiente *número:* {rowPartnerTel}. \n\n"
                        f"En caso de no poder presentar esta asignación, favor de avisarle al hermano {superintendente['nombre']} al  {superintendente['telefono']} y a {rowPartner} con antelación _ya que dicho ayudante tendría que presentar la asignación por usted_. \n\n"
                        f"Muchas gracias por su apoyo al presentar la asignación y que Jehová le bendiga. "
                    )
            else:
                partner = records[i - 1]

                if presento == 'No' or quien_cubre != '':
                    destinatario_tel = tel_quien_cubre
                    destinatario_nombre = quien_cubre
                    destinatario_genero = genero_quien_cubre
                    es_sustituto = True
                    rowPartner = partner.get('¿quién cubre?', '')
                    rowPartnerTel = partner.get('telefono_quien_cubre', '')
                    mensaje = (
                        f"*Asunto: Recordatorio para cubrir asignación el {fecha_nueva}.* \n\n"
                        f"Hola {genero_quien_cubre} {quien_cubre}. \n\n"
                        f"El motivo de este mensaje es hacerle un recordatorio de su disponibilidad para cubrir como *AYUDANTE de {rowPartner}* para presentar la asignación: \n\n"
                        f"*{tituloPrograma}* \n*Sala:* {sala}\n*Fecha:* {fecha_nueva}\n*Enlace a la asignación:*{enlace}\n\n"
                        f"Puede contactar a {rowPartner} en el siguiente *número:* {rowPartnerTel}. \n\n"
                        f"En caso de no poder presentar esta asignación, favor de avisarle al hermano {superintendente['nombre']} al  {superintendente['telefono']}. \n\n"
                        f"Muchas gracias por su apoyo al cubrir la asignación y que Jehová le bendiga. "
                    )
                else:
                    rowPartner = partner.get('nombre', '')
                    rowPartnerTel = partner.get('telefono', '')
                    mensaje = (
                        f"*Asunto: Recordatorio para presentar asignación el {fecha_nueva}.* \n\n"
                        f"Hola {genero} {nombre}. \n\n"
                        f"El motivo de este mensaje es hacerle un recordatorio de que se le ha asignado como *AYUDANTE de {rowPartner}* para presentar la asignación: \n\n"
                        f"*{tituloPrograma}* \n*Sala:* {sala}\n*Fecha:* {fecha_nueva}\n"
                        f"Puede contactar a {rowPartner} en el siguiente *número:* {rowPartnerTel}.\n*Enlace a la asignación:*{enlace} \n\n"
                        f"En caso de no poder presentar esta asignación, favor de avisarle al hermano {superintendente['nombre']} al  {superintendente['telefono']} y a {rowPartner} con antelación para buscar el reemplazo correspondiente. \n\n"
                        f"Muchas gracias por su apoyo al presentar la asignación y que Jehová le bendiga. "
                    )

        destinatario_tel = str(destinatario_tel).strip()
        tel_valido = bool(destinatario_tel and destinatario_tel != 'nan' and len(destinatario_tel) >= 10)
        wa_url = f"https://web.whatsapp.com/send?phone=+52{destinatario_tel}&text={quote(mensaje)}" if tel_valido else ""

        items.append({
            'index': i,
            'fecha': row.get('fecha_iso', ''),
            'fecha_formato': fecha_nueva,
            'sala': sala,
            'tipo': tipo_asignacion,
            'titulo': tituloPrograma,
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
            'enlace': enlace,
            'mensaje': mensaje,
            'wa_url': wa_url
        })

    return {
        'items': items,
        'match_logs': match_logs,
        'rango': {'inicio': start_date, 'fin': end_date},
        'superintendente': superintendente,
        'total': len(items)
    }


# ==================== Módulo de Ingestión de Tableros (PDF / Imagen) ====================
def parse_date_to_mmddyyyy(date_str: str) -> str:
    """Convierte texto como '16-Septiembre-2026' o '16/09/2026' a formato mm/dd/yyyy ('09/16/2026')."""
    if not date_str:
        return date.today().strftime('%m/%d/%Y')

    meses = {
        'enero': '01', 'febrero': '02', 'marzo': '03', 'abril': '04', 'mayo': '05', 'junio': '06',
        'julio': '07', 'agosto': '08', 'septiembre': '09', 'octubre': '10', 'noviembre': '11', 'diciembre': '12'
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


def extract_board_from_file(file_bytes: bytes, mime_type: str, sheet_id=SHEET_ID_DEFAULT):
    """
    Usa la API de visión multimodal de Gemini para extraer la fecha y asignaciones
    de un PDF o foto de tablero, empareja con la hoja 'todos' y genera las filas de Google Sheets.
    """
    api_key = os.environ.get('GEMINI_API_KEY')
    if not api_key and os.path.exists('config.json'):
        try:
            with open('config.json', 'r', encoding='utf-8') as f:
                api_key = json.load(f).get('GEMINI_API_KEY')
        except Exception:
            pass
    if not api_key:
        raise ValueError("No se encontró la clave GEMINI_API_KEY. Agrégala en el archivo config.json o como variable de entorno.")

    b64_data = base64.b64encode(file_bytes).decode('utf-8')

    prompt = (
        "Eres un extractor experto de asignaciones para la reunión Vida y Ministerio de los Testigos de Jehová.\n"
        "Analiza este documento (foto o PDF del programa semanal) y extrae:\n"
        "1. La fecha de la reunión (ejemplo: '16-Septiembre-2026').\n"
        "2. La asignación de 'Lectura de la Biblia' y todas las asignaciones de la sección 'SEAMOS MEJORES MAESTROS' "
        "(ejemplos: 'Empiece conversaciones', 'Haga revisitas', 'Haga discípulos', 'Primera conversación', "
        "'Segunda conversación', 'Tercera conversación', 'Curso bíblico', 'Escenificación').\n"
        "Ignora cualquier otra sección (canciones, presidente, oraciones, tesoros perlas, nuestra vida cristiana).\n\n"
        "Para cada asignación, extrae:\n"
        "- numero: el número de asignación (ej. 3, 4, 5, 6, 7).\n"
        "- titulo: el número de asignación concatenado con el nombre de la asignación (ej. '3 Lectura de la Biblia', '4 Empiece conversaciones', '5 Empiece conversaciones', '6 Haga revisitas', '7 Haga discípulos').\n"
        "- sala_auxiliar (columna izquierda o Sala Auxiliar):\n"
        "    - estudiante: nombre que aparece antes del '/' o el único asignado.\n"
        "    - ayudante: nombre que aparece después del '/', o null si no hay.\n"
        "- auditorio_principal (columna derecha o Auditorio Principal):\n"
        "    - estudiante: nombre que aparece antes del '/' o el único asignado.\n"
        "    - ayudante: nombre que aparece después del '/', o null si no hay.\n\n"
        "Responde ÚNICAMENTE un JSON válido con esta estructura:\n"
        "{\n"
        "  \"fecha\": \"16-Septiembre-2026\",\n"
        "  \"asignaciones\": [\n"
        "    {\n"
        "      \"numero\": 3,\n"
        "      \"titulo\": \"3 Lectura de la Biblia\",\n"
        "      \"sala_auxiliar\": {\"estudiante\": \"Alberto Vicente\", \"ayudante\": null},\n"
        "      \"auditorio_principal\": {\"estudiante\": \"Matias de Jesus\", \"ayudante\": null}\n"
        "    }\n"
        "  ]\n"
        "}"
    )

    models = ['gemini-3.5-flash-lite', 'gemini-flash-latest', 'gemini-2.5-flash']

    last_error = None
    extracted_json = None

    for attempt in range(3):
        for model_name in models:
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{model_name}:generateContent?key={api_key}"
            payload = {
                'contents': [{
                    'parts': [
                        {'text': prompt},
                        {'inline_data': {'mime_type': mime_type, 'data': b64_data}}
                    ]
                }],
                'generationConfig': {'response_mime_type': 'application/json'}
            }
            try:
                res = requests.post(url, json=payload, timeout=40)
                if res.status_code == 200:
                    content = res.json()['candidates'][0]['content']['parts'][0]['text']
                    extracted_json = json.loads(content)
                    break
                elif res.status_code in (503, 429):
                    last_error = f"{model_name} ({res.status_code}): alta demanda temporal, reintentando..."
                    time.sleep(2)
                else:
                    last_error = f"{model_name} ({res.status_code}): {res.text}"
            except Exception as e:
                last_error = f"{model_name}: {str(e)}"
                time.sleep(1)
        if extracted_json:
            break

    if not extracted_json:
        raise ValueError(f"Error de la API de Visión: {last_error}")

    fecha_cruda = extracted_json.get('fecha', '')
    fecha_formateada = parse_date_to_mmddyyyy(fecha_cruda)

    # Descargar lista oficial de 'todos' de Google Sheets
    df_tel = agenda_service.read_agenda_dataframe(sheet_id, SHEET_NAME_AGENDA).rename(str.lower, axis='columns')
    official_names = [n for n in df_tel['nombre'].dropna().tolist() if n]

    rows = []
    audit_logs = []

    valid_keywords = [
        'lectura', 'empiece conversaciones', 'haga revisitas', 'primera conversacion',
        'primera conversación', 'segunda conversacion', 'segunda conversación',
        'tercera conversacion', 'tercera conversación', 'curso biblico', 'curso bíblico',
        'escenificacion', 'escenificación', 'haga discipulos', 'haga discípulos', 'discurso'
    ]

    for asig in extracted_json.get('asignaciones', []):
        tit = str(asig.get('titulo', '')).strip()
        tit_lower = tit.lower()

        # Filtrar únicamente asignaciones válidas (Lectura y las de Seamos mejores maestros)
        if not any(kw in tit_lower for kw in valid_keywords):
            continue

        # Extraer número de asignación (de 'numero' o del inicio de 'titulo')
        num = asig.get('numero')
        if num is not None and str(num).strip():
            num_str = str(num).strip().rstrip('.')
        else:
            m = re.match(r'^\s*(\d+)', tit)
            num_str = m.group(1) if m else ''

        # Nombre canónico base de la asignación
        if 'lectura' in tit_lower:
            base_nombre = 'Lectura de la Biblia'
        elif 'empiece' in tit_lower:
            base_nombre = 'Empiece conversaciones'
        elif 'revisitas' in tit_lower:
            base_nombre = 'Haga revisitas'
        elif 'discípulos' in tit_lower or 'discipulos' in tit_lower:
            base_nombre = 'Haga discípulos'
        elif 'primera conversaci' in tit_lower:
            base_nombre = 'Primera conversación'
        elif 'segunda conversaci' in tit_lower:
            base_nombre = 'Segunda conversación'
        elif 'tercera conversaci' in tit_lower:
            base_nombre = 'Tercera conversación'
        elif 'curso' in tit_lower:
            base_nombre = 'Curso bíblico'
        elif 'escenificación' in tit_lower or 'escenificacion' in tit_lower:
            base_nombre = 'Escenificación'
        elif 'discurso' in tit_lower:
            base_nombre = 'Discurso'
        else:
            base_nombre = tit.split('.')[1].split('(')[0].strip() if '.' in tit else tit

        # Concatenar "numero de asignacion" + "Nombre de asignacion" (ej. "4 Empiece conversaciones")
        if num_str:
            asig_nombre = f"{num_str} {base_nombre}"
        else:
            asig_nombre = base_nombre

        # Procesar ambas salas: Auditorio Principal primero, luego Sala Auxiliar
        for sala_key, sala_nombre in [('auditorio_principal', 'Sala Principal'), ('sala_auxiliar', 'Segunda Sala')]:
            info = asig.get(sala_key)
            if not info:
                continue

            estudiante = info.get('estudiante')
            ayudante = info.get('ayudante')

            if estudiante and str(estudiante).strip():
                est_clean = str(estudiante).strip()
                matched_est, score_est, type_est = find_best_match(est_clean, official_names)
                if matched_est != est_clean or type_est == 'no_encontrado':
                    audit_logs.append({'original': est_clean, 'matched': matched_est, 'score': score_est, 'type': type_est})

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
                    'Enlace': ''
                })

            if ayudante and str(ayudante).strip():
                ayu_clean = str(ayudante).strip()
                matched_ayu, score_ayu, type_ayu = find_best_match(ayu_clean, official_names)
                if matched_ayu != ayu_clean or type_ayu == 'no_encontrado':
                    audit_logs.append({'original': ayu_clean, 'matched': matched_ayu, 'score': score_ayu, 'type': type_ayu})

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
                    'Enlace': ''
                })

    # Generar texto TSV listo para pegar directo en Google Sheets (Ctrl+V en celda A2)
    tsv_lines = []
    for r in rows:
        tsv_lines.append("\t".join([
            r['Fecha'],
            r['Asignación'],
            r['Nombre'],
            r['Presentó'],
            r['Es titular'],
            r['Sala'],
            r['Comentarios'],
            r['Titulo en el Programa'],
            r['¿Quién cubre?'],
            r['Enlace']
        ]))
    tsv_text = "\n".join(tsv_lines)

    return {
        'fecha_cruda': fecha_cruda,
        'fecha_formateada': fecha_formateada,
        'rows': rows,
        'tsv': tsv_text,
        'audit_logs': audit_logs,
        'official_names': sorted(list(set(official_names))),
        'total': len(rows)
    }


# ==================== Envío Automatizado ====================
def send_whatsapp_automated(msg: str, phone: str, waiting_time: int = 18, tab_close: bool = True, close_time: int = 3):
    """Abre WhatsApp Web y localiza el botón verde de enviar en la esquina inferior derecha."""
    clean_phone = ''.join(filter(str.isdigit, str(phone)))
    if len(clean_phone) == 10:
        clean_phone = "52" + clean_phone
    elif len(clean_phone) == 12 and clean_phone.startswith("52"):
        pass
    else:
        clean_phone = "52" + clean_phone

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
    except Exception as e:
        print(f"Error en detección visual: {e}")

    if not sent:
        screen_w, screen_h = pyautogui.size()
        pyautogui.click(int(screen_w * 0.70), int(screen_h * 0.95))
        time.sleep(0.5)
        pyautogui.press("enter")
        sent = True

    time.sleep(close_time)
    if tab_close:
        pyautogui.hotkey("ctrl", "w")

    return True


# ==================== Rutas Web ====================
@app.route('/')
def index():
    default_start, default_end = get_default_dates()
    return render_template('index.html',
                           default_start=default_start,
                           default_end=default_end,
                           default_sheet_id=SHEET_ID_DEFAULT,
                           default_sup=SUPERINTENDENTE_DEFAULT)


@app.route('/api/load-assignments', methods=['POST'])
def api_load_assignments():
    try:
        data = request.get_json() or {}
        sheet_id = data.get('sheet_id', SHEET_ID_DEFAULT)
        start_date = data.get('start_date')
        end_date = data.get('end_date')
        sup_nombre = data.get('sup_nombre')
        sup_tel = data.get('sup_tel')

        result = process_assignments(
            sheet_id=sheet_id,
            start_date=start_date,
            end_date=end_date,
            sup_nombre=sup_nombre,
            sup_tel=sup_tel
        )
        return jsonify({'success': True, 'data': result})
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)}), 500


@app.route('/api/extract-board', methods=['POST'])
def api_extract_board():
    try:
        if 'file' not in request.files:
            return jsonify({'success': False, 'error': 'No se adjuntó ningún archivo'}), 400

        file = request.files['file']
        sheet_id = request.form.get('sheet_id', SHEET_ID_DEFAULT)

        if not file.filename:
            return jsonify({'success': False, 'error': 'Archivo no seleccionado'}), 400

        file_bytes = file.read()
        mime_type = file.mimetype or 'image/png'

        # Ajuste de mime types comunes
        fn_lower = file.filename.lower()
        if fn_lower.endswith('.pdf'):
            mime_type = 'application/pdf'
        elif fn_lower.endswith('.jpg') or fn_lower.endswith('.jpeg'):
            mime_type = 'image/jpeg'
        elif fn_lower.endswith('.png'):
            mime_type = 'image/png'
        elif fn_lower.endswith('.webp'):
            mime_type = 'image/webp'

        result = extract_board_from_file(file_bytes=file_bytes, mime_type=mime_type, sheet_id=sheet_id)
        return jsonify({'success': True, 'data': result})
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)}), 500


@app.route('/api/official-names')
def api_official_names():
    """Retorna la lista de hermanos oficiales registrados en la pestaña 'todos'."""
    try:
        sheet_id = request.args.get('sheet_id', SHEET_ID_DEFAULT)
        df_tel = agenda_service.read_agenda_dataframe(sheet_id, SHEET_NAME_AGENDA).rename(str.lower, axis='columns')
        names = sorted(
            list(set([str(n).strip() for n in df_tel['nombre'].dropna().tolist() if str(n).strip()])),
            key=agenda_service.strip_accents_lower,
        )
        return jsonify({'success': True, 'names': names})
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)}), 500


# ==================== Rutas CRUD y Carga de Agenda ('todos') ====================
def _handle_agenda_error(exc: Exception):
    """Formatea respuestas de error consistentes para los endpoints de la agenda."""
    msg = str(exc).strip() or repr(exc)
    if isinstance(exc, MissingWriteCredentialsError):
        return jsonify({'success': False, 'code': 'NO_WRITE_CREDENTIALS', 'error': msg}), 400
    if isinstance(exc, AgendaValidationError):
        return jsonify({'success': False, 'code': 'VALIDATION_ERROR', 'error': msg}), 400
    return jsonify({'success': False, 'error': msg}), 500


@app.route('/api/agenda', methods=['GET'])
def api_agenda_list():
    """Lista los publicadores de la hoja 'todos' junto con estadísticas y estado de escritura."""
    try:
        sheet_id = request.args.get('sheet_id', SHEET_ID_DEFAULT).strip() or SHEET_ID_DEFAULT
        active_only = str(request.args.get('active_only', 'false')).lower() == 'true'
        records = agenda_service.read_agenda_records(sheet_id, SHEET_NAME_AGENDA)
        records.sort(key=lambda r: agenda_service.strip_accents_lower(r.get('nombre', '')))
        active_count = sum(1 for r in records if str(r.get('estatus', '1')) == '1')
        inactive_count = len(records) - active_count
        if active_only:
            records = [r for r in records if str(r.get('estatus', '1')) == '1']
        return jsonify({
            'success': True,
            'records': records,
            'total': len(records),
            'active_count': active_count,
            'inactive_count': inactive_count,
            'write_status': agenda_service.get_write_status(),
        })
    except Exception as e:
        return _handle_agenda_error(e)


@app.route('/api/agenda/write-status', methods=['GET'])
def api_agenda_write_status():
    """Informa el estado de credenciales de escritura y devuelve la plantilla de Apps Script."""
    return jsonify({
        'success': True,
        'write_status': agenda_service.get_write_status(),
        'apps_script_template': agenda_service.APPS_SCRIPT_TEMPLATE,
    })


@app.route('/api/agenda/config-apps-script', methods=['POST'])
def api_agenda_config_apps_script():
    """Guarda la URL del Web App de Google Apps Script en config.json."""
    try:
        data = request.get_json() or {}
        url = str(data.get('url', '')).strip()
        if url and not (url.startswith('https://script.google.com/') or url.startswith('https://')):
            return jsonify({'success': False, 'error': 'La URL debe comenzar con https://'}), 400
        agenda_service.save_config_updates({'GOOGLE_APPS_SCRIPT_URL': url})
        return jsonify({'success': True, 'write_status': agenda_service.get_write_status()})
    except Exception as e:
        return _handle_agenda_error(e)


@app.route('/api/agenda/template', methods=['GET'])
def api_agenda_template():
    """Descarga una plantilla de ejemplo (.xlsx o .csv) con las columnas permitidas."""
    fmt = (request.args.get('format') or 'xlsx').lower().strip()
    sample_df = pd.DataFrame([
        {'nombre': 'Juan Perez Lopez', 'telefono': '2221234567', 'genero': 'Hno.'},
        {'nombre': 'Maria Garcia Hernandez', 'telefono': '2229876543', 'genero': 'Hna.'},
    ])
    if fmt == 'csv':
        buf = io.BytesIO(sample_df.to_csv(index=False).encode('utf-8-sig'))
        return send_file(
            buf,
            mimetype='text/csv; charset=utf-8',
            as_attachment=True,
            download_name='plantilla_agenda_todos.csv',
        )
    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine='openpyxl') as writer:
        sample_df.to_excel(writer, sheet_name=SHEET_NAME_AGENDA, index=False)
    buf.seek(0)
    return send_file(
        buf,
        mimetype='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
        as_attachment=True,
        download_name='plantilla_agenda_todos.xlsx',
    )


@app.route('/api/agenda/upload/analyze', methods=['POST'])
def api_agenda_upload_analyze():
    """
    Analiza un archivo Excel (.xlsx, .xls, .xlsm, .xlsb, .ods, etc.) o .csv para la hoja 'todos'.
    Detecta si ya hay datos (para preguntar overwrite vs append) y nombres similares.
    """
    try:
        if 'file' not in request.files:
            return jsonify({'success': False, 'error': 'No se adjuntó ningún archivo.'}), 400
        file = request.files['file']
        sheet_id = (request.form.get('sheet_id') or SHEET_ID_DEFAULT).strip()
        mode = (request.form.get('mode') or '').strip()
        auto_commit = str(request.form.get('auto_commit', 'false')).lower() == 'true'

        analysis = agenda_service.analyze_agenda_upload(
            file_bytes=file.read(),
            filename=file.filename or '',
            sheet_id=sheet_id,
            mode=mode,
        )

        if analysis['step'] == 'ready' and auto_commit:
            commit_res = agenda_service.commit_agenda_upload(
                sheet_id=sheet_id,
                mode=analysis['mode'],
                rows_to_upload=analysis['rows'],
            )
            return jsonify({'success': True, 'step': 'committed', 'data': commit_res})

        return jsonify({'success': True, **analysis})
    except Exception as e:
        return _handle_agenda_error(e)


@app.route('/api/agenda/upload/commit', methods=['POST'])
def api_agenda_upload_commit():
    """Confirma y escribe en la hoja 'todos' las filas aprobadas de una carga masiva."""
    try:
        data = request.get_json() or {}
        sheet_id = (data.get('sheet_id') or SHEET_ID_DEFAULT).strip()
        mode = data.get('mode', 'append')
        rows = data.get('rows') or []
        result = agenda_service.commit_agenda_upload(sheet_id=sheet_id, mode=mode, rows_to_upload=rows)
        return jsonify({'success': True, 'data': result})
    except Exception as e:
        return _handle_agenda_error(e)


@app.route('/api/agenda/publishers', methods=['POST'])
def api_agenda_create_publisher():
    """Da de alta un publicador desde el formulario con detección de nombres similares."""
    try:
        data = request.get_json() or {}
        sheet_id = (data.get('sheet_id') or SHEET_ID_DEFAULT).strip()
        result = agenda_service.create_publisher(
            sheet_id=sheet_id,
            nombre=data.get('nombre', ''),
            telefono=data.get('telefono', ''),
            genero=data.get('genero', data.get('género', '')),
            force=bool(data.get('force', False)),
        )
        return jsonify({'success': True, **result})
    except Exception as e:
        return _handle_agenda_error(e)


@app.route('/api/agenda/publishers/<int:id_todos>', methods=['PUT'])
def api_agenda_update_publisher(id_todos: int):
    """Edita un publicador existente (excepto su ID) con detección de nombres similares."""
    try:
        data = request.get_json() or {}
        sheet_id = (data.get('sheet_id') or SHEET_ID_DEFAULT).strip()
        result = agenda_service.update_publisher(
            sheet_id=sheet_id,
            id_todos=id_todos,
            nombre=data.get('nombre', ''),
            telefono=data.get('telefono', ''),
            genero=data.get('genero', data.get('género', '')),
            estatus=data.get('estatus', '1'),
            force=bool(data.get('force', False)),
        )
        return jsonify({'success': True, **result})
    except Exception as e:
        return _handle_agenda_error(e)


@app.route('/api/agenda/publishers/<int:id_todos>/status', methods=['PATCH'])
def api_agenda_toggle_status(id_todos: int):
    """Desactiva (estatus='0') o activa (estatus='1') un publicador."""
    try:
        data = request.get_json() or {}
        sheet_id = (data.get('sheet_id') or SHEET_ID_DEFAULT).strip()
        estatus = data.get('estatus', '0')
        updated = agenda_service.set_publisher_status(
            sheet_id=sheet_id,
            id_todos=id_todos,
            estatus=estatus,
        )
        return jsonify({'success': True, 'publisher': updated})
    except Exception as e:
        return _handle_agenda_error(e)


@app.route('/api/agenda/publishers/<int:id_todos>', methods=['DELETE'])
def api_agenda_delete_publisher(id_todos: int):
    """Elimina permanentemente un publicador de la hoja 'todos'."""
    try:
        data = request.get_json(silent=True) or {}
        sheet_id = (request.args.get('sheet_id') or data.get('sheet_id') or SHEET_ID_DEFAULT).strip()
        deleted = agenda_service.delete_publisher(sheet_id=sheet_id, id_todos=id_todos)
        return jsonify({'success': True, 'deleted': deleted})
    except Exception as e:
        return _handle_agenda_error(e)


# ==================== Rutas de Asignaciones ('Asignaciones') ====================
@app.route('/api/assignments', methods=['GET'])
def api_assignments_list():
    """Lista las asignaciones cargadas (por defecto de la semana actual)."""
    try:
        sheet_id = (request.args.get('sheet_id') or SHEET_ID_DEFAULT).strip()
        scope = (request.args.get('scope') or 'current_week').strip()
        result = assignments_service.list_assignments_view(
            sheet_id=sheet_id,
            scope=scope,
            sheet_name=SHEET_NAME_ASIGNACIONES,
        )
        return jsonify({'success': True, **result})
    except Exception as e:
        return _handle_agenda_error(e)


@app.route('/api/assignments/individual', methods=['POST'])
def api_assignments_create_individual():
    """Inserta una asignación individual (1 o 2 filas según tenga ayudante) en 'Asignaciones'."""
    try:
        data = request.get_json() or {}
        sheet_id = (data.get('sheet_id') or SHEET_ID_DEFAULT).strip()
        result = assignments_service.create_individual_assignment(
            sheet_id=sheet_id,
            fecha=data.get('fecha', ''),
            asignacion_tipo=data.get('asignacion_tipo', ''),
            numero=data.get('numero', ''),
            sala=data.get('sala', 'Sala Principal'),
            nombre_titular=data.get('nombre_titular', ''),
            tiene_ayudante=bool(data.get('tiene_ayudante', False)),
            nombre_ayudante=data.get('nombre_ayudante', ''),
            comentarios=data.get('comentarios', ''),
            enlace=data.get('enlace', ''),
            titulo_programa=data.get('titulo_programa', ''),
            sheet_name=SHEET_NAME_ASIGNACIONES,
        )
        return jsonify({'success': True, **result})
    except Exception as e:
        return _handle_agenda_error(e)


@app.route('/api/assignments/upload', methods=['POST'])
def api_assignments_upload_board():
    """Sube asignaciones extraídas (PDF/Foto) a la hoja 'Asignaciones' con opción append/overwrite."""
    try:
        data = request.get_json() or {}
        sheet_id = (data.get('sheet_id') or SHEET_ID_DEFAULT).strip()
        rows = data.get('rows') or []
        mode = (data.get('mode') or '').strip()
        result = assignments_service.upload_board_assignments(
            sheet_id=sheet_id,
            rows=rows,
            mode=mode,
            sheet_name=SHEET_NAME_ASIGNACIONES,
        )
        return jsonify({'success': True, **result})
    except Exception as e:
        return _handle_agenda_error(e)


@app.route('/api/send-single', methods=['POST'])
def api_send_single():
    try:
        data = request.get_json() or {}
        msg = data.get('mensaje')
        phone = data.get('telefono')
        waiting_time = int(data.get('waiting_time', 18))
        tab_close = bool(data.get('tab_close', True))

        if not msg or not phone:
            return jsonify({'success': False, 'error': 'Falta el mensaje o el teléfono'}), 400

        send_whatsapp_automated(msg=msg, phone=phone, waiting_time=waiting_time, tab_close=tab_close)
        return jsonify({'success': True, 'message': f'Mensaje enviado con éxito a {phone}'})
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)}), 500


if __name__ == '__main__':
    print("Iniciando servidor web de Asignaciones Vida y Ministerio...")
    print("Abre tu navegador en: http://127.0.0.1:5000")
    app.run(host='127.0.0.1', port=5000, debug=True)
