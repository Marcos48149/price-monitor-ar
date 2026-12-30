# Convenciones del proyecto price-monitor-ar

Este documento registra la organización y el flujo de trabajo acordados para el proyecto, de modo que el contexto viaje con el repositorio y no dependa de una sesión de chat.

## Estado actual

- Repositorio: `https://github.com/Marcos48149/price-monitor-ar` (rama `main`, público).
- Git folder en Databricks: ID `335677746483412`, ruta `/Users/marcosgomez48149@gmail.com/price-monitor-ar`, rama `main`.
- Entorno Databricks: `https://dbc-ec8d3bdc-0b8d.cloud.databricks.com`, perfil CLI `price-monitor-ar`.
- Catálogo Unity Catalog: `bootcamp`, con esquemas `landing` y `bronze`, y volumen `bootcamp.landing.price_monitor` donde llegan los JSONL del scraper de precios.
- La tabla física `bootcamp.bronze.tiendas_productos` existe en Unity Catalog. Se eliminó la celda de prueba que la creaba dentro de `bronce_monitor`, pero la tabla en el catálogo no fue eliminada.

## Taxonomía de carpetas

```text
price-monitor-ar/
├── docs/                       # Documentación de negocio y convenciones
└── src/
    ├── ddl/
    │   └── 00_setup_monitor    # Bootstrap transversal (catálogo, esquemas, volumen)
    │   ├── bronze/             # DDL de tablas bronze
    │   ├── silver/             # DDL de tablas silver
    │   └── gold/               # DDL de tablas gold
    ├── etl/
    │   ├── bronze/             # Transformaciones bronze
    │   ├── silver/             # Transformaciones silver
    │   └── gold/               # Transformaciones gold
    └── views/
        ├── bronze/             # Views de exposición bronze
        ├── silver/             # Views de exposición silver
        └── gold/               # Views de exposición gold
```

El criterio es una matriz de **tipo de objeto × capa del medallion**: separa la definición de tablas (`ddl`), la transformación de datos (`etl`) y la exposición (`views`), y dentro de cada una respeta el linaje `bronze → silver → gold`.

### Decisiones y su motivo

- `00_setup_monitor` vive en la **raíz de `src/ddl/`**, no dentro de `bronze/`. Su alcance cruza capas: crea el catálogo `bootcamp`, el esquema `landing`, el esquema `bronze` y el volumen `price_monitor`, que alimentan a todas las capas. El prefijo `00_` indica que se ejecuta antes que cualquier otro DDL. Si en el futuro aparecen más scripts de aprovisionamiento, se agrupan en `src/ddl/_bootstrap/`.
- `src/ddl/{bronze,silver,gold}/` contiene únicamente DDL de las tablas de cada capa.
- `src/etl/bronze/bronce_monitor` es hoy un cuaderno de exploración y estandarización de códigos de producto sobre los JSONL de `landing`. Se eliminó de él la celda de prueba `DROP TABLE / CREATE OR REPLACE TABLE bootcamp.bronze.tiendas_productos`. El DDL definitivo de esa tabla debe crearse por separado en `src/ddl/bronze/`.
- `docs/Decisiones_de_Negocio.md` documenta la regla de negocio para estandarizar códigos de producto; permanece fuera de `src/` porque es documentación, no código ejecutable.
- **Todo en minúsculas** en nombres de carpetas y archivos. Windows es insensible a mayúsculas y Databricks (Linux) es sensible: mezclar `DDL` y `bronze` genera rutas divergentes entre local y workspace.
- Git no versiona directorios vacíos. Cada hoja sin contenido lleva un `.gitkeep`; se elimina cuando entra un notebook real.

## Orden de ejecución

1. `src/ddl/00_setup_monitor` (infraestructura compartida).
2. DDL por capa: `bronze → silver → gold`.
3. ETL por capa: `bronze → silver → gold`.
4. Views por capa: `bronze → silver → gold`.

El orden se declara en jobs o en un Asset Bundle (`databricks.yml`), nunca se infiere del orden alfabético de las carpetas.

## Flujo local ↔ GitHub ↔ Databricks

**GitHub `main` es la única fuente de verdad.** Se edita en un solo lado, se hace `commit` + `push`, y el otro lado baja los cambios. Editar en ambos lados sin sincronizar produce conflictos.

```bash
# En el clon local
git pull origin main
# ... editar ...
git add -A && git commit -m "<mensaje>" && git push origin main

# Sincronizar el Git folder de Databricks con main
databricks repos update 335677746483412 --branch main --profile price-monitor-ar
```

Si se trabaja directo en un notebook del Git folder de Databricks: primero *Commit & Push* desde la UI de Databricks y después `git pull` en local.

### Gotchas conocidos

- Databricks puede inyectar automáticamente una cabecera de metadata en notebooks `.py` al materializarlos:

  ```python
  # /// script
  # [tool.databricks.environment]
  # environment_version = "6"
  # ///
  ```

  Eso cuenta como cambio local y hace que `repos update` falle con `Conflict pulling from remote`. Antes de forzar, exportar el objeto con `databricks workspace export --format SOURCE` y compararlo con `diff` contra el archivo del commit; si la única diferencia es esa cabecera autogenerada, no hay trabajo propio en riesgo. Solo entonces alinear con `databricks repos update 335677746483412 --branch main --dangerously-force-discard-all --profile price-monitor-ar`.
- No usar `databricks workspace import-dir` como flujo de sincronización habitual: elimina la extensión de los notebooks (`.py`, `.sql`). Sirve únicamente para migraciones puntuales.
- En Git Bash (MSYS), al usar `MSYS_NO_PATHCONV=1` para rutas de Databricks (`/Users/...`), el argumento `--file` de `workspace export` debe ir con formato Windows (`C:/...`).

## Configuración en una máquina nueva

1. Clonar `https://github.com/Marcos48149/price-monitor-ar.git`.
2. Instalar la CLI de Databricks: `winget install --id Databricks.DatabricksCLI --exact`.
3. Autenticar: `databricks auth login --profile price-monitor-ar --host "https://dbc-ec8d3bdc-0b8d.cloud.databricks.com"`.
   - El flujo con `--use-device-code` no está habilitado en este host; se usa OAuth por browser.
   - Si el binario no está en el PATH de Git Bash, invocarlo por ruta completa bajo `%LOCALAPPDATA%\Microsoft\WinGet\Packages\Databricks.DatabricksCLI_Microsoft.Winget.Source_8wekyb3d8bbwe\databricks.exe`.
4. Autenticar GitHub con la cuenta `Marcos48149`: `gh auth login` (necesario para `git push`).
