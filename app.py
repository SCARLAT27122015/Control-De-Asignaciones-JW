import base64
import json
import locale
import os
import re
import time
import unicodedata
from calendar import WEDNESDAY
from datetime import date, timedelta
from urllib.parse import quote
import webbrowser
import numpy as np
import pandas as pd
import pyautogui
import requests
from flask import Flask, jsonify, render_template, request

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
def clean_text(text: str) -> str:
    """Normaliza texto: elimina acentos, signos de puntuación y expande abreviaturas comunes."""
    if not isinstance(text, str):
        return ''
    text = unicodedata.normalize('NFKD', text).encode('ascii', 'ignore').decode('utf-8')
    text = text.lower().strip()
    abbreviations = {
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
    for pattern, repl in abbreviations.items():
        text = re.sub(pattern, repl, text)
    text = re.sub(r'[^a-z0-9\s]', ' ', text)
    return ' '.join(text.split())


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

    url_asignaciones = f"https://docs.google.com/spreadsheets/d/{sheet_id}/gviz/tq?tqx=out:csv&sheet={SHEET_NAME_ASIGNACIONES}"
    url_agenda = f"https://docs.google.com/spreadsheets/d/{sheet_id}/gviz/tq?tqx=out:csv&sheet={SHEET_NAME_AGENDA}"

    df_asignaciones = pd.read_csv(url_asignaciones).rename(str.lower, axis='columns')
    df_telefonos = pd.read_csv(url_agenda).rename(str.lower, axis='columns')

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
    if not api_key:
        raise ValueError("No se encontró la variable de entorno GEMINI_API_KEY")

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
        "- titulo: el texto completo de la asignación (ej. '4. Empiece conversaciones. De casa en casa (2 min.)').\n"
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
        "      \"titulo\": \"Lectura de la Biblia (4 min.)\",\n"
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
    url_agenda = f"https://docs.google.com/spreadsheets/d/{sheet_id}/gviz/tq?tqx=out:csv&sheet={SHEET_NAME_AGENDA}"
    df_tel = pd.read_csv(url_agenda).rename(str.lower, axis='columns')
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
        tit = asig.get('titulo', '').strip()
        tit_lower = tit.lower()

        # Filtrar únicamente asignaciones válidas (Lectura y las de Seamos mejores maestros)
        if not any(kw in tit_lower for kw in valid_keywords):
            continue

        # Nombre canónico de la asignación
        if 'lectura' in tit_lower:
            asig_nombre = 'Lectura de la Biblia'
        elif 'empiece' in tit_lower:
            asig_nombre = 'Empiece conversaciones'
        elif 'revisitas' in tit_lower:
            asig_nombre = 'Haga revisitas'
        elif 'discípulos' in tit_lower or 'discipulos' in tit_lower:
            asig_nombre = 'Haga discípulos'
        elif 'primera conversaci' in tit_lower:
            asig_nombre = 'Primera conversación'
        elif 'segunda conversaci' in tit_lower:
            asig_nombre = 'Segunda conversación'
        elif 'tercera conversaci' in tit_lower:
            asig_nombre = 'Tercera conversación'
        elif 'curso' in tit_lower:
            asig_nombre = 'Curso bíblico'
        elif 'escenificación' in tit_lower or 'escenificacion' in tit_lower:
            asig_nombre = 'Escenificación'
        elif 'discurso' in tit_lower:
            asig_nombre = 'Discurso'
        else:
            asig_nombre = tit.split('.')[1].split('(')[0].strip() if '.' in tit else tit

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
        url_agenda = f"https://docs.google.com/spreadsheets/d/{sheet_id}/gviz/tq?tqx=out:csv&sheet={SHEET_NAME_AGENDA}"
        df_tel = pd.read_csv(url_agenda).rename(str.lower, axis='columns')
        names = sorted(list(set([str(n).strip() for n in df_tel['nombre'].dropna().tolist() if str(n).strip()])))
        return jsonify({'success': True, 'names': names})
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)}), 500


@app.route('/api/append-to-sheet', methods=['POST'])
def api_append_to_sheet():
    """Envía filas a un Webhook de Google Apps Script para guardarlas directamente en la hoja de cálculo."""
    try:
        data = request.get_json() or {}
        webhook_url = data.get('webhook_url')
        rows = data.get('rows', [])

        if not webhook_url:
            return jsonify({'success': False, 'error': 'Falta la URL del Webhook de Google Apps Script'}), 400
        if not rows:
            return jsonify({'success': False, 'error': 'No hay filas para guardar'}), 400

        # Preparar matriz de datos en orden de columnas exacto de Google Sheets
        matrix = []
        for r in rows:
            matrix.append([
                str(r.get('Fecha', '') or ''),
                str(r.get('Asignación', '') or ''),
                str(r.get('Nombre', '') or ''),
                str(r.get('Presentó', '') or ''),
                str(r.get('Es titular', '') or ''),
                str(r.get('Sala', '') or ''),
                str(r.get('Comentarios', '') or ''),
                str(r.get('Titulo en el Programa', '') or ''),
                str(r.get('¿Quién cubre?', '') or ''),
                str(r.get('Enlace', '') or '')
            ])

        # Enviar petición a Google Apps Script
        res = requests.post(webhook_url, json={'action': 'append', 'rows': matrix}, timeout=25)
        
        # Validar si Apps Script retornó error en JSON
        try:
            res_json = res.json()
            if not res_json.get('success', True):
                return jsonify({'success': False, 'error': f"Apps Script: {res_json.get('error')}"}), 400
        except Exception:
            if res.status_code not in (200, 302):
                return jsonify({'success': False, 'error': f"Error HTTP {res.status_code} al conectar con Google Sheets"}), 400

        return jsonify({'success': True, 'message': f'¡{len(matrix)} filas guardadas directamente en Google Sheets!'})
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)}), 500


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
