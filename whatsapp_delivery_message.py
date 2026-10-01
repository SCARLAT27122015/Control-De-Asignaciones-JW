#==================== Import the libraries that are needed ====================
from datetime import date, timedelta
from calendar import WEDNESDAY
from random import randint
import locale
import pandas as pd
import pywhatkit as pwk

# Establecer la configuración regional en español
locale.setlocale(locale.LC_TIME, 'es_ES.UTF-8')


def send_whatsapp_message(msg: str, phone: str, waiting_time: int):
    try:
        pwk.sendwhatmsg_instantly("+52" + phone, msg, waiting_time, tab_close=True)
        print(f"Message sent to: {phone}!")
    except Exception as e:
        print(str(e))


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

# Combinar con los datos de quien cubre
df_to_send_messages = pd.merge(
    left=df_to_send_messages,
    right=df_telefonos[['nombre', 'género', 'telefono']],
    how='left',
    left_on='¿quién cubre?',
    right_on='nombre'
)
df_to_send_messages.drop(labels=['nombre_y', 'id_todos', 'estatus'], axis='columns', inplace=True)
df_to_send_messages.rename(columns={
    'nombre_x': 'nombre',
    'género_y': 'género_quien_cubre',
    'género_x': 'género_del_asignado',
    'telefono_x': 'telefono',
    'telefono_y': 'telefono_quien_cubre'
}, inplace=True)
df_to_send_messages['telefono_quien_cubre'] = df_to_send_messages['telefono_quien_cubre'].apply(lambda x: str(x).replace('.0', ''))
df_to_send_messages.fillna('', inplace=True)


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
        waiting_time = 12 if i == 0 else randint(8, 10)
        send_whatsapp_message(mensaje, tel, waiting_time)
