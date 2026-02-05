from datetime import date, timedelta, datetime
import os
import glob
import sys
import subprocess
import shutil
from time import sleep
import logging
import smtplib, ssl

#For discord notifications
import requests 
import json
from dotenv import load_dotenv #Para utilizar variables de entorno. Requiere la dependencia que por temas de seguridad conviene no utilizar pip. Se puede usar: "sudo apt install python3-dotenv" o el entorno virtual.

# Script para realizar backups de los distintos servicios, en base a lo documentado en  https://wikijs.cgp.gba.gov.ar/es/Infra/Backups

def getfecha():
    """
        Obtiene la fecha actual y la fecha de inicio de esta semana

    Parámetros:
        Ninguno
       
    Retorna:
        list: Una lista con dos elementos:
            - arrayfecha[0]: fecha actual (`datetime.date`)
            - arrayfecha[1]: inicio de la semana (`datetime.date`)

    Excepciones:
        Ninguna.

    Ejemplos:
        >>> array=getfecha()
        >>> print(array[0])
          YYYY-MM-DD
    """

    fechaact = date.today()
    iniciosem = fechaact - timedelta(days=fechaact.weekday()) #Se le resta el dia de la semana a la fecha actual
    arrayfecha = [fechaact, iniciosem]
    
    return arrayfecha
  

def borrarpastweek(path, iniciosem, arrayborrados, arrayerrors):
    """
        Verifica si existen backups anteriores a una semana de antiguedad y los borra, 
        agrega filenames de archivos borrados a arrayborrados, y errores a arrayerrors.

    Parámetros:
        Path: str
        iniciosem: datetime.date
        arrayborrados: list
        arrayerrors: list
       
    Retorna:
        Nada.

    Excepciones:
    Maneja internamente:
        - ValueError: si el nombre del archivo no contiene una fecha válida.
        - FileNotFoundError: si el archivo desapareció antes de eliminarlo.
        - PermissionError: si no hay permisos para borrar el archivo.
        - OSError: errores generales del sistema de archivos.

    En todos los casos registra el error en el log y agrega la excepción al array de errores.

    Ejemplos:
        >>> borrarpastweek(path, arrayfecha[1], arrayborrados, arrayerrors)
    """
   
    for f in glob.glob(path): # Se usa glob para poder expandir el comoding * del namefile
        if not os.path.exists(f):
            continue
        try:
            filename = os.path.basename(f)
            filedate = filename[12:22] # extrae la fecha en formato YY-MM-DD del filename, respetar formato nombres de archivo como standar
            filedate = datetime.strptime(filedate, "%Y-%m-%d").date()
            if filedate < iniciosem:
    
                os.remove(f)
                logging.info(f"Se elimino el archivo: {filename}")
                arrayborrados.append(filename)

        except (ValueError, FileNotFoundError, PermissionError, OSError) as e:
             logging.error(f"Error eliminando archivo {filename}: {e}")
             arrayerrors.append(e)


def dockerexist():
    """
        Verifica si docker esta instalado en el host

    Parámetros:
        Ninguno
       
    Retorna:
        Result:subprocess.CompletedProcess resultado de la ejecucion del comando docker 

    Excepciones:
       Ninguna
         
    Ejemplos:
        >>> dockerexist()
    """

    result=subprocess.run(
        ["docker", "--version"])
    return result


def dockerstat(container):
    """
        Verifica el status de docker 

    Parámetros:
        Container: str

    Retorna:
        Result:subprocess.CompletedProcess resultado de la ejecucion del comando docker inspect

    Excepciones:
       Ninguna

    Ejemplos:
        >>> dockerstat('metadata-db')
    """

    result = subprocess.run(
    ["docker", "inspect", "-f", "{{.State.Status}}", container],
    capture_output=True,
    text=True)
    return result


def dockerstart(container, arrayerrors):
    """
        Intenta inicializar un container de docker, 
        previamente chequear su status con dockerstat(container). 
        Llega hasta 5 intentos antes de lanzar un error y cortar ejecucion 
    
    Párametros:
        Container: str
       
    Retorna:
        solo condicionalmente, en caso de que exista un error. 
        error: bool 

    Excepciones:
        Maneja internamente:
            - OSError: errores generales del sistema de archivos.
       
        En todos los casos registra el error en el log y agrega la excepción al array de errores.

    Ejemplos:
        >>> dockerstat('metadata-db', arrayerrors)
    """

    status=dockerstat(container)
    error=False

    try:
        for i in range(5):
            status=dockerstat(container)
            if status.stdout.strip() != "running":
                subprocess.run(["docker", "start", container], check=True)
                sleep(5) #Espera 5 segundos antes de chequear el status nuevamente por que a veces se levantan y caen despues de un rato los containers
            else:
                logging.info(f"Se  inicio el contenedor: {container}")
                break
    except OSError as e:
        logging.error(f"Error al iniciar el contenedor {container}: {e}")
        error=True
        arrayerrors.append(e)

    return error



def dockerstop(container, arrayerrors):
    """
        Intenta parar un container de docker, 
        previamente chequear su status con dockerstat(container). 
        Llega hasta 5 intentos antes de lanzar un error y cortar ejecucion 
   
    Párametros:
        Container:str
       
    Retorna:
        solo condicionalmente, en caso de que exista un error. 
        error: bool 
       
    Excepciones:
        Maneja internamente:
            - OSError: errores generales del sistema de archivos.
       
        En todos los casos registra el error en el log y agrega la excepción al array de errores.

    Ejemplos:
        >>> dockerstop('metadata-db', arrayerrors)
    """

    status=dockerstat(container)
    error=False

    try:
        for i in range(5):
            status=dockerstat(container)
            if status.stdout.strip() == "running":
                subprocess.run(["docker", "stop", container], check=True)
                sleep(5) 
            else:
                logging.info(f"Se freno el contenedor: {container}")
                break
    except OSError as e:
        logging.error(f"Error al frenar  el contenedor {container}: {e}")
        error=True
        arrayerrors.append(e)

    return  error
 

def backupdb(container, user, db, path, name, arraybackups, arrayerrors): 
    """
        Intenta chequear la existencia de docker con dockerexist(), si el mismo existe en el host, 
        intenta chequear que el container de la db tenga el binario pg_dump.
        Si el mismo existe, lo utiliza para realizar un dump de la base de datos indicada. 
        Errores son agregados a arrayerrors y filename del backup  a arraybackups.
    
    Parámetros:
        Container: str
        User: str
        Db: str
        Path: str
        Name: str
        Arraybackups: list
        Arrayerrors: list
       
    Retorna:
        Bool:True o False para indicar si se realizo el backup

    Excepciones:
        Maneja internamente:
            - Exception: errores generales + todos los otros tipos de excepcion
            - FileNotFoundError: si el archivo desapareció antes de eliminarlo.
            - PermissionError: si no hay permisos para borrar el archivo.
            - OSError: errores generales del sistema de archivos.
        En todos los casos registra el error en el log y agrega la excepción al array de errores.
 
    Ejemplos:
        >>> ok=backupdb(container, user, db, 'wiki', 'wiki-backup', arraybackups, arrayerrors)
    """
    
    backup_dir = f'/home/ilafon/Documents/ecoservbu/{path}'
    os.makedirs(backup_dir, exist_ok=True)

    dockerex = dockerexist()

    try:
        if dockerex.returncode == 0:

            # --- chequeo pg_dump ---
            try:
                pgexist = subprocess.run(
                    ["docker", "exec", container, "bash", "-c", "pg_dump --version"],
                    capture_output=True,
                    text=True,
                    check=True
                )
            except Exception as e:
                logging.warning("No hay pg_dump en el sistema")
                arrayerrors.append(e)
                return  False

            # --- si existe pg_dump ---
            if "pg_dump" in pgexist.stdout:

                try:
                    dumpfile = f"{backup_dir}/{name}-{arrayfecha[0]}.dump"

                    with open(dumpfile, "wb") as f:
                        subprocess.run(["docker", "exec", container, "pg_dump", "-U", user, "-F", "c", "-d", db],
                            stdout=f, check=True)
                        logging.info(f"Dump de la base de datos {db} realizado y guardado en {backup_dir}")
                        arraybackups.append(dumpfile)
                        return True

                except (PermissionError, FileNotFoundError, OSError) as e:
                    logging.error(
                        f"Error al escribir el archivo {dumpfile}: {e}")
                    arrayerrors.append(e)
                    return False
                    
    except Exception as e:
        logging.warning("No hay docker en el sistema")
        arrayerrors.append(e)
        return False



def espaciodb(container, user, db):     
    """ 
        Verifica si docker existe dentro del host con dockerexist(), 
        luego entra al container de la db y realiza  una query para obtener el tamaño de la misma en storage.
       
    Parámetros:
        Container: str
        User: str
        Db: str

    Retorna:
        Result: subprocess.CompletedProcess resultado de la ejecucion del comando docker exec (que a su vez ejecuta psql dentro del contenedor)
 
    Excepciones:
       Ninguna

    Ejemplos:
        >>> result=espaciodb(container, user, db)
    """

    dockerex=dockerexist()

    if dockerex.returncode == 0:
        result = subprocess.run( ["docker", "exec", container, "psql", "-U", user, "-d", db, "-tAc", f"SELECT pg_database_size('{db}');"]
                            , capture_output=True, text=True) 
        return result
    else:
        return None


def  wiki(arraybackups, arrayborrados, arrayerrors):
    """  
        Utiliza espaciodb() para calcular el peso de la db, chequea el espacio libre en disco, 
        elimina backups antiguos con borrarpastweek(path, arrayfecha[1], arrayborrados, arrayerrors)
        para liberar espacio.
        Finalmente realiza un dump de la base de datos mediante backupdb(container, user, db, 'wiki', 'wiki-backup', arraybackups, arrayerrors)
       
    Parámetros:
        Arraybackups: list
        Arrayborrados: list
        Arrayerrors: list

    Retorna:
        Nada

    Excepciones:
       Ninguna
 
    Ejemplos:
        >>> wiki(arraybackups, arrayborrados, arrayerrors)
    """

    container='metadata-db'
    user='wikijs'
    db='wikijs'
    result=espaciodb(container, user, db)
    db_size=int(result.stdout.strip().split()[0])
    free = shutil.disk_usage("/").free

    # ---------------------------------------------------------------------------
    # borramos backups anteriores a una semana
    path = '/home/ilafon/Documents/ecoservbu/wiki/wiki-backup-*.dump'

    borrarpastweek(path, arrayfecha[1], arrayborrados, arrayerrors)

    if free > db_size:
        # Hacemos el dump de la db
        ok=backupdb(container, user, db, 'wiki', 'wiki-backup', arraybackups, arrayerrors)
        if ok:
            logging.info(f"Wikijs fue respaldada exitosamente")

        else:
            logging.warning(f"El backup de Wikijs fallo")
        

def forgejo(arraybackups, arrayborrados, arrayerrors): 
    """
        Utiliza espaciodb() para calcular el peso de la db, chequea el espacio libre en disco, 
        elimina backups antiguos con borrarpastweek(path, arrayfecha[1], arrayborrados, arrayerrors),
        para liberar espacio.
        NOTA: En este caso se borran dos veces, ya que tenemos los dumps de la db y los forgejo dump propiamente dichos.
        Realiza un dump de la base de datos mediante backupdb(container, user, db, 'wiki', 'wiki-backup', arraybackups, arrayerrors) 
        Finalmente realiza un dump de forgejo
        agrega los filenames de backups realizados a arraybackups y los de errores a arrayerrors
       
    Parámetros:
        Arraybackups: list
        Arrayborrados: list
        Arrayerrors: list
       
    Retorna:
        Nada. Hay returns para cortar ejecucion de la funcion pero no retorna valores

    Excepciones:
        Maneja internamente:
            - Exception: errores generales + todos los otros tipos de excepcion

        En todos los casos registra el error en el log y agrega la excepción al array de errores.

    Ejemplos:
        >>> forgejo(arraybackups, arrayborrados, arrayerrors)
    """

    backup_dir='/home/ilafon/Documents/ecoservbu/forgejo/' 
    containerdb='metadata-db' 
    user='forgejo' 
    db='forgejo' 
    containerforg='forgejo'
    os.makedirs(backup_dir, exist_ok=True) 

    # tamaño de la DB
    result = espaciodb(containerdb, user, db) 
    db_size = int(result.stdout.strip().split()[0]) 

    # borramos backups anteriores a una semana 
    path = backup_dir + 'forg-backup-*.zip' 
    borrarpastweek(path, arrayfecha[1], arrayborrados, arrayerrors) 
    path = backup_dir + 'fodb-backup-*.dump' 
    borrarpastweek(path, arrayfecha[1], arrayborrados, arrayerrors) 

    dockerex = dockerexist() 
    if dockerex.returncode == 0: 
        err = dockerstop(containerforg, arrayerrors) 
        if not err: 
            try: 
                free = shutil.disk_usage("/").free
                if free > db_size: 
                    # Hacemos el dump de la DB 
                    backupdb(containerdb, user, db, 'forgejo', 'fodb-backup', arraybackups, arrayerrors) 
                    err = dockerstart(containerforg, arrayerrors) 
                    if err: 
                        return 
            except Exception as e: 
                logging.error(f"Error en el dump de la db: {db} de forgejo: {e}") 
                return 
        else:
            return 

        # Hacemos dump de Forgejo propiamente dicho
        result = subprocess.run(["docker", "exec", "forgejo", "du", "-sb", "/data"], capture_output=True, text=True) 
        data_size = int(result.stdout.split()[0])  # Obtenemos el peso de /data ya que es la mayoria del peso del forgejo dump. Split arranca la subcadena del size del resultado del comando anterior

        try: 
            free = shutil.disk_usage("/").free
            if free > data_size: # Aca chequeamos el espacio libre contra el peso de /data en forgejo 
                dump_path = f"/tmp/forg-backup-{arrayfecha[0]}.zip" 
                dump_file = f"forg-backup-{arrayfecha[0]}.zip" 
                subprocess.run(
                    ["docker", "exec", "-u", "git", "forgejo", "sh", "-c", 
                     f"forgejo dump  -file {dump_path}"], 
                    check=True
                ) 
        except Exception as e: 
            logging.error(f"Error en el dump de Forgejo: {e}") 
            arrayerrors.append(e) 
            return 

        try: 
            subprocess.run(["docker", "cp", f"forgejo:{dump_path}", f"{backup_dir}{dump_file}"], check=True)
            logging.info(f"dump de forgejo {dump_file} copiado en {backup_dir}") 
            logging.info(f"Forgejo fue respaldado exitosamente") 
            arraybackups.append(f'{backup_dir}{dump_file}') 
        except Exception as e: 
            logging.error(f"Error al copiar el backup {dump_file} de forgejo en {backup_dir}: {e}")            
            arrayerrors.append(e)
    

def kuma(arraybackups, arrayborrados, arrayerrors): 
    """
        Chequea el espacio ocupado por el volumen _data del container de uptime kuma
        si el tamño del directorio es menor al tamaño libre en disco chequea que doker exista en el host
        frena el container con dockerstop(container, arrayerros)
        genera un tar del volumen como backup.
       
    Parámetros:
        Arraybackups: list
        Arrayborrados: list
        Arrayerrors: list

    Retorna:
        Nada. Hay returns para cortar ejecucion de la funcion pero no retorna valores

    Excepciones:
        Maneja internamente:
            - Exception: errores generales + todos los otros tipos de excepcion
        
        En todos los casos registra el error en el log y agrega la excepción al array de errores.

    Ejemplos:
        >>> kuma(arraybackups, arrayborrados, arrayerrors)
    """

    free = shutil.disk_usage("/").free
    backup_dir = '/home/ilafon/Documents/ecoservbu/kuma/'
    os.makedirs(backup_dir, exist_ok=True)
    container='uptime-kuma'
    dockerex = dockerexist()
    success = False
    
    # Chequea via docker si hay datos apra el backup. Evitando usar sudo
    try:
        size_result = subprocess.run(
            ["docker", "run", "--rm",
             "-v", "ecoserv_kuma-data:/data:ro",
             "alpine",
             "du", "-sb", "/data"],
            capture_output=True,
            text=True,
            timeout=30
        )
        
        if size_result.returncode == 0 and size_result.stdout:
            # Output format: "12345678\t/data"
            dir_size = int(size_result.stdout.strip().split()[0])
        else:
            logging.error(f"Error obteniendo tamaño del volumen: {size_result.stderr}")
            arrayerrors.append("UptimeKuma: Error al obtener tamaño del volumen")
            return
    except subprocess.TimeoutExpired:
        logging.error("Timeout al obtener tamaño del volumen")
        arrayerrors.append("UptimeKuma: Timeout obteniendo tamaño")
        return
    except (ValueError, IndexError) as e:
        logging.error(f"Error parseando tamaño del volumen: {e}, output: {size_result.stdout}")
        arrayerrors.append("UptimeKuma: Error parseando tamaño")
        return
    
    #Realiza el backup si había un volumen.
    if dockerex.returncode == 0:
        result = subprocess.run(
            ["docker", "volume", "inspect", "ecoserv_kuma-data"],
            capture_output=True,
            text=True
        )
        
        if result.returncode == 0:
            # 3. Detiene el servicio para evitar insconsistencias en la copia de con SQLite
            err = dockerstop(container, arrayerrors)
            if err:
                return
            
            try:
                # 4. Borra backups previos sin usar sudo.
                path = '/home/ilafon/Documents/ecoservbu/kuma/kuma-backup-*.tar.gz'
                borrarpastweek(path, arrayfecha[1], arrayborrados, arrayerrors)
                
                tarfile = f"/home/ilafon/Documents/ecoservbu/kuma/kuma-backup-{arrayfecha[0]}.tar.gz"

                if free > dir_size:
                    if os.access(backup_dir, os.W_OK):
                        backup_result = subprocess.run([
                            "docker", "run", "--rm",
                            "-v", "ecoserv_kuma-data:/data:ro",  # Volumen solo lectura.
                            "-v", f"{backup_dir}:/backup",       # DIrectorio destino.
                            "alpine",
                            "tar", "-czf",
                            f"/backup/kuma-backup-{arrayfecha[0]}.tar.gz",
                            "-C", "/data", "."                   # Zip de data
                        ], capture_output=True, text=True, timeout=300, check=False)
                        
                        if backup_result.returncode == 0:
                            success = True
                            logging.info(f"Archivo tar {tarfile} de UptimeKuma realizado")
                            arraybackups.append(tarfile)
                        else:
                            raise Exception(f"Fallo Backup: {backup_result.stderr}")
                    else:
                        raise Exception(f"Sin permisos de escritura en {backup_dir}")
                else:
                    raise Exception(f"Espacio insuficiente en disco. Libre: {free}, Requerido: {dir_size}")
                    
            except subprocess.TimeoutExpired as e:
                logging.error(f"Timeout al crear backup de UptimeKuma: {e}")
                arrayerrors.append("UptimeKuma: Timeout creando backup")
            except Exception as e:
                logging.error(f"Fallo al comprimir el archivo {tarfile}: {e}")
                arrayerrors.append(f"UptimeKuma: {str(e)}")
            finally:
                # 6. Always restart the container
                err = dockerstart(container, arrayerrors)
                if err:
                    return
        else:
            logging.error("Volumen ecoserv_kuma-data no encontrado")
            arrayerrors.append("UptimeKuma: Volumen no encontrado")
            return
    
    if success:
        logging.info(f"UptimeKuma respaldado exitosamente")
    else:
        logging.warning(f"Backup de UptimeKuma no realizado")
   

def message_builder(arraybackups, arrayborrados, arrayerrors):
    """
        Construye el cuerpo del mensaje para notificar sobre los backups realizados, borrados y errores ocurridos.
       
    Parametros:
        - arraybackups: Un Array de backups realizados.
        - arrayborrados: De los borrados.
        - arrayerrors: De errores.
               
    Retorna:
        Un string con el cuerpo de texto para notificar.

    Excepciones:
        Ninguna
 
    Ejemplos:
        >>> message_builder(anArraybackups, anArrayborrados, anArrayerrors)
        
    """

    categoria_array = {
        "BACKUPS":arraybackups,
        "BOBRRADOS":arrayborrados,
        "ERRORES":arrayerrors
    }
        
    body = ""
    for key in categoria_array.keys(): 
        
        body += "--- "+ key  + " ---\n"
        
        for item in categoria_array.get(key):
            body += f"{item}\n"
            body += "---------------\n\n"

    return body.rstrip('\n')


def email(body):
    """
        Recorre los arrays de backups, archivos borrados y errores para generar un reporte y enviarlo por mail
       
    Parametros:
        body: body of the email
               
    Retorna:
        Nada. 

    Excepciones:
        Ninguna
 

    Ejemplos:
        >>> email(aBody)     
    """
    
    #Carga función para usar envs.
    load_dotenv()

    port = os.getenv("EMAIL_PORT")
    smtp_server = os.getenv("EMAIL_SMTP_SERVER")
    sender_email = os.getenv("EMAIL_SENDER_EMAIL")
    receiver_email = os.getenv("EMAIL_RECIEVER_EMAIL")
    password = os.getenv("EMAIL_PASSWORD")

    message = f"Subject: Reporte de backups {arrayfecha[0]}\n\n{body}"
    context = ssl.create_default_context()
    with smtplib.SMTP_SSL(smtp_server, port, context=context) as server:
        server.login(sender_email, password)
        server.sendmail(sender_email, receiver_email, message)


def discord_notification(message):
    """
        Envia una notificación a discord con el mensaje (message), utilizando user, arrobando users y roles definidos como envs.
       
    Parametros:
        message: mensaje a notificar.
               
    Retorna:
        Nada. 

    Excepciones:
        Ninguna
 

    Ejemplos:
        >>> discord_notification("se encuentra caída la VPN") -> RESULTADO: INFRA: @Role, @user1 @user2, backup realizado! se encuentra caída la VPN.
    """
    
    #Carga función para usar envs.
    load_dotenv()
    
    #Asigna variables env requeriadas.
    webhook_url = os.getenv("DISCORD_WEBHOOK_URL")
    role = os.getenv("DISCORD_ROLE_ID")
    users = os.getenv("DISCORD_USERS_ID")
    user = os.getenv("DISCORD_USER")

    # Se arma la norificación para Discord.
    data = {
        "content": str(role) + ", " + str(users) + ", backup realizado! \n" +  message,
        "username": str(user) # Optional: custom username
    }
    
    # Se envía el pedido de POST.
    response = requests.post(
        webhook_url, 
        data=json.dumps(data),
        headers={"Content-Type": "application/json"}
    )
    
    if 200 <= response.status_code < 300:
        logging.info(f"Notificación a Discord enviada exitosamente! Status code: {response.status_code}")
    else:
        logging.error(f"Falló en el envío de la notificación de Discord. Status code: {response.status_code}, Response: {response.content}")


# Configuracion basica de logueo el logging.info nos permite capturar eventos de tipo INFO, warnings y errores 
"""
# logging.info nos permite capturar eventos de tipo INFO, WARNING y ERROR
# filename: ruta del archivo donde se guardan los logs
# level=logging.INFO: define el nivel mínimo de eventos a capturar
# format: define la estructura de cada línea de log (fecha, nivel y mensaje)
"""

logging.basicConfig(

    filename="/home/ilafon/Documents/ecoservbu/backup.log",
    level=logging.INFO,
    format="%(asctime)s - %(levelname)s - %(message)s"
)

"""
Script principal de backups.

Flujo del programa:
1. Inicializa arrays para seguimiento:
    - arraybackups: archivos de backup creados
    - arrayborrados: archivos eliminados por antigüedad
    - arrayerrors: errores ocurridos durante la ejecución

2. Define las opciones de backup disponibles:
    1: Wiki.js
    2: Forgejo
    3: Uptime Kuma
    4: Todos (ejecuta 1, 2 y 3)

3. Determina la opción a ejecutar:
    - PRIORIDAD 1: si se pasó un argumento numérico por sys.argv (ej. ejecución por cron)
    - PRIORIDAD 2: si no hay argumento, pide input interactivo

4. Ejecuta la opción seleccionada y genera los backups correspondientes.

5. Envía un reporte por email con los arrays de backups, borrados y errores usando la función email().

Parámetros:
    Ninguno (usa arrays internos compartidos)

Retorna:
    Nada

Excepciones:
    Maneja internamente las excepciones de cada función llamada
    (Wiki, Forgejo, Kuma, email) y registra errores en arrayerrors

Ejemplo de ejecución:
    $ python3 backup.py 4
    >>> ejecuta todos los backups y envía reporte por email
"""

# Array con fecha de hoy y inicio de semana
arrayfecha = getfecha()

arrayborrados = []
arraybackups = []
arrayerrors = []

opciones = {
    1: lambda: wiki(arraybackups, arrayborrados, arrayerrors),
    2: lambda: forgejo(arraybackups, arrayborrados, arrayerrors),
    3: lambda: kuma(arraybackups, arrayborrados, arrayerrors),
    4: lambda: (
        wiki(arraybackups, arrayborrados, arrayerrors),
        forgejo(arraybackups, arrayborrados, arrayerrors),
        kuma(arraybackups, arrayborrados, arrayerrors)
    )
}


# --- PRIORIDAD 1:  sys.argv valor de argumento pasado por cron para ejecuciones no interactivas
if len(sys.argv) > 1:
        try:
            clave = int(sys.argv[1])
        except:
            clave = 4
        opcion = clave

else:
    # --- PRIORIDAD 2: pedir por input si no vino nada por sys.argv
    opcion = input("Ingrese opcion 1-4 1: Wiki, 2: Forgejo, 3: Uptime-kuma, 4: Todos. Default = 4  ")
    if opcion == '':
        opcion=4
    else:
        try:
            opcion = int(opcion)
        except:
            opcion=0
        while ((opcion <1) or (opcion >4)): 
            print(f"Ingrese una opcion valida")
            try:
                opcion = int(input("Ingrese opcion 1-4 1: Wiki, 2: Forgejo, 3: Uptime-kuma, 4: Todos. Default = 4"))
            except:
                opcion=0
if opcion in opciones:
    opciones[opcion]()
else:
    opciones[4]()

#Texto info for notifications.
body =  message_builder(arraybackups, arrayborrados, arrayerrors)

#Send notifications.
email(body)
discord_notification(body)

