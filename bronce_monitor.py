# Databricks notebook source
# MAGIC %md
# MAGIC # Explorando datos de la tienda DASH DEPORTES

# COMMAND ----------

# MAGIC %sql
# MAGIC select * from read_files('/Volumes/bootcamp/landing/price_monitor/dash.jsonl',
# MAGIC format => 'json',
# MAGIC   pathGlobFilter => '*.jsonl')
# MAGIC limit 10

# COMMAND ----------

# MAGIC %sql
# MAGIC DROP TABLE IF EXISTS bootcamp.bronze.tiendas_productos;
# MAGIC
# MAGIC -- Crear tabla leyendo el json 
# MAGIC CREATE OR REPLACE TABLE bootcamp.bronze.tiendas_productos AS
# MAGIC SELECT *,
# MAGIC        current_timestamp()  AS fecha_carga,
# MAGIC        _metadata.file_name  AS archivo_origen,
# MAGIC        _metadata.file_path  AS ruta_origen
# MAGIC FROM read_files(
# MAGIC   '/Volumes/bootcamp/landing/price_monitor/dash.jsonl',
# MAGIC   format => 'json'
# MAGIC );
# MAGIC
# MAGIC

# COMMAND ----------

# MAGIC %sql
# MAGIC DESCRIBE bootcamp.bronze.tiendas_productos 

# COMMAND ----------

# MAGIC %sql
# MAGIC select *
# MAGIC from bootcamp.bronze.tiendas_productos
# MAGIC where url = 'https://www.dashdeportes.com.ar/botines-puma-borussia-tt-futbol-hombre-961-0780/p' 

# COMMAND ----------

# MAGIC %sql
# MAGIC SELECT marca,schema_of_json(raw) 
# MAGIC FROM bootcamp.bronze.tiendas_productos
# MAGIC LIMIT 10

# COMMAND ----------

# MAGIC %sql
# MAGIC with extraccion_codigo as (
# MAGIC   SELECT
# MAGIC    coalesce( 
# MAGIC     nullif(
# MAGIC       regexp_extract(get_json_object(raw, '$.description'), '(?iu)c[oó]digo:\s*([^\"<.]+)', 1),
# MAGIC       ''
# MAGIC     )
# MAGIC     ) AS codigo_producto
# MAGIC   FROM
# MAGIC     bootcamp.bronze.tiendas_productos
# MAGIC )
# MAGIC select
# MAGIC   count(*) as total_codigo,
# MAGIC   count_if(codigo_producto is null) as codigos_nulos,
# MAGIC   round(count_if(codigo_producto is null) * 100.0 / count(*), 2) as porcentaje_nulos
# MAGIC from
# MAGIC   extraccion_codigo

# COMMAND ----------

# MAGIC %sql
# MAGIC WITH extraccion_codigo (
# MAGIC   SELECT
# MAGIC     raw,
# MAGIC     url,
# MAGIC     lower(marca) as marca,
# MAGIC          
# MAGIC         regexp_extract(get_json_object(raw, '$.description'), '(?iu)c[oó]digo:\s*([^\"<.]+)', 1) AS codigo_producto
# MAGIC   FROM
# MAGIC     bootcamp.bronze.tiendas_productos
# MAGIC ),
# MAGIC limpieza_codigo as (
# MAGIC   SELECT
# MAGIC     marca,
# MAGIC     url,
# MAGIC     
# MAGIC     nullif( 
# MAGIC     replace(regexp_replace(codigo_producto, '[-/]', ''),' ',''),
# MAGIC     ''
# MAGIC      ) as codigo_limpio
# MAGIC   FROM
# MAGIC     extraccion_codigo
# MAGIC ),
# MAGIC estandarizacion_codigo as (
# MAGIC   select marca, codigo_limpio,
# MAGIC
# MAGIC   case
# MAGIC       when length(marca) = 2 then upper(CONCAT(SUBSTRING(marca, 1, 2), "-", trim(codigo_limpio)))
# MAGIC       when
# MAGIC         upper(marca) rlike '^([A-Za-z]{2})\\s'
# MAGIC       then
# MAGIC         upper(concat(trim(substring(marca, 1, 2)), "-", trim(codigo_limpio)))
# MAGIC       else upper(CONCAT(SUBSTRING(marca, 1, 3), "-", trim(codigo_limpio)))
# MAGIC     end as codigo_estandarizado,
# MAGIC     url
# MAGIC
# MAGIC   FROM
# MAGIC     limpieza_codigo
# MAGIC )
# MAGIC
# MAGIC SELECT
# MAGIC   marca,
# MAGIC   codigo_limpio,
# MAGIC   codigo_estandarizado,
# MAGIC   url
# MAGIC FROM
# MAGIC   estandarizacion_codigo
# MAGIC where marca = 'puma'
# MAGIC

# COMMAND ----------

# MAGIC %md
# MAGIC # Explorando datos de la tienda Dexter

# COMMAND ----------

# MAGIC %sql
# MAGIC select  get_json_object(raw, '$.html') as html,* 
# MAGIC from read_files('/Volumes/bootcamp/landing/price_monitor/dexter.jsonl',
# MAGIC format => 'json',
# MAGIC   pathGlobFilter => '*.jsonl')
# MAGIC where consulta = "zapatillas"

# COMMAND ----------

# MAGIC %sql
# MAGIC with extrac_html as (
# MAGIC   select
# MAGIC     url,
# MAGIC     get_json_object(raw, '$.attrs') as html,
# MAGIC     lower(regexp_extract(get_json_object(raw, '$.html'), 'item_brand":"([^\"]+)', 1)) as marca
# MAGIC   from
# MAGIC     read_files(
# MAGIC       '/Volumes/bootcamp/landing/price_monitor/dexter.jsonl',
# MAGIC       format => 'json',
# MAGIC       pathGlobFilter => '*.jsonl'
# MAGIC     )
# MAGIC ),
# MAGIC extraer_codigo as (
# MAGIC   select
# MAGIC     url,
# MAGIC     marca,
# MAGIC     regexp_replace(regexp_extract(html, 'data-pid\":\"([^\"]+)', 1),'-','') as codigo
# MAGIC   from
# MAGIC     extrac_html
# MAGIC ),
# MAGIC limpiar_codigo as (
# MAGIC   select
# MAGIC     marca,
# MAGIC     case 
# MAGIC     when marca = 'olympikus' then substring(codigo,4,8)
# MAGIC     when marca = '47 street' then substring(codigo,4)
# MAGIC     when marca = 'atomik' then left(substring(codigo,3), length(substring(codigo, 3))- 2)
# MAGIC     when marca = 'x-trust' then substring(codigo, 4)
# MAGIC     when marca = 'skechers' then substring(codigo, 4)
# MAGIC     
# MAGIC     else substring(codigo,3) end as codigo_limpio,
# MAGIC     url
# MAGIC   from
# MAGIC     extraer_codigo
# MAGIC )
# MAGIC
# MAGIC select 
# MAGIC   marca,
# MAGIC   codigo_limpio,
# MAGIC   url
# MAGIC from
# MAGIC   limpiar_codigo
# MAGIC --where marca = 'xpirit' --and codigo_limpio = '40714701'  
# MAGIC

# COMMAND ----------

# MAGIC %md
# MAGIC # Explorando datos de Digital Sport

# COMMAND ----------

# MAGIC %sql
# MAGIC select 
# MAGIC   *
# MAGIC from read_files('/Volumes/bootcamp/landing/price_monitor/digital_sport.jsonl',
# MAGIC format => 'json'
# MAGIC
# MAGIC )

# COMMAND ----------

# MAGIC %sql
# MAGIC with extraccion_codigo as (
# MAGIC   select
# MAGIC     trim(REGEXP_EXTRACT(get_json_object(raw, '$.html'), 'data-brand=\\\"([^\\\"]+)', 1)) AS marca,
# MAGIC     regexp_extract(get_json_object(raw, '$.html'), 'data-sku=\\\"([^\\\"]+)', 1) as codigo,
# MAGIC     url
# MAGIC   from
# MAGIC     read_files('/Volumes/bootcamp/landing/price_monitor/digital_sport.jsonl', format => 'json')
# MAGIC ),
# MAGIC limpieza_codigo as (
# MAGIC   select
# MAGIC     marca,
# MAGIC     case 
# MAGIC     when marca = 'reebok' and codigo like 'RBK%' then substring(codigo,4) 
# MAGIC
# MAGIC     else codigo
# MAGIC     end as codigo_limpio,
# MAGIC     url 
# MAGIC   from
# MAGIC     extraccion_codigo
# MAGIC ),
# MAGIC estandarizacion_codigo as (
# MAGIC   select
# MAGIC     marca,
# MAGIC     codigo_limpio,
# MAGIC     case
# MAGIC       when length(marca) = 2 then upper(concat(substring(marca, 1, 2), "-", codigo_limpio))
# MAGIC       when
# MAGIC         upper(marca) rlike '^([A-Za-z0-9]{2})\\s'
# MAGIC       then
# MAGIC         upper(concat(trim(substring(marca, 1, 2)), "-", codigo_limpio))
# MAGIC       else upper(concat(substring(marca, 1, 3), '-', codigo_limpio))
# MAGIC     end as codigo_estandarizado,
# MAGIC     url
# MAGIC   from
# MAGIC     limpieza_codigo
# MAGIC )
# MAGIC select
# MAGIC   distinct marca
# MAGIC   --codigo_limpio,
# MAGIC   --codigo_estandarizado,
# MAGIC   url
# MAGIC from
# MAGIC   estandarizacion_codigo
# MAGIC --where marca = 'reebok'

# COMMAND ----------

# MAGIC %md
# MAGIC # Explorando datos de Open Sport

# COMMAND ----------

# MAGIC %sql
# MAGIC select * 
# MAGIC from read_files('/Volumes/bootcamp/landing/price_monitor/opensports.jsonl',
# MAGIC format => 'json')
# MAGIC

# COMMAND ----------

# MAGIC %sql
# MAGIC select 
# MAGIC regexp_extract(
# MAGIC   get_json_object(detalle, '$.atributos'),
# MAGIC   'Marca\":\s*\"([^\"]+)',
# MAGIC   1
# MAGIC ) as marca_real,
# MAGIC
# MAGIC regexp_extract(
# MAGIC   get_json_object(detalle, '$.atributos'),
# MAGIC   'SKU\":\s*\"([^\"]+)',
# MAGIC   1
# MAGIC ) as codigo,
# MAGIC url
# MAGIC
# MAGIC from read_files('/Volumes/bootcamp/landing/price_monitor/opensports.jsonl',
# MAGIC format => 'json')
# MAGIC

# COMMAND ----------

# MAGIC %sql
# MAGIC with limpieza as (
# MAGIC select 
# MAGIC     regexp_extract(
# MAGIC       get_json_object(detalle, '$.atributos'),
# MAGIC       'Marca\":\s*\"([^\"]+)',
# MAGIC       1
# MAGIC     ) as marca_real,
# MAGIC     upper(regexp_replace( 
# MAGIC           regexp_extract(
# MAGIC             get_json_object(detalle, '$.atributos'),
# MAGIC             'SKU\":\s*\"([^\"]+)', 1 ),'-','')) as codigo,
# MAGIC       url
# MAGIC
# MAGIC from read_files('/Volumes/bootcamp/landing/price_monitor/opensports.jsonl',
# MAGIC     format => 'json')
# MAGIC     ),
# MAGIC
# MAGIC estandarizacion as (
# MAGIC   select *, 
# MAGIC   case 
# MAGIC       when marca_real = 'Atomik' and startswith( codigo, 'ATO-')
# MAGIC       then regexp_replace(codigo,'^ATO-','')
# MAGIC
# MAGIC   when marca_real = 'Atomik' and startswith( codigo, 'ATOM-')
# MAGIC       then regexp_replace(codigo,'^ATOM-','')
# MAGIC
# MAGIC     when upper(marca_real) rlike '^([A-Za-z0-9]{2})\\s' then 
# MAGIC       upper(concat(trim(substring(marca_real,1,2)),'-',codigo))
# MAGIC     
# MAGIC     else  upper(concat(substring(marca_real,1,3) ,'-',codigo)) end as codigo_estandarizado
# MAGIC   from limpieza 
# MAGIC )
# MAGIC
# MAGIC select marca_real, codigo, codigo_estandarizado, url
# MAGIC from estandarizacion
# MAGIC --where marca_real = 'Atomik' 
# MAGIC --and codigo = 'ATOM-343851BBCN'
# MAGIC --where codigo rlike '[-*]'

# COMMAND ----------

# MAGIC %md
# MAGIC # Explorando datos de Solo Deportes

# COMMAND ----------

# MAGIC %sql
# MAGIC select
# MAGIC  *
# MAGIC from read_files('/Volumes/bootcamp/landing/price_monitor/solodeportes.jsonl',
# MAGIC format => 'json'
# MAGIC )
# MAGIC limit 100

# COMMAND ----------

# MAGIC %sql
# MAGIC --<img[^>]*class="brand"[^>]*alt="([^"]+)"
# MAGIC with extraccion as ( 
# MAGIC     select
# MAGIC         regexp_extract( 
# MAGIC          get_json_object(raw, '$.html'),  '<img[^>]*alt=\\\"([^\\\"]+)\\\"[^>]*class=\\\"brand\\\"', 1) as marca,
# MAGIC          regexp_extract(
# MAGIC             get_json_object(raw, '$.html'),
# MAGIC                 r'data-product-sku="([^"]+)"',    --data-product-sku=\"3950238187ZWC4A\" 
# MAGIC                     1
# MAGIC                 ) AS codigo,
# MAGIC         url 
# MAGIC
# MAGIC     from read_files('/Volumes/bootcamp/landing/price_monitor/solodeportes.jsonl',
# MAGIC     format => 'json'
# MAGIC         )
# MAGIC )
# MAGIC
# MAGIC select * 
# MAGIC from extraccion
# MAGIC --where codigo rlike '[-*]' 

# COMMAND ----------

# MAGIC %sql
# MAGIC with extraccion as ( 
# MAGIC     select
# MAGIC         trim( 
# MAGIC         lower(regexp_extract( 
# MAGIC          get_json_object(raw, '$.html'),  '<img[^>]*alt=\\\"([^\\\"]+)\\\"[^>]*class=\\\"brand\\\"', 1)
# MAGIC          )) as marca,
# MAGIC
# MAGIC          regexp_extract(
# MAGIC             get_json_object(raw, '$.html'),
# MAGIC                 r'data-product-sku="([^"]+)"',    --data-product-sku=\"3950238187ZWC4A\" 
# MAGIC                     1
# MAGIC                 ) AS codigo,
# MAGIC         url 
# MAGIC
# MAGIC     from read_files('/Volumes/bootcamp/landing/price_monitor/solodeportes.jsonl',
# MAGIC     format => 'json'
# MAGIC         )
# MAGIC ),
# MAGIC
# MAGIC limpieza_codigo AS ( 
# MAGIC
# MAGIC select marca,
# MAGIC     case
# MAGIC     
# MAGIC        when marca = 'adidas' or marca ='adidas originals' or marca = 'adidas performance' or marca = 'adidas sportswear' then left(substring(codigo,7), length(substring(codigo,7)) - 3)
# MAGIC        when marca like 'nike%' then substring(codigo,7)
# MAGIC        when marca ='jordan' then substring(codigo,7)
# MAGIC        when marca = 'puma' then regexp_replace(codigo, '^.{6}(.{6})0', '\$1')
# MAGIC        when marca = 'kappa' then substring(codigo,5)
# MAGIC        when marca = 'topper' then left(substring(codigo, 8), length(substring(codigo,8))-3)
# MAGIC        when marca ='atomik' then left(substring(codigo, 5), length(substring(codigo,5))-2)
# MAGIC        when marca = 'head' then substring(codigo, 6)
# MAGIC        when marca = 'john foos' then left(substring(codigo, 7), length(substring(codigo,7))-3)
# MAGIC        when marca like 'fila%' then substring(codigo, 6)
# MAGIC        when marca = '47 street' then substring(codigo,7)
# MAGIC        when marca = 'reebok' then substring(codigo, 6)
# MAGIC        when marca = 'addnice' then substring(codigo, 6)
# MAGIC        when marca = 'new balance' then substring(codigo,6)
# MAGIC        when marca = 'asics' then substring(codigo,5)
# MAGIC        when marca = 'skechers' then substring(codigo,7)
# MAGIC        when marca = 'diadora' then substring(codigo,6)
# MAGIC        when marca = 'lacoste' then substring(codigo, 6)
# MAGIC        when marca = 'vans' then substring(codigo, 7)
# MAGIC        when marca = 'on' then substring(codigo, 6)
# MAGIC        when marca = 'converse' then substring(codigo, 7)
# MAGIC        when marca = 'montagne' then substring(codigo, 6)
# MAGIC        when marca = 'flash' then substring(codigo, 7)
# MAGIC        when marca = 'under armour' then substring(codigo, 6)
# MAGIC        when marca = 'everlast' then substring(codigo,9 )
# MAGIC
# MAGIC        else codigo
# MAGIC        end as codigo_limpio,
# MAGIC        url
# MAGIC        
# MAGIC from extraccion 
# MAGIC --where marca = 'everlast' superga pony, asicstiger, vairo,gilbert,one step,bullpadel,joma ,follow fit,saucony,361°, columbia,le coq sportif,hoka,cotton foot
# MAGIC )
# MAGIC
# MAGIC select marca, codigo_limpio,url 
# MAGIC from limpieza_codigo
# MAGIC where marca like 'nike%' AND codigo_limpio = 'HJ9198003'
# MAGIC --AND codigo_limpio = 'HJ9198108'

# COMMAND ----------

