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

Las ocho tiendas están activas en [stores.yaml](src/extraction/stores.yaml). El límite se aplica por consulta, incluida la de control.

## Operación de Landing

El Job price_monitor_extraction usa GitHub main y la tarea Serverless 01_scraping_ecommerce. Antes del primer Run now, integrar la rama feature/landing-ocho-tiendas en main y sincronizar la carpeta Git de Databricks. El script nuevo reconoce --job-run-id. El entorno v6 usa el requirements.txt de la carpeta Git del Workspace.

El horario diario de las 06:00 de Buenos Aires queda pausado. El Job ejecuta un único scraper secuencial. Usa detalle completo donde el conector lo admite. VTEX y Shopify conservan la respuesta de catálogo. Los topes internos de paginación siguen vigentes.

| Parámetro del Job | Valor inicial | Uso |
|---|---|---|
| tiendas | todas | También admite nombres separados por coma, por ejemplo dexter,stockcenter |
| limite | 0 | Sin recorte adicional por búsqueda |
| max_detalle | 0 | Sin recorte adicional por tienda |
| salida | /Volumes/bootcamp/landing/price_monitor | Raíz de producción |
| nivel | INFO | Nivel de logging |

El Job tiene cero reintentos automáticos de la tarea completa. Los reintentos HTTP transitorios se mantienen. Si falla el catálogo de una tienda, no se publica su JSONL y se continúa con las demás. Para reprocesar solo las fallidas, crear una nueva ejecución manual con el parámetro tiendas limitado a sus nombres normalizados, separados por comas. Repair run de esta tarea puede volver a procesar todas las tiendas.

El detalle es opcional. Si una ficha falla, el registro de catálogo se conserva con detalle nulo. El resumen por tienda registra detalles_solicitados, detalles_fallidos, detalles_omitidos, pausa_detalle y errores_detalle. Tras tres errores de detalle consecutivos o un HTTP 429 persistente, se suspenden detalles nuevos para esa tienda. Un lote ok puede tener tiendas_con_detalle_incompleto. La marca .ready confirma la publicación del archivo, no la cobertura de fichas.

En Jobs & Pipelines → Runs → Details, copiar Job run ID. Para confirmar el reintento, revisar el selector de intentos y Launched by o consultar la CLI. El primer attempt_number es 0. En el log de cada Task run ID buscar Inicio lote para relacionarlo con los archivos. Un mismo Job run ID puede incluir reparaciones y varias tareas.

~~~powershell
databricks jobs get-run 1102968419758180 --include-history -p dev -o json
databricks jobs get-run-output 387318070882969 -p dev -o json
~~~

La primera línea de inicio en los logs incluye el lote y el job_run_id. El resumen al finalizar está en _corridas/corrida_YYYYMMDD_HHMMSS_IDLOTE.json. Incluye las rutas de archivos exitosos, conteos por consulta, tiempos y errores. Si se interrumpe el proceso antes del cierre, buscar el lote en los logs y revisar las marcas por tienda. Cada JSONL mantiene corrida_id y las 15 columnas originales.

Consulta opcional desde SQL para localizar lotes sin abrir los archivos de productos, una vez finalizada la primera corrida:

~~~sql
SELECT job_run_id, id_lote, corrida_id, fecha_ingesta, estado, total
FROM read_files(
  '/Volumes/bootcamp/landing/price_monitor/_corridas/corrida_*.json',
  format => 'json', multiLine => true
)
ORDER BY fecha_ingesta DESC;
~~~

Los ocho históricos originales siguen en la raíz por compatibilidad con los notebooks. _historico_inicial/indice.json referencia sus ubicaciones y tamaños. Excluir también _ensayo, _pruebas y _corridas de la ingesta de productos. Las carpetas por fecha se crean al publicar cada tienda.

## Contrato de Landing

La raíz por defecto es `landing/` en local y `/Volumes/bootcamp/landing/price_monitor/` en Databricks. El modo externo guarda una copia local y publica por SDK con autenticación unificada.

Cada lote comparte un sufijo aleatorio de ocho caracteres. Cada tienda usa su propio inicio en hora argentina. Ejemplo de archivo publicado en el Volume:

~~~text
opensports/fecha=2027-01-01/opensports_20270101_060000_a8f29c31.jsonl
opensports/fecha=2027-01-01/opensports_20270101_060000_a8f29c31.jsonl.ready
_corridas/corrida_20270101_060000_a8f29c31.json
~~~

La futura ingesta debe verificar la marca .ready y el tamaño remoto, excluir pruebas y metadatos y tratar por separado los archivos históricos de la raíz. El notebook exploratorio actual sigue apuntando a archivos históricos. Un reintento completo genera otro lote, incluso para tiendas que ya habían tenido éxito.
