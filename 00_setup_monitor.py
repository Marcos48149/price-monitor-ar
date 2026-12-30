# Databricks notebook source
# MAGIC %sql
# MAGIC CREATE CATALOG IF NOT EXISTS bootcamp;

# COMMAND ----------

# MAGIC %sql
# MAGIC USE CATALOG bootcamp;

# COMMAND ----------

# MAGIC %sql
# MAGIC CREATE SCHEMA IF NOT EXISTS bootcamp.landing 
# MAGIC COMMENT 'Esquema para carga de archivos';
# MAGIC
# MAGIC CREATE SCHEMA IF NOT EXISTS bootcamp.bronze
# MAGIC COMMENT 'Esquema para datos crudos sin procesar';

# COMMAND ----------

# MAGIC %sql
# MAGIC CREATE VOLUME IF NOT EXISTS bootcamp.landing.price_monitor
# MAGIC COMMENT 'Directorio para almacenar archivos del sraper de precios de ecommerce';

# COMMAND ----------

# MAGIC %sql
# MAGIC SHOW VOLUMES in bootcamp.landing

# COMMAND ----------

