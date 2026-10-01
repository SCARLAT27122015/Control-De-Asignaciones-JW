#====================Import the libraries that are needed============================'
from datetime import date
from datetime import timedelta
from calendar import WEDNESDAY #change this for the day you need
import pandas as pd
import pywhatkit as pwk
from pynput.keyboard import Key, Controller
import time
import locale
from random import randint

# Establecer la configuración regional en español
locale.setlocale(locale.LC_TIME, 'es_ES.UTF-8')




keyboard = Controller()
def send_whatsapp_message(msg: str, phone: str, waiting_time:int):
     try:
          pwk.sendwhatmsg_instantly("+52" + phone, msg, waiting_time, tab_close=True)
                    
          print(f"Message sent to: {phone}!")
     except Exception as e:
          print(str(e))







#====================Step 2: Read the Google sheets file ============================'
#don't forget to give permissions to the file (anyone with the link can read)

sheet_id = "1LN7rjZMv2a0Tm6K-71m18TpHAWctkOe3pkN7oGW7L2E"
sheet_name_asignaciones = "Asignaciones"
sheet_name_agenda = "agenda"
url_asignaciones = f"https://docs.google.com/spreadsheets/d/{sheet_id}/gviz/tq?tqx=out:csv&sheet={sheet_name_asignaciones}"
url_agenda = f"https://docs.google.com/spreadsheets/d/{sheet_id}/gviz/tq?tqx=out:csv&sheet={sheet_name_agenda}"
initial_date = '2024-09-01'
final_date = '2024-10-31'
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
                            (df_compilado['fecha']>= initial_date)
                            & (df_compilado['fecha']<= final_date)
                       ])
#print(f'Para enviar mensajes: \n {df_to_send_messages}\n\n')
df_to_send_messages['fecha_nueva'] = df_to_send_messages['fecha'].dt.strftime('%d de %B %Y')



#====================Step 4: Convert the dataframe into a list of dictionaries for easier iterations  ============================'
dict =df_to_send_messages.to_dict('records')

asignadosAIgnorar = [
     
]


main_msg = ''
for i in range(len(dict)):
#for i in range(10):
     row = dict[i]
     fecha=row['fecha'].strftime("%d-%m-%Y")
     fecha_nueva = row['fecha_nueva']
     asignacion = row['asignación']
     nombre = row['nombre']
     es_titular = row['es titular']
     sala = row['sala']
     tel = row['telefono']
     genero = row['género']
     tituloPrograma = row['titulo en el programa']
     enlace = row['enlace']
          
     #print(f'============{i+1}========\n\nFecha: {fecha}\nAsignacion: {asignacion}\nNombre: {nombre}\n¿Es titular?: {es_titular}\nSala: {sala}\nTel: {tel}')
     mensaje=None
     if nombre not in asignadosAIgnorar:
          if 'lectura' in tituloPrograma.lower():
               mensaje = f"*Asunto: Notificación de asignación para el {fecha_nueva}.* \n\n Hola {genero} {nombre}. \n\nEl motivo de este mensaje es notificarle que se le ha otorgado la siguiente asignación:\n\n*{tituloPrograma}* \nSala: *{sala}* \nFecha: *{fecha_nueva}* \nEnlace a su asignación: {enlace} \n\nEn los próximos días se publicará el tablero con las asignaciones y se le hará llegar una hoja con su asignación correspondiente, sin embargo, queremos avisarle desde este momento para que vaya preparándose con tiempo. De igual modo, le estará llegando un par de mensajes de recordatorio un par de semanas antes de la fecha de la asignación. \n\nEn caso de no poder presentar esta asignación, favor de notificarle al hermano {superintendente_vida_ministerio['nombre']} al {superintendente_vida_ministerio['telefono']} para poder buscar el reemplazo correspondiente. \n\nMuchas gracias y que Jehová le bendiga. "
          elif 'discurso' in tituloPrograma.lower():
               mensaje = f"*Asunto: Notificación de asignación para el {fecha_nueva}.* \n\nHola {genero} {nombre}. \n\nEl motivo de este mensaje es notificarle que se le ha otorgado la siguiente asignación:\n\n*{tituloPrograma}* \nSala: *{sala}* \nFecha: *{fecha_nueva}* \nEnlace a su asignación: {enlace} \n\nEn los próximos días se publicará el tablero con las asignaciones y se le hará llegar una hoja con su asignación correspondiente, sin embargo, queremos avisarle desde este momento para que vaya preparándose con tiempo. De igual modo, le estará llegando un par de mensajes de recordatorio un par de semanas antes de la fecha de la asignación. \n\nEn caso de no poder presentar esta asignación, favor de notificarle al hermano {superintendente_vida_ministerio['nombre']} al {superintendente_vida_ministerio['telefono']} para poder buscar el reemplazo correspondiente. \n\nMuchas gracias y que Jehová le bendiga. "
          else:
               if(es_titular== 'Sí'):
                    rowPartner = dict[i]['nombre'] if i == len(dict) -1 else  dict[i+1]['nombre']
                    rowPartnerTel = dict[i]['telefono'] if i == len(dict) -1 else  dict[i+1]['telefono']
                    #mensaje = f"Hola {genero} {nombre}. El motivo de este mensaje es hacerle un recordatorio para presentar en la {sala} la asignación: {tituloPrograma} en la fecha: {fecha}. Su ayudante será {rowPartner}. Puede contactarle en el siguiente número: {rowPartnerTel}. En caso de no poder presentar esta asignación, favor de avisarme a mi y a {rowPartner} con antelación ya que dicho ayudante tendría que presentar la asignación por usted. Muchas gracias por su apoyo al presentar la asignación y que Jehová le bendiga. "
                    
                    mensaje = f"*Asunto: Notificación de asignación para el {fecha_nueva}.* \n\nHola {genero} {nombre}. \n\n El motivo de este mensaje es notificarle que se le ha otorgado la siguiente asignación:\n\n*{tituloPrograma}* \n*Ayudante:{rowPartner}* \nSala: *{sala}* \nFecha: *{fecha_nueva}* \nEnlace a su asignación: {enlace} \n\n En los próximos días se publicará el tablero con las asignaciones y se le hará llegar una hoja con su asignación correspondiente, sin embargo, queremos avisarle desde este momento para que vaya preparándose con tiempo. \n\nPuede contactar a {rowPartner} en el teléfono: {rowPartnerTel}. \n\n De igual modo, le estará llegando un par de mensajes de recordatorio un par de semanas antes de la fecha de la asignación. \n\nEn caso de no poder presentar esta asignación, favor de avisarle al hermano {superintendente_vida_ministerio['nombre']} al {superintendente_vida_ministerio['telefono']} y a {rowPartner} con antelación _ya que dicho ayudante tendría que presentar la asignación por usted_. \n\nMuchas gracias y que Jehová le bendiga. "
                    #print(f'Titular: {nombre} | Ayudante: {rowPartner}') 
                    #print(mensaje)
               else:
                    rowPartner = dict[i-1]['nombre']
                    rowPartnerTel = dict[i-1]['telefono']
                    #mensaje = f"Hola {genero} {nombre}. El motivo de este mensaje es hacerle un recordatorio de que se le ha asignado como AYUDANTE de {rowPartner} para presentar la asignación: {tituloPrograma} en la {sala}. La fecha de su asignación es: {fecha}. Puede contactarle en el siguiente número: {rowPartnerTel}. En caso de no poder presentar esta asignación, favor de avisarme a mi y a {rowPartner} con antelación para buscar el reemplazo correspondiente. Muchas gracias por su apoyo al presentar la asignación y que Jehová le bendiga. "
                    mensaje = f"*Asunto: Notificación de asignación para el {fecha_nueva}.* \n\nHola {genero} {nombre}. \n\nEl motivo de este mensaje es notificarle que se le ha asignado como AYUDANTE de {rowPartner} para la siguiente asignación:\n\n*{tituloPrograma}* \nSala: *{sala}* \nFecha: *{fecha_nueva}* \nEnlace a su asignación: {enlace} \n\nEn los próximos días se publicará el tablero con las asignaciones y se le hará llegar una hoja con su asignación correspondiente, sin embargo, queremos avisarle desde este momento para que vaya preparándose con tiempo. \n\nPuede contactar a {rowPartner} en el teléfono: {rowPartnerTel}. \n\nDe igual modo, le estará llegando un par de mensajes de recordatorio un par de semanas antes de la fecha de la asignación. \n\nEn caso de no poder presentar esta asignación, favor de avisarle al hermano {superintendente_vida_ministerio['nombre']} al {superintendente_vida_ministerio['telefono']} para poder buscar el reemplazo correspondiente. \n\nMuchas gracias y que Jehová le bendiga. "
                    
                    #print(f'Ayudante: {nombre} | Titular: {rowPartner}')

                    
          #print(mensaje)    
          main_msg+=mensaje          
          if tel is None or tel=='' or tel=='nan':
               print(f'Mensaje no enviado a: {nombre}')
          else:
               waiting_time = 12 if i==0 else randint(7, 10)
               print(f'Tel: {tel}\nMensaje enviado: {mensaje}\n==============================')
               send_whatsapp_message(mensaje, tel, waiting_time)
               
print(main_msg)

with open('./mensaje.txt','w', encoding='utf-8') as f:
     f.write(main_msg)