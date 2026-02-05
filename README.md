# Backup Automático de Servicios

Este script automatiza la realización de backups de los servicios Wiki.js, Forgejo y Uptime Kuma (totalidad de los servicios de la unidad, por el momento), incluyendo:
- Dump de bases de datos PostgreSQL dentro de contenedores Docker.
- Backup de volúmenes de Docker y datos de Forgejo.
- Eliminación de backups antiguos automáticamente.
- Envío de reportes por email con estado de backups, archivos eliminados y errores.

## Requisitos

- Python 3
- Docker 
- Permisos de escritura en /home/admin/backups
- Configuración SMTP (Gmail u otro proveedor) para envío de reportes

### Dependencias de Python

- datetime (date, timedelta, datetime)
- os
- glob
- sys
- subprocess
- shutil
- time (sleep)
- logging
- smtplib
- ssl

## Estructura de directorios

/home/admin/backups/
  - wiki/            # Dumps de DB Wiki.js (.dump)
  - forgejo/         # Dumps de Forgejo (.dump) y backups de su DB (.zip)  
  - kuma/            # Tar.gz del volumen de Uptime Kuma (_data)

## Flujo de ejecucion 

1. Inicializa arrays de seguimiento: backups, borrados, errores
2. Chequea existencia de Docker y contenedores necesarios
3. Elimina backups antiguos (> 1 semana)
4. Realiza dumps de bases de datos y backups de contenedores
5. Genera reporte por email con estado de la ejecución

## Ejemplos

### Ejecución manual interactiva
$ python3 backup.py
#### NOTA: En caso de presionar enter sin ingresar opcion automaticamente se selecciona la opcion 4

### Ejecución Manual automática (opción 4 = todos)
$ python3 backup.py 4

### Configuración de cron para ejecución semanal (opcion 4 = todos)
0 2 * * 5 /usr/bin/python3 /home/admin/backups/backup.py 4



## Configuracion

# Configuración a revisar antes de usar
### TO DO: archivo env para variables y vault para secrets. Las passwords en codigo son passwords genericas de prueba



