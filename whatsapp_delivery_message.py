#====================Import the libraries that are needed============================'
from datetime import date
from datetime import timedelta
from calendar import WEDNESDAY #change this for the day you need
from random import randint
import pandas as pd
#import pywhatkit
import pywhatkit as pwk
import pyautogui
from pynput.keyboard import Key, Controller

from time import sleep
import locale








# Establecer la configuración regional en español
locale.setlocale(locale.LC_TIME, 'es_ES.UTF-8')












keyboard = Controller()

def send_whatsapp_message(msg: str, phone: str, waiting_time:int):
     try:
          pwk.sendwhatmsg_instantly("+52" + phone, msg, waiting_time, tab_close=True)
                    
          print(f"Message sent to: {phone}!")
     except Exception as e:
          print(str(e))






#====================Step 1: Get the two/three upcoming wednesdays ============================'




today = date.today()
offset = (today.weekday() - WEDNESDAY) % 7
closest_wednesday = today + timedelta(days=offset)
last_wednesday_to_send_message = closest_wednesday + timedelta(days=14)




#range of dates to send messages
print(f'Closest wednesday:{closest_wednesday} | Last wednesday to send a message: {last_wednesday_to_send_message}')












#====================Step 2: Read the Google sheets file ============================'
#don't forget to give permissions to the file (anyone with the link can read)




sheet_id = "1LN7rjZMv2a0Tm6K-71m18TpHAWctkOe3pkN7oGW7L2E"
sheet_name_asignaciones = "Asignaciones"
#sheet_name_agenda = "agenda"
sheet_name_agenda = "todos"
url_asignaciones = f"https://docs.google.com/spreadsheets/d/{sheet_id}/gviz/tq?tqx=out:csv&sheet={sheet_name_asignaciones}"
url_agenda = f"https://docs.google.com/spreadsheets/d/{sheet_id}/gviz/tq?tqx=out:csv&sheet={sheet_name_agenda}"
superintendente_vida_ministerio  = {
     'nombre': 'Diego Francisco'
     , 'telefono': '2227167508'
}







df_asignaciones = pd.read_csv(url_asignaciones).rename(str.lower, axis='columns')
df_telefonos = pd.read_csv(url_agenda).rename(str.lower, axis='columns')








#====================Step 2: Read the Google sheets file ============================'
cols_to_drop = list(filter(lambda col: 'unnamed' in col, df_asignaciones.columns.values.tolist()) )
cols_to_drop_agenda = list(filter(lambda x: x in 'unnamed', df_telefonos.columns.values.tolist()))




df_asignaciones.drop(columns=cols_to_drop, axis='columns', inplace=True)
df_telefonos.drop(columns=cols_to_drop_agenda, axis='columns', inplace=True)








#====================Step 3: Data transformations, merging and cutting of target dataset ============================'
df_asignaciones["fecha"] = pd.to_datetime(df_asignaciones["fecha"])
df_telefonos["telefono"] = df_telefonos["telefono"].astype('object')
#print(f'Asignaciones: \n {df_asignaciones}\n\n')
#print(f'Teléfonos: \n {df_telefonos}')




df_compilado = pd.merge(df_asignaciones,df_telefonos, on=["nombre", 'nombre'], how='left')
df_compilado['telefono'] = df_compilado['telefono'].apply(lambda x: str(x).replace('.0', ''))
#print(f'Compilado: \n {df_compilado}\n\n')




df_to_send_messages = (df_compilado[
                            (df_compilado['fecha']>= pd.to_datetime(closest_wednesday))
                            & (df_compilado['fecha']<= pd.to_datetime(last_wednesday_to_send_message))
                       ])
#print(f'Para enviar mensajes: \n {df_to_send_messages}\n\n')












df_to_send_messages['fecha_nueva'] = df_to_send_messages['fecha'].dt.strftime('%d de %B %Y')
df_to_send_messages = pd.merge(left=df_to_send_messages, right=df_telefonos[['nombre', 'género', 'telefono']], how='left', left_on='¿quién cubre?', right_on='nombre')
df_to_send_messages.drop(labels=['nombre_y', 'id_todos', 'estatus'], axis='columns', inplace=True)
df_to_send_messages.rename(columns={'nombre_x': 'nombre', 'género_y': 'género_quien_cubre', 'género_x': 'género_del_asignado', 'telefono_x': 'telefono', 'telefono_y':'telefono_quien_cubre'}, inplace=True)
df_to_send_messages['telefono_quien_cubre' ] = df_to_send_messages['telefono_quien_cubre'].apply(lambda x: str(x).replace('.0', ''))
df_to_send_messages.fillna('', inplace=True)



#====================Step 4: Convert the dataframe into a list of dictionaries for easier iterations  ============================'
dict =df_to_send_messages.to_dict('records')




# #Modificar de acuerdo a asignados a ignorar
asignadosAIgnorar = [
     
]





mainMSJ = ""
for i in range(len(dict)):
#for i in range(10):
     row = dict[i]
     fecha=row['fecha'].strftime("%d-%m-%Y")
     fecha_nueva = row['fecha_nueva']
     asignacion = row['asignación']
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
     
     #print(f'============{i+1}========\n\nFecha: {fecha}\nAsignacion: {asignacion}\nNombre: {nombre}\n¿Es titular?: {es_titular}\nSala: {sala}\nTel: {tel}')
     mensaje=None
          
     #if nombre not in asignadosAIgnorar and fecha_nueva != '21 de febrero 2024':
     if nombre not in asignadosAIgnorar:
     #if nombre in ['Magdalena Neri Baez'
     #           ,'Alexa Velazco Torres'
     #           ,'Sulin Mileny Escobedo De La Rosa'
     #           ,'Magdalena Neri Baez'
     #           ,'Lilia De Gil'
     #           ,'Fabiola Gutierrez Santillan'
     #]:
          if 'lectura' in tituloPrograma.lower():
               
               #see https://www.freecodecamp.org/news/python-switch-statement-switch-case-example/
               #case "lectura de la biblia":
                    
               if presento=='No':
                    tel = tel_quien_cubre
                    mensaje = f"*Asunto: Recordatorio para cubrir asignación el {fecha_nueva}.* \n\n Hola {genero_quien_cubre} {quien_cubre}. \n\nEl motivo de este mensaje es hacerle un recordatorio de su disponibilidad para cubrir a {nombre} al presentar en la *{sala}* la siguiente asignación:\n\n*{tituloPrograma}* \n*Fecha:* {fecha_nueva}\n*Enlace a la asignación:*{enlace} \n\nEn caso de no poder presentar esta asignación, favor de avisarle al hermano {superintendente_vida_ministerio['nombre']} al  {superintendente_vida_ministerio['telefono']} para poder buscar el reemplazo correspondiente. \n\nMuchas gracias y que Jehová le bendiga. "
               else:    
                    mensaje = f"*Asunto: Recordatorio para presentar asignación el {fecha_nueva}.* \n\n Hola {genero} {nombre}. \n\nEl motivo de este mensaje es hacerle un recordatorio para presentar en la *{sala}* la siguiente asignación:\n\n*{tituloPrograma}* \n*Fecha:* {fecha_nueva}\n*Enlace a la asignación:*{enlace} \n\nEn caso de no poder presentar esta asignación, favor de avisarle al hermano {superintendente_vida_ministerio['nombre']} al  {superintendente_vida_ministerio['telefono']} para poder buscar el reemplazo correspondiente. \n\nMuchas gracias y que Jehová le bendiga. "
                    #print(mensaje)
          elif 'discurso' in tituloPrograma.lower():
                    
               if presento=='No':
                    tel = tel_quien_cubre
                    mensaje = f"*Asunto: Recordatorio para cubrir asignación el {fecha_nueva}.* \n\nHola {genero_quien_cubre} {quien_cubre}. \n\nEl motivo de este mensaje es hacerle un recordatorio de su disponibilidad para cubrir a {nombre} al presentar en la *{sala}* la siguiente asignación:\n\n*{tituloPrograma}* \n*Fecha:* {fecha_nueva}\n*Enlace a la asignación:*{enlace} \n\nEn caso de no poder presentar esta asignación, favor de avisarle al hermano {superintendente_vida_ministerio['nombre']} al  {superintendente_vida_ministerio['telefono']} para poder buscar el reemplazo correspondiente. \n\nMuchas gracias y que Jehová le bendiga. "
               else:
                    mensaje = f"*Asunto: Recordatorio para presentar asignación el {fecha_nueva}.* \n\nHola {genero} {nombre}. \n\nEl motivo de este mensaje es hacerle un recordatorio para presentar en la *{sala}* la siguiente asignación:\n\n*{tituloPrograma}* \n*Fecha:* {fecha_nueva}\n*Enlace a la asignación:*{enlace} \n\nEn caso de no poder presentar esta asignación, favor de avisarle al hermano {superintendente_vida_ministerio['nombre']} al  {superintendente_vida_ministerio['telefono']} para poder buscar el reemplazo correspondiente. \n\nMuchas gracias y que Jehová le bendiga. "
               #print(mensaje)
               
          else:
                    #action-default
               if(es_titular== 'Sí'):
                    rowPartner = dict[i]['nombre'] if i == len(dict) -1 else  dict[i+1]['nombre']
                    rowPartnerTel = dict[i]['telefono'] if i == len(dict) -1 else  dict[i+1]['telefono']
                    rowPartnerPresento = dict[i]['presentó'] if i == len(dict) -1 else  dict[i+1]['presentó']
                    
                    
                    if presento == 'No':
                         tel = tel_quien_cubre
                         rowPartner = dict[i]['¿quién cubre?'] if i == len(dict) -1 else  dict[i+1]['¿quién cubre?']
                         rowPartnerTel = dict[i]['telefono_quien_cubre'] if i == len(dict) -1 else  dict[i+1]['telefono_quien_cubre']
                         
                         mensaje = f"*Asunto: Recordatorio para cubrir asignación el {fecha_nueva}.* \n\nHola {genero_quien_cubre} {quien_cubre}. \n\n El motivo de este mensaje es hacerle un recordatorio de su disponibilidad para cubrir a {nombre} en la *{sala}* para presentar la siguiente asignación: \n\n*{tituloPrograma}* \n*Fecha:* {fecha_nueva} \n*Ayudante:* {rowPartner}.\n*Enlace a la asignación:*{enlace}\nPuede contactar a {rowPartner} en el siguiente *número:* {rowPartnerTel}. \n\nEn caso de no poder presentar esta asignación, favor de avisarle al hermano {superintendente_vida_ministerio['nombre']} al  {superintendente_vida_ministerio['telefono']}. \n\nMuchas gracias por su apoyo al cubrir la asignación y que Jehová le bendiga. "
                         
                    else:
                         if rowPartnerPresento=='No':
                              rowPartner = dict[i]['¿quién cubre?'] if i == len(dict) -1 else  dict[i+1]['¿quién cubre?']
                              rowPartnerTel = dict[i]['telefono_quien_cubre'] if i == len(dict) -1 else  dict[i+1]['telefono_quien_cubre']
                         mensaje = f"*Asunto: Recordatorio para presentar asignación el {fecha_nueva}.* \n\nHola {genero} {nombre}. \n\nEl motivo de este mensaje es hacerle un recordatorio para presentar en la *{sala}* la siguiente asignación: \n\n*{tituloPrograma}* \n*Fecha:* {fecha_nueva} \n*Ayudante:* {rowPartner}.\n*Enlace a la asignación:*{enlace} \nPuede contactar a {rowPartner} en el siguiente *número:* {rowPartnerTel}. \n\nEn caso de no poder presentar esta asignación, favor de avisarle al hermano {superintendente_vida_ministerio['nombre']} al  {superintendente_vida_ministerio['telefono']} y a {rowPartner} con antelación _ya que dicho ayudante tendría que presentar la asignación por usted_. \n\nMuchas gracias por su apoyo al presentar la asignación y que Jehová le bendiga. "
                              
               else:
                    if presento != 'No' and quien_cubre != '':
                         rowPartner = dict[i-1]['¿quién cubre?']
                         rowPartnerTel = dict[i-1]['telefono_quien_cubre']
                         tel = tel_quien_cubre
                         mensaje = f"*Asunto: Recordatorio para cubrir asignación el {fecha_nueva}.* \n\nHola {genero_quien_cubre} {quien_cubre}. \n\nEl motivo de este mensaje es hacerle un recordatorio de su disponibilidad para cubrir como *AYUDANTE de {rowPartner}* para presentar la asignación: \n\n*{tituloPrograma}* \n*Sala:* {sala}\n*Fecha:* {fecha_nueva}\n*Enlace a la asignación:*{enlace}\n\nPuede contactar a {rowPartner} en el siguiente *número:* {rowPartnerTel}. \n\nEn caso de no poder presentar esta asignación, favor de avisarle al hermano {superintendente_vida_ministerio['nombre']} al  {superintendente_vida_ministerio['telefono']}. \n\nMuchas gracias por su apoyo al cubrir la asignación y que Jehová le bendiga. "
                    else:
                         rowPartner = dict[i-1]['nombre']
                         rowPartnerTel = dict[i-1]['telefono']
                         rowPartnerPresento =  dict[i-1]['presentó']
                         
                              
                         if presento == 'No':
                              tel = tel_quien_cubre
                              rowPartner = dict[i-1]['¿quién cubre?']
                              rowPartnerTel = dict[i-1]['telefono_quien_cubre']
                              mensaje = f"*Asunto: Recordatorio para cubrir asignación el {fecha_nueva}.* \n\nHola {genero_quien_cubre} {quien_cubre}. \n\nEl motivo de este mensaje es hacerle un recordatorio de su disponibilidad para cubrir como *AYUDANTE de {rowPartner}* para presentar la asignación: \n\n*{tituloPrograma}* \n*Sala:* {sala}\n*Fecha:* {fecha_nueva}\n*Enlace a la asignación:*{enlace}\n\nPuede contactar a {rowPartner} en el siguiente *número:* {rowPartnerTel}. \n\nEn caso de no poder presentar esta asignación, favor de avisarle al hermano {superintendente_vida_ministerio['nombre']} al  {superintendente_vida_ministerio['telefono']}. \n\nMuchas gracias por su apoyo al cubrir la asignación y que Jehová le bendiga. "
                         else:
                              mensaje = f"*Asunto: Recordatorio para presentar asignación el {fecha_nueva}.* \n\nHola {genero} {nombre}. \n\nEl motivo de este mensaje es hacerle un recordatorio de que se le ha asignado como *AYUDANTE de {rowPartner}* para presentar la asignación: \n\n*{tituloPrograma}* \n*Sala:* {sala}\n*Fecha:* {fecha_nueva}\nPuede contactar a {rowPartner} en el siguiente *número:* {rowPartnerTel}.\n*Enlace a la asignación:*{enlace} \n\nEn caso de no poder presentar esta asignación, favor de avisarle al hermano {superintendente_vida_ministerio['nombre']} al  {superintendente_vida_ministerio['telefono']} y a {rowPartner} con antelación para buscar el reemplazo correspondiente. \n\nMuchas gracias por su apoyo al presentar la asignación y que Jehová le bendiga. "
                         #print(f'Ayudante: {nombre} | Titular: {rowPartner}')
               
          print(mensaje)
          mainMSJ=mainMSJ + "\n\n" + mensaje
          
          
          if tel is None or tel=='' or tel=='nan':
               print(f'Mensaje no enviado a: {nombre}')
          else:
          
               print(f'Tel: {tel}\nMensaje enviado: {mensaje}\n==============================')
               waiting_time = 12 if i==0 else randint(8, 10)
               send_whatsapp_message(mensaje, tel, waiting_time)


