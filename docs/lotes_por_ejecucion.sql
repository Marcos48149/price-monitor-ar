-- Ejecutar en el editor SQL. Cambiar el ID para consultar otra ejecución.
WITH corridas AS (
  SELECT job_run_id, id_lote, corrida_id, fecha_ingesta, estado, tiendas,
         _metadata.file_path AS resumen,
         count(*) OVER (PARTITION BY job_run_id) AS cantidad_lotes
  FROM read_files(
    '/Volumes/bootcamp/landing/price_monitor/_corridas/corrida_*.json',
    format => 'json', multiLine => true
  )
  WHERE job_run_id IS NOT NULL
)
SELECT job_run_id, cantidad_lotes, id_lote, corrida_id, fecha_ingesta,
       estado AS estado_lote, t.tienda, t.estado AS estado_tienda,
       t.registros, t.archivo, resumen
FROM corridas
LATERAL VIEW explode(tiendas) detalle AS t
WHERE job_run_id = '1102968419758180'
ORDER BY fecha_ingesta, t.tienda;
