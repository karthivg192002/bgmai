# Databricks notebook source
# Delta Live Tables definition of the BGM medallion pipeline (bronze -> silver).
# Provided as the DLT-native expression of deliverable #5. The live hackathon
# deployment instead runs 01-04 as a plain multi-task Job (see
# databricks/jobs/bgm_pipeline_job.json) because feature extraction and emotion
# classification call external Model Serving endpoints per-row, which is more
# predictable to control/retry as discrete job tasks than inside a DLT flow.
# This pipeline is what you'd promote to for a pure ingestion-and-refinement
# use case (no external model calls), e.g. bronze file arrival -> silver
# feature table, without embeddings/classification.

import dlt
from pyspark.sql import functions as F

RAW_VOLUME_PATH = "/Volumes/workspace/bgm/audio_raw"


@dlt.table(
    name="bronze_audio_files_dlt",
    comment="Bronze: raw audio file arrivals via Auto Loader (DLT-native ingestion)",
    table_properties={"quality": "bronze"},
)
def bronze_audio_files_dlt():
    return (
        spark.readStream.format("cloudFiles")
        .option("cloudFiles.format", "binaryFile")
        .option("pathGlobFilter", "*.{mp3,wav,flac,m4a,ogg}")
        .load(RAW_VOLUME_PATH)
        .select(
            F.concat(F.lit("trk_"), F.sha2(F.col("path"), 256).substr(1, 16)).alias("track_id"),
            F.col("path").alias("file_path"),
            F.element_at(F.split(F.col("path"), "/"), -1).alias("file_name"),
            F.col("length").alias("file_size"),
            F.col("modificationTime").alias("modification_time"),
            F.current_timestamp().alias("ingest_time"),
        )
    )


@dlt.view(name="bronze_audio_files_dedup", comment="Deduplicated bronze view keyed by track_id")
def bronze_audio_files_dedup():
    return dlt.read_stream("bronze_audio_files_dlt").dropDuplicates(["track_id"])


@dlt.table(
    name="silver_audio_files_validated",
    comment="Silver: bronze rows validated for non-null path/size before feature extraction",
    table_properties={"quality": "silver"},
)
@dlt.expect_or_drop("valid_path", "file_path IS NOT NULL")
@dlt.expect_or_drop("nonzero_size", "file_size > 0")
def silver_audio_files_validated():
    return dlt.read_stream("bronze_audio_files_dedup")
