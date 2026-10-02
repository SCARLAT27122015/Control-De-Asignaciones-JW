#==================== Import the libraries that are needed ====================
from datetime import date, timedelta
from calendar import WEDNESDAY
from difflib import SequenceMatcher
from random import randint
import locale
import re
import time
import unicodedata
from urllib.parse import quote
import webbrowser
import numpy as np
import pandas as pd
import pyautogui
import pywhatkit as pwk

# Establecer la configuración regional en español
locale.setlocale(locale.LC_TIME, 'es_ES.UTF-8')


def send_whatsapp_message(msg: str, phone: str, waiting_time: int, tab_close: bool = True, close_time: int = 3):
    """Envía un mensaje de WhatsApp Web asegurando hacer clic en el botón verde de enviar o pulsar Enter."""
    try:
        url = f"https://web.whatsapp.com/send?phone=+52{phone}&text={quote(msg)}"
        webbrowser.open(url)
        print(f"Esperando {waiting_time}s a que cargue WhatsApp Web...")
        time.sleep(waiting_time)

        # 1. Localizar y hacer clic en el botón verde de enviar (solo en la esquina inferior derecha del chat)
        sent = False
        try:
            screenshot = pyautogui.screenshot()
            arr = np.array(screenshot.convert('RGB'))
            h, w, _ = arr.shape
            
            # Buscar exclusivamente en el cuadrante inferior derecho:
            # X >= 70% del ancho (el panel de chat está a la derecha, la barra lateral a la izquierda)
            # Y >= 82% del alto (la barra de texto y el botón de enviar están al fondo)
            start_x = int(w * 0.70)
            start_y = int(h * 0.82)
            chat_bottom_right = arr[start_y:, start_x:, :]

            # Máscara para el botón verde saturado de WhatsApp (R < 80, G > 130, B < 150)
            mask = (chat_bottom_right[:, :, 0] < 80) & (chat_bottom_right[:, :, 1] > 130) & (chat_bottom_right[:, :, 2] < 150) & (chat_bottom_right[:, :, 1] > chat_bottom_right[:, :, 0] + 50)
            y_indices, x_indices = np.where(mask)
            if len(x_indices) > 30:
                btn_x = start_x + int(np.median(x_indices))
                btn_y = start_y + int(np.median(y_indices))
                print(f"Botón de enviar verde detectado en ({btn_x}, {btn_y}). Haciendo clic...")
                pyautogui.click(btn_x, btn_y)
                sent = True
        except Exception as err:
            print(f"Búsqueda visual de botón omitida: {err}")

        # 2. Si no se detectó por color, enfocar área de texto del chat y presionar Enter como respaldo
        if not sent:
            print("Enfocando área de texto del chat y presionando Enter para enviar...")
            screen_w, screen_h = pyautogui.size()
            # Clic dentro del cuadro de texto (70% ancho, 95% alto)
            pyautogui.click(int(screen_w * 0.70), int(screen_h * 0.95))
            time.sleep(0.5)
            pyautogui.press("enter")

        print(f"Message sent to: {phone}!")
        time.sleep(close_time)

        if tab_close:
            pyautogui.hotkey("ctrl", "w")
    except Exception as e:
        print(f"Error al enviar mensaje a {phone}: {e}")


#==================== Funciones de Emparejamiento Inteligente (Fuzzy Matching) ====================
def clean_text(text: str) -> str:
    """Normaliza texto: elimina acentos, signos de puntuación y expande abreviaturas comunes."""
    if not isinstance(text, str):
        return ''
    text = unicodedata.normalize('NFKD', text).encode('ascii', 'ignore').decode('utf-8')
    text = text.lower().strip()
    abbreviations = {
        r'\bhdez\.?\b': 'hernandez',
        r'\bmtz\.?\b': 'martinez',
        r'\brmrz\.?\b': 'ramirez',
        r'\bglz\.?\b': 'gonzalez',
        r'\bglez\.?\b': 'gonzalez',
        r'\brdz\.?\b': 'rodriguez',
        r'\blpz\.?\b': 'lopez',
        r'\bdz\.?\b': 'diaz',
        r'\bpz\.?\b': 'perez',
        r'\bsnz\.?\b': 'sanchez',
        r'\bgz\.?\b': 'gonzalez',
        r'\bgtz\.?\b': 'gutierrez',
        r'\bfls\.?\b': 'flores',
        r'\bvmz\.?\b': 'vazquez',
        r'\besc\.?\b': 'escobedo',
        r'\breg\.?\b': 'regoita',
    }
    for pattern, repl in abbreviations.items():
        text = re.sub(pattern, repl, text)
    text = re.sub(r'[^a-z0-9\s]', ' ', text)
    return ' '.join(text.split())


# Diccionario para excepciones o nombres de casada específicos de la congregación
CUSTOM_ALIASES = {
    'maritza de mtz': 'Maritza Camacho Lopez',
    'maritza de martinez': 'Maritza Camacho Lopez',
}


def find_best_match(query: str, official_list: list, threshold: float = 0.65) -> str:
    """
    Encuentra el nombre oficial más cercano para un nombre dado (capturado con abreviaturas o incompleto).
    Retorna el nombre oficial si la coincidencia supera el umbral, o el texto original si no.
    """
    if not query or pd.isna(query):
        return query
    q_str = str(query).strip()
    if not q_str:
        return q_str
    if q_str in official_list:
        return q_str

    cleaned_q = clean_text(q_str)
    if cleaned_q in CUSTOM_ALIASES:
        return CUSTOM_ALIASES[cleaned_q]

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

    if best_score >= threshold:
        return best_candidate
    return q_str


#==================== Step 1: Get the two/three upcoming wednesdays ====================
today = date.today()
offset = (today.weekday() - WEDNESDAY) % 7
closest_wednesday = today + timedelta(days=offset)
last_wednesday_to_send_message = closest_wednesday + timedelta(days=14)

print(f'Closest wednesday:{closest_wednesday} | Last wednesday to send a message: {last_wednesday_to_send_message}')


#==================== Step 2: Read Google Sheets ====================
sheet_id = "1LN7rjZMv2a0Tm6K-71m18TpHAWctkOe3pkN7oGW7L2E"
sheet_name_asignaciones = "Asignaciones"
sheet_name_agenda = "todos"
url_asignaciones = f"https://docs.google.com/spreadsheets/d/{sheet_id}/gviz/tq?tqx=out:csv&sheet={sheet_name_asignaciones}"
url_agenda = f"https://docs.google.com/spreadsheets/d/{sheet_id}/gviz/tq?tqx=out:csv&sheet={sheet_name_agenda}"

superintendente_vida_ministerio = {
    'nombre': 'Diego Francisco',
    'telefono': '2227167508'
}

df_asignaciones = pd.read_csv(url_asignaciones).rename(str.lower, axis='columns')
df_telefonos = pd.read_csv(url_agenda).rename(str.lower, axis='columns')

# Eliminar columnas 'unnamed'
cols_to_drop = [col for col in df_asignaciones.columns if 'unnamed' in col]
cols_to_drop_agenda = [col for col in df_telefonos.columns if 'unnamed' in col]
df_asignaciones.drop(columns=cols_to_drop, axis='columns', inplace=True)
df_telefonos.drop(columns=cols_to_drop_agenda, axis='columns', inplace=True)


#==================== Step 2.5: Emparejamiento inteligente de nombres ====================
# Asegurar tipos string y sin valores nulos para evitar discrepancias de tipo en Pandas
df_asignaciones['nombre'] = df_asignaciones['nombre'].fillna('').astype(str).str.strip()
if '¿quién cubre?' in df_asignaciones.columns:
    df_asignaciones['¿quién cubre?'] = df_asignaciones['¿quién cubre?'].fillna('').astype(str).str.strip()
else:
    df_asignaciones['¿quién cubre?'] = ''

df_telefonos['nombre'] = df_telefonos['nombre'].fillna('').astype(str).str.strip()
official_names = [n for n in df_telefonos['nombre'].tolist() if n]

print("\n--- Verificando y emparejando nombres con la agenda oficial ---")
def match_and_log(name, context):
    if not name or pd.isna(name) or not str(name).strip():
        return ''
    matched = find_best_match(name, official_names)
    if matched != name:
        print(f"[OK Emparejado {context}] '{name}' -> '{matched}'")
    elif name not in official_names:
        print(f"[ALERTA {context}] '{name}' no se encontró con certeza en la agenda oficial.")
    return matched

df_asignaciones['nombre'] = df_asignaciones['nombre'].apply(lambda x: match_and_log(x, "Asignado"))
df_asignaciones['¿quién cubre?'] = df_asignaciones['¿quién cubre?'].apply(lambda x: match_and_log(x, "¿Quién cubre?"))
print("----------------------------------------------------------------\n")


#==================== Step 3: Data transformations & merging ====================
df_asignaciones["fecha"] = pd.to_datetime(df_asignaciones["fecha"])
df_telefonos["telefono"] = df_telefonos["telefono"].astype('object')

df_compilado = pd.merge(df_asignaciones, df_telefonos, on='nombre', how='left')
df_compilado['telefono'] = df_compilado['telefono'].apply(lambda x: str(x).replace('.0', ''))

# Filtrar fechas dentro del rango
df_to_send_messages = df_compilado[
    (df_compilado['fecha'] >= pd.to_datetime(closest_wednesday)) &
    (df_compilado['fecha'] <= pd.to_datetime(last_wednesday_to_send_message))
].copy()

df_to_send_messages['fecha_nueva'] = df_to_send_messages['fecha'].dt.strftime('%d de %B %Y')

# Asegurar que ¿quién cubre? sea tipo string explícito antes del merge
df_to_send_messages['¿quién cubre?'] = df_to_send_messages['¿quién cubre?'].fillna('').astype(str).str.strip()
df_telefonos_cubre = df_telefonos[['nombre', 'género', 'telefono']].copy()
df_telefonos_cubre['nombre'] = df_telefonos_cubre['nombre'].fillna('').astype(str).str.strip()

# Combinar con los datos de quien cubre
df_to_send_messages = pd.merge(
    left=df_to_send_messages,
    right=df_telefonos_cubre,
    how='left',
    left_on='¿quién cubre?',
    right_on='nombre'
)
df_to_send_messages.drop(labels=['nombre_y', 'id_todos', 'estatus'], axis='columns', inplace=True, errors='ignore')
df_to_send_messages.rename(columns={
    'nombre_x': 'nombre',
    'género_y': 'género_quien_cubre',
    'género_x': 'género_del_asignado',
    'telefono_x': 'telefono',
    'telefono_y': 'telefono_quien_cubre'
}, inplace=True)
df_to_send_messages['telefono_quien_cubre'] = df_to_send_messages['telefono_quien_cubre'].apply(lambda x: str(x).replace('.0', ''))
df_to_send_messages = df_to_send_messages.astype(object).fillna('')


#==================== Step 4: Iteration & message building ====================
records = df_to_send_messages.to_dict('records')
asignadosAIgnorar = []
mainMSJ = ""

for i, row in enumerate(records):
    fecha_nueva = row['fecha_nueva']
    nombre = row['nombre']
    es_titular = row['es titular']
    presento = row['presentó']
    sala = row['sala']
    tel = row['telefono']
    genero = row['género_del_asignado']
    tituloPrograma = row['titulo en el programa']
    quien_cubre = row['¿quién cubre?']
    tel_quien_cubre = row['telefono_quien_cubre']
    genero_quien_cubre = row['género_quien_cubre']
    enlace = row['enlace']

    if nombre in asignadosAIgnorar:
        continue

    titulo_lower = tituloPrograma.lower()

    # Caso 1: Asignaciones individuales (Lectura o Discurso)
    if 'lectura' in titulo_lower or 'discurso' in titulo_lower:
        if presento == 'No':
            tel = tel_quien_cubre
            mensaje = (
                f"*Asunto: Recordatorio para cubrir asignación el {fecha_nueva}.* \n\n"
                f"Hola {genero_quien_cubre} {quien_cubre}. \n\n"
                f"El motivo de este mensaje es hacerle un recordatorio de su disponibilidad para cubrir a {nombre} al presentar en la *{sala}* la siguiente asignación:\n\n"
                f"*{tituloPrograma}* \n*Fecha:* {fecha_nueva}\n*Enlace a la asignación:*{enlace} \n\n"
                f"En caso de no poder presentar esta asignación, favor de avisarle al hermano {superintendente_vida_ministerio['nombre']} al  {superintendente_vida_ministerio['telefono']} para poder buscar el reemplazo correspondiente. \n\n"
                f"Muchas gracias y que Jehová le bendiga. "
            )
        else:
            mensaje = (
                f"*Asunto: Recordatorio para presentar asignación el {fecha_nueva}.* \n\n"
                f"Hola {genero} {nombre}. \n\n"
                f"El motivo de este mensaje es hacerle un recordatorio para presentar en la *{sala}* la siguiente asignación:\n\n"
                f"*{tituloPrograma}* \n*Fecha:* {fecha_nueva}\n*Enlace a la asignación:*{enlace} \n\n"
                f"En caso de no poder presentar esta asignación, favor de avisarle al hermano {superintendente_vida_ministerio['nombre']} al  {superintendente_vida_ministerio['telefono']} para poder buscar el reemplazo correspondiente. \n\n"
                f"Muchas gracias y que Jehová le bendiga. "
            )

    # Caso 2: Asignaciones con pareja (Titular y Ayudante)
    else:
        if es_titular == 'Sí':
            partner = records[i] if i == len(records) - 1 else records[i + 1]

            if presento == 'No':
                tel = tel_quien_cubre
                rowPartner = partner['¿quién cubre?']
                rowPartnerTel = partner['telefono_quien_cubre']
                mensaje = (
                    f"*Asunto: Recordatorio para cubrir asignación el {fecha_nueva}.* \n\n"
                    f"Hola {genero_quien_cubre} {quien_cubre}. \n\n "
                    f"El motivo de este mensaje es hacerle un recordatorio de su disponibilidad para cubrir a {nombre} en la *{sala}* para presentar la siguiente asignación: \n\n"
                    f"*{tituloPrograma}* \n*Fecha:* {fecha_nueva} \n*Ayudante:* {rowPartner}.\n*Enlace a la asignación:*{enlace}\n"
                    f"Puede contactar a {rowPartner} en el siguiente *número:* {rowPartnerTel}. \n\n"
                    f"En caso de no poder presentar esta asignación, favor de avisarle al hermano {superintendente_vida_ministerio['nombre']} al  {superintendente_vida_ministerio['telefono']}. \n\n"
                    f"Muchas gracias por su apoyo al cubrir la asignación y que Jehová le bendiga. "
                )
            else:
                if partner['presentó'] == 'No':
                    rowPartner = partner['¿quién cubre?']
                    rowPartnerTel = partner['telefono_quien_cubre']
                else:
                    rowPartner = partner['nombre']
                    rowPartnerTel = partner['telefono']

                mensaje = (
                    f"*Asunto: Recordatorio para presentar asignación el {fecha_nueva}.* \n\n"
                    f"Hola {genero} {nombre}. \n\n"
                    f"El motivo de este mensaje es hacerle un recordatorio para presentar en la *{sala}* la siguiente asignación: \n\n"
                    f"*{tituloPrograma}* \n*Fecha:* {fecha_nueva} \n*Ayudante:* {rowPartner}.\n*Enlace a la asignación:*{enlace} \n"
                    f"Puede contactar a {rowPartner} en el siguiente *número:* {rowPartnerTel}. \n\n"
                    f"En caso de no poder presentar esta asignación, favor de avisarle al hermano {superintendente_vida_ministerio['nombre']} al  {superintendente_vida_ministerio['telefono']} y a {rowPartner} con antelación _ya que dicho ayudante tendría que presentar la asignación por usted_. \n\n"
                    f"Muchas gracias por su apoyo al presentar la asignación y que Jehová le bendiga. "
                )

        else:
            partner = records[i - 1]

            if presento == 'No' or quien_cubre != '':
                tel = tel_quien_cubre
                rowPartner = partner['¿quién cubre?']
                rowPartnerTel = partner['telefono_quien_cubre']
                mensaje = (
                    f"*Asunto: Recordatorio para cubrir asignación el {fecha_nueva}.* \n\n"
                    f"Hola {genero_quien_cubre} {quien_cubre}. \n\n"
                    f"El motivo de este mensaje es hacerle un recordatorio de su disponibilidad para cubrir como *AYUDANTE de {rowPartner}* para presentar la asignación: \n\n"
                    f"*{tituloPrograma}* \n*Sala:* {sala}\n*Fecha:* {fecha_nueva}\n*Enlace a la asignación:*{enlace}\n\n"
                    f"Puede contactar a {rowPartner} en el siguiente *número:* {rowPartnerTel}. \n\n"
                    f"En caso de no poder presentar esta asignación, favor de avisarle al hermano {superintendente_vida_ministerio['nombre']} al  {superintendente_vida_ministerio['telefono']}. \n\n"
                    f"Muchas gracias por su apoyo al cubrir la asignación y que Jehová le bendiga. "
                )
            else:
                rowPartner = partner['nombre']
                rowPartnerTel = partner['telefono']
                mensaje = (
                    f"*Asunto: Recordatorio para presentar asignación el {fecha_nueva}.* \n\n"
                    f"Hola {genero} {nombre}. \n\n"
                    f"El motivo de este mensaje es hacerle un recordatorio de que se le ha asignado como *AYUDANTE de {rowPartner}* para presentar la asignación: \n\n"
                    f"*{tituloPrograma}* \n*Sala:* {sala}\n*Fecha:* {fecha_nueva}\n"
                    f"Puede contactar a {rowPartner} en el siguiente *número:* {rowPartnerTel}.\n*Enlace a la asignación:*{enlace} \n\n"
                    f"En caso de no poder presentar esta asignación, favor de avisarle al hermano {superintendente_vida_ministerio['nombre']} al  {superintendente_vida_ministerio['telefono']} y a {rowPartner} con antelación para buscar el reemplazo correspondiente. \n\n"
                    f"Muchas gracias por su apoyo al presentar la asignación y que Jehová le bendiga. "
                )

    print(mensaje)
    mainMSJ = mainMSJ + "\n\n" + mensaje

    if not tel or tel == 'nan':
        print(f'Mensaje no enviado a: {nombre}')
    else:
        print(f'Tel: {tel}\nMensaje enviado: {mensaje}\n==============================')
        waiting_time = 20 if i == 0 else randint(15, 20)
        send_whatsapp_message(mensaje, tel, waiting_time)
