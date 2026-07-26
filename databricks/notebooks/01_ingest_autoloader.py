# Databricks notebook source
# BGM Pipeline - Stage 1: Auto Loader ingestion
# Watches the audio_raw Unity Catalog volume for new files and records their
# arrival in the bronze_audio_files Delta table. Runs as an availableNow batch
# (not an always-on stream) so it fits inside a scheduled Databricks Job.

dbutils.widgets.text("catalog", "workspace")
dbutils.widgets.text("schema", "bgm")

catalog = dbutils.widgets.get("catalog")
schema = dbutils.widgets.get("schema")

RAW_VOLUME_PATH = f"/Volumes/{catalog}/{schema}/audio_raw"
CHECKPOINT_PATH = f"/Volumes/{catalog}/{schema}/audio_archive/_checkpoints/ingest_autoloader"
BRONZE_TABLE = f"{catalog}.{schema}.bronze_audio_files"
STATUS_TABLE = f"{catalog}.{schema}.track_processing_status"

# COMMAND ----------

from pyspark.sql import functions as F

raw_stream = (
    spark.readStream.format("cloudFiles")
    .option("cloudFiles.format", "binaryFile")
    .option("pathGlobFilter", "*.{mp3,wav,flac,m4a,ogg}")
    .option("recursiveFileLookup", "true")
    .load(RAW_VOLUME_PATH)
)

# The API uploads files as "{track_id}__{original_name}" so track_id is known up front
# (returned to the caller immediately, before this job even runs). Files dropped directly
# into the volume without that prefix fall back to a path-hash-derived track_id.
raw_with_name = raw_stream.select(
    F.col("path").alias("file_path"),
    F.element_at(F.split(F.col("path"), "/"), -1).alias("_raw_file_name"),
    F.col("length").alias("file_size"),
    F.col("modificationTime").alias("modification_time"),
    F.current_timestamp().alias("ingest_time"),
).withColumn("_parts", F.split(F.col("_raw_file_name"), "__", 2))

arrivals = raw_with_name.withColumn(
    "track_id",
    F.when(F.size(F.col("_parts")) == 2, F.element_at(F.col("_parts"), 1))
     .otherwise(F.concat(F.lit("trk_"), F.sha2(F.col("file_path"), 256).substr(1, 16))),
).withColumn(
    "file_name",
    F.when(F.size(F.col("_parts")) == 2, F.element_at(F.col("_parts"), 2))
     .otherwise(F.col("_raw_file_name")),
).drop("_parts", "_raw_file_name").withColumn("status", F.lit("ingested"))

# COMMAND ----------

def upsert_batch(microbatch_df, batch_id):
    microbatch_df.createOrReplaceTempView("_bronze_batch")
    microbatch_df.sparkSession.sql(
        f"""
        MERGE INTO {BRONZE_TABLE} AS target
        USING _bronze_batch AS source
        ON target.track_id = source.track_id
        WHEN NOT MATCHED THEN INSERT *
        """
    )
    microbatch_df.sparkSession.sql(
        f"""
        MERGE INTO {STATUS_TABLE} AS target
        USING (
            SELECT track_id, 'ingest' AS stage, 'completed' AS status,
                   CAST(NULL AS BIGINT) AS job_run_id, CAST(NULL AS STRING) AS error_message,
                   current_timestamp() AS updated_time
            FROM _bronze_batch
        ) AS source
        ON target.track_id = source.track_id AND target.stage = source.stage
        WHEN MATCHED THEN UPDATE SET *
        WHEN NOT MATCHED THEN INSERT *
        """
    )


query = (
    arrivals.writeStream.foreachBatch(upsert_batch)
    .option("checkpointLocation", CHECKPOINT_PATH)
    .trigger(availableNow=True)
    .start()
)
query.awaitTermination()

new_files = query.lastProgress["numInputRows"] if query.lastProgress else 0
print(f"Ingested {new_files} new audio file(s) into {BRONZE_TABLE}")
dbutils.notebook.exit(str(new_files))
