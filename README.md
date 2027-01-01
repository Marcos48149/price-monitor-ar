# price-monitor-ar

El proyecto compara precios de tiendas deportivas argentinas. La extracción escribe en Landing. Las consultas exploratorias y los objetos del Lakehouse se organizan según las [convenciones](docs/CONVENCIONES.md).

## Desarrollo local

Desde la raíz del repositorio en PowerShell, usá Python 3.10 o superior.

~~~powershell
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r src/extraction/requirements.txt
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
~~~

Las pruebas simulan tiendas y almacenamiento. Si una tienda requiere navegador, instalá Chromium con el mismo intérprete mediante `-m playwright install chromium`.

~~~powershell
.\.venv\Scripts\python.exe src/extraction/scraper.py --modo red --tiendas opensports
.\.venv\Scripts\python.exe src/extraction/scraper.py --tiendas opensports --max 1 --salida landing/ensayo
~~~

Solo Opensports está activa en [stores.yaml](src/extraction/stores.yaml). El límite se aplica por consulta, incluida la de control.

## Configuración manual en Databricks

Una vez publicada la rama, configurá el Job price_monitor_extraction desde Jobs & Pipelines. Elegí Git remoto, este repositorio y la rama publicada. Usá main después de integrar los cambios.

- Creá la tarea 01_scraping_ecommerce de tipo Python script con la ruta relativa `src/extraction/scraper.py`.
- Elegí Serverless y agregá al entorno las dependencias de [requirements.txt](src/extraction/requirements.txt) aplicables a Linux. Playwright requiere además Chromium y sus bibliotecas para las consultas con navegador. Verificá su disponibilidad antes de depender de esa ruta.
- Mantené la programación pausada. Probá cada juego de parámetros por separado y revisá los logs antes de avanzar.

~~~json
["--entorno","databricks","--modo","red","--tiendas","opensports"]
~~~

~~~json
["--entorno","databricks","--modo","escritura"]
~~~

~~~json
["--entorno","databricks","--modo","extraer","--tiendas","opensports","--max","1","--salida","/Volumes/bootcamp/landing/price_monitor/_ensayo"]
~~~

La primera prueba consulta la portada. La segunda escribe y verifica un archivo de texto en _pruebas usando la identidad del Job. La tercera guarda una muestra aislada. La ejecución real requiere acceso a la red, lectura y escritura en el Volume y autenticación del SDK.

## Contrato de Landing

La raíz por defecto es `landing/` en local y `/Volumes/bootcamp/landing/price_monitor/` en Databricks. El modo externo guarda una copia local y publica por SDK con autenticación unificada.

Cada lote comparte un sufijo aleatorio de ocho caracteres. Cada tienda usa su propio inicio en hora argentina. Ejemplo de archivo publicado en el Volume:

~~~text
opensports/fecha=2027-01-01/opensports_20270101_060000_a8f29c31.jsonl
opensports/fecha=2027-01-01/opensports_20270101_060000_a8f29c31.jsonl.ready
_corridas/corrida_20270101_060000_a8f29c31.json
~~~

La futura ingesta debe verificar la marca .ready y el tamaño remoto, excluir pruebas y metadatos y tratar por separado los archivos históricos de la raíz. El notebook exploratorio actual sigue apuntando a archivos históricos. Un reintento completo genera otro lote, incluso para tiendas que ya habían tenido éxito.
