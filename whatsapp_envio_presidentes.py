#====================Import the libraries that are needed============================'
from datetime import datetime
from random import randint
import pandas as pd
import pywhatkit as pwk
import locale
from pprint import pprint






# Establecer la configuración regional en español
locale.setlocale(locale.LC_TIME, 'es_ES.UTF-8')


#Establecer presidentes
presidentes = [
     {
          'nombre_presidente': 'Josué Bautista'
          , 'telefono_presidente': '2227532059'
          , 'sala_presidente': 'Sala Principal'
          , 'fecha': '2024-10-30'
     },
     {
          'nombre_presidente': 'Adán Gil'
          , 'telefono_presidente': '2221563399'
          , 'sala_presidente': 'Segunda Sala'
          , 'fecha': '2024-10-30'
     },
     # {
     #      'nombre_presidente': 'Daniel Hernández'
     #      , 'telefono_presidente': '2211943735'
     #      , 'sala_presidente': 'Sala Principal'
     #      , 'fecha': '2024-10-23'
     # },
     # {
     #      'nombre_presidente': 'Israel González'
     #      , 'telefono_presidente': '2228652453'
     #      , 'sala_presidente': 'Segunda Sala'
     #      , 'fecha': '2024-10-23'
     # }
     
     
]


superintendente_vida_ministerio  = {
     'nombre': 'Diego Francisco'
     , 'telefono': '2227167508'
}










def convert_date(date_str):
     """Converts a date string in the format 'YYYY-MM-DD' to a Spanish date string in the format 'DD de Mes YYYY'.

     Args:
     date_str: A string representing the date in the format 'YYYY-MM-DD'.

     Returns:
     A string representing the date in the format 'DD de Mes YYYY'.
     """

     date = datetime.strptime(date_str, '%Y-%m-%d')
     month_name = date.strftime('%B')
     return f'{date.day} de {month_name} {date.year}'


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




df_compilado = pd.merge(df_asignaciones,df_telefonos, on=["nombre", 'nombre'], how='left')
df_compilado['telefono'] = df_compilado['telefono'].apply(lambda x: str(x).replace('.0', ''))




df_to_send_messages = df_compilado.copy()
df_to_send_messages['fecha_nueva'] = df_to_send_messages['fecha'].dt.strftime('%d de %B %Y')
df_to_send_messages = pd.merge(left=df_to_send_messages, right=df_telefonos[['nombre', 'género', 'telefono']], how='left', left_on='¿quién cubre?', right_on='nombre')
df_to_send_messages.drop(labels=['nombre_y', 'id_todos', 'estatus'], axis='columns', inplace=True)
df_to_send_messages.rename(columns={'nombre_x': 'nombre', 'género_y': 'género_quien_cubre', 'género_x': 'género_del_asignado', 'telefono_x': 'telefono', 'telefono_y':'telefono_quien_cubre'}, inplace=True)
df_to_send_messages['telefono_quien_cubre'] = df_to_send_messages['telefono_quien_cubre'].apply(lambda x: str(x).replace('.0', ''))
df_to_send_messages.fillna('', inplace=True)


#====================Step 4: Convert the dataframe into a list of dictionaries for easier iterations  ============================'

available_dates = df_to_send_messages['fecha_nueva'].unique().tolist()
available_rooms = df_to_send_messages['sala'].unique().tolist()


cols_display = [
     'fecha_nueva'
     , 'fecha'
     , 'nombre'
     , 'es titular'
     , 'sala'
     , 'titulo en el programa'
     , 'telefono'
     , '¿quién cubre?'
     , 'telefono_quien_cubre'
] #ajustar de acuerdo a necesidades




for i, presidente in enumerate(presidentes):
     message=None
     nombre_presidente = presidente['nombre_presidente']
     telefono_presidente = presidente['telefono_presidente']
     sala_presidente = presidente['sala_presidente']
     fecha_presidente = presidente['fecha']
     fecha_presidente_friendly = convert_date(presidente['fecha'])
     
     print(f'Creando mensaje para: {nombre_presidente:=^30}', end='\n')
     df_action = df_to_send_messages.query('fecha == @fecha_presidente & sala == @sala_presidente')
     df_action = df_action[cols_display]

     asignaciones = df_action['titulo en el programa'].unique().tolist()
     print("==============>Asignaciones a presentar", end='\n')
     for a in asignaciones:
          print(f'{a}')

     message = f"""
*Asunto: Recordatorio de asignación como presidente - {fecha_presidente_friendly}*\n\n
Hola Hno. {nombre_presidente}. \n\n
Este es un mensaje de recordatorio de su asignación como *presidente de la {sala_presidente}* el *{fecha_presidente_friendly}*.\n\n
Las asignaciones que deberá tener presente son: \n
     """
     
     
     asignacionesEnTexto = ''
     for asignacion in asignaciones:
          df_action_asignaciones = df_action[df_action['titulo en el programa']==asignacion]
          dict_action_asignaciones = df_action_asignaciones.to_dict('records') 
          #pprint(dict_action_asignaciones)
          
          quien_cubre = dict_action_asignaciones[0]['¿quién cubre?']
          telefono_quien_cubre = dict_action_asignaciones[0]['telefono_quien_cubre']
          nombre_asignado = dict_action_asignaciones[0]['nombre']
          telefono_asignado = dict_action_asignaciones[0]['telefono']
          
               
          asignacionesEnTexto += f"\n*Asignación: {asignacion}*\n"
          
          if 'lectura' in asignacion.lower() or 'discurso' in asignacion.lower():
               
               asignacionesEnTexto += f"{nombre_asignado} (Cel: {telefono_asignado})\n\n" if quien_cubre == '' else f"{quien_cubre} (Cel: {telefono_quien_cubre}). _No asignado originalmente_\n\n"
               
          else:
               
               quien_cubre_ayudante = dict_action_asignaciones[1]['¿quién cubre?']
               telefono_quien_cubre_ayudante = dict_action_asignaciones[1]['telefono_quien_cubre']
               nombre_asignado_ayudante = dict_action_asignaciones[1]['nombre']
               telefono_asignado_ayudante = dict_action_asignaciones[1]['telefono']

               if quien_cubre == '':
                    asignacionesEnTexto += f"""Responsable: {nombre_asignado} (Cel: {telefono_asignado})\nAyudante: {nombre_asignado_ayudante} (Cel: {telefono_asignado_ayudante})\n\n"""
               else:
                    asignacionesEnTexto += f"""_Asignados modificados de la siguiente manera:_\nResponsable: {quien_cubre} (Cel: {telefono_quien_cubre})\nAyudante: {quien_cubre_ayudante} (Cel: {telefono_quien_cubre_ayudante})\n\n"""

     message +=f"""
          {asignacionesEnTexto}
          
          Le sugerimos contactar a los hermanos para ver si pueden apoyarles en algún aspecto de su asignación y, en caso de que requieran un reemplazo, favor de notificarlo al hermano {superintendente_vida_ministerio['nombre']} al  {superintendente_vida_ministerio['telefono']}.\n
          \n\n
          _Nota: Verán que, en algunos casos, este mensaje indicará que algunos asignados fueron modificados, esto es porque el responsable o ayudante que fue originalmente asignado no podrá presentar la asignación. En caso de que se le notifique alguna modificación adicional al hermano {superintendente_vida_ministerio['nombre']} en las asignaciones, Él se lo hará saber._
          
          \n\nSaludos y que Jehová lo bendiga. 
     """
     

     waiting_time = 12 if i==0 else randint(9, 10)
     send_whatsapp_message(message, telefono_presidente, waiting_time)