# Databricks notebook source
# BGM Pipeline - Stage 4: embedding generation + gold table upsert
# Builds a text description of each track's features/emotions and embeds it with
# a Databricks Model Serving foundation embedding model, so Mosaic AI Vector
# Search can retrieve tracks by natural-language scene descriptions rather than
# exact emotion-tag matches.

dbutils.widgets.text("catalog", "workspace")
dbutils.widgets.text("schema", "bgm")
dbutils.widgets.text("track_id", "")
dbutils.widgets.text("batch_limit", "200")
dbutils.widgets.text("embedding_endpoint", "databricks-bge-large-en")

catalog = dbutils.widgets.get("catalog")
schema = dbutils.widgets.get("schema")
single_track_id = dbutils.widgets.get("track_id").strip()
batch_limit = int(dbutils.widgets.get("batch_limit"))
ENDPOINT = dbutils.widgets.get("embedding_endpoint")

BRONZE_TABLE = f"{catalog}.{schema}.bronze_audio_files"
FEATURES_TABLE = f"{catalog}.{schema}.silver_audio_features"
EMOTION_TABLE = f"{catalog}.{schema}.silver_emotion_classification"
GOLD_TABLE = f"{catalog}.{schema}.gold_track_catalog"
STATUS_TABLE = f"{catalog}.{schema}.track_processing_status"

# COMMAND ----------

joined_source = f"""
    SELECT b.track_id, b.file_name, b.file_path,
           f.bpm, f.tempo, f.musical_key, f.mode, f.loudness_db, f.duration_sec,
           f.energy, f.danceability, f.acousticness, f.instrumentalness, f.valence,
           e.primary_emotion, e.secondary_emotion, e.intensity, e.mood, e.confidence, e.tags
    FROM {BRONZE_TABLE} b
    JOIN {FEATURES_TABLE} f ON b.track_id = f.track_id
    JOIN {EMOTION_TABLE} e ON b.track_id = e.track_id
"""

if single_track_id:
    pending_df = spark.sql(f"{joined_source} WHERE b.track_id = '{single_track_id}'")
else:
    pending_df = spark.sql(
        f"""
        SELECT j.* FROM ({joined_source}) j
        LEFT ANTI JOIN {GOLD_TABLE} g ON j.track_id = g.track_id
        LIMIT {batch_limit}
        """
    )

pending = pending_df.collect()
print(f"{len(pending)} track(s) queued for embedding + gold upsert")

# COMMAND ----------

import mlflow.deployments

deploy_client = mlflow.deployments.get_deploy_client("databricks")


def build_embedding_text(row):
    tags = ", ".join(row["tags"] or [])
    return (
        f"{row['primary_emotion']} and {row['secondary_emotion']} mood background music, "
        f"{row['intensity']} intensity, {row['mood']} atmosphere. "
        f"Tempo {row['bpm']} BPM in {row['musical_key']} {row['mode']}, "
        f"energy {row['energy']}, valence {row['valence']}, danceability {row['danceability']}, "
        f"acousticness {row['acousticness']}, instrumentalness {row['instrumentalness']}. "
        f"Tags: {tags}. Filename: {row['file_name']}."
    )


def embed(texts):
    response = deploy_client.predict(endpoint=ENDPOINT, inputs={"input": texts})
    return [item["embedding"] for item in response["data"]]

# COMMAND ----------

rows = []
failures = []
BATCH = 16
for i in range(0, len(pending), BATCH):
    chunk = pending[i : i + BATCH]
    texts = [build_embedding_text(r) for r in chunk]
    try:
        vectors = embed(texts)
    except Exception as e:
        for r in chunk:
            failures.append((r["track_id"], str(e)))
        continue
    for r, text, vector in zip(chunk, texts, vectors):
        row = r.asDict()
        row["embedding_text"] = text
        row["embedding"] = vector
        row["embedding_model"] = ENDPOINT
        rows.append(row)

print(f"Embedded {len(rows)} track(s); {len(failures)} failure(s)")

# COMMAND ----------

from pyspark.sql import Row
from pyspark.sql import functions as F

if rows:
    gold_df = spark.createDataFrame([Row(**r) for r in rows]).withColumn(
        "updated_time", F.current_timestamp()
    )
    gold_df.createOrReplaceTempView("_gold_batch")
    spark.sql(
        f"""
        MERGE INTO {GOLD_TABLE} AS target
        USING _gold_batch AS source
        ON target.track_id = source.track_id
        WHEN MATCHED THEN UPDATE SET *
        WHEN NOT MATCHED THEN INSERT *
        """
    )
    spark.sql(
        f"""
        MERGE INTO {STATUS_TABLE} AS target
        USING (
            SELECT track_id, 'pipeline' AS stage, 'completed' AS status,
                   CAST(NULL AS BIGINT) AS job_run_id, CAST(NULL AS STRING) AS error_message,
                   current_timestamp() AS updated_time
            FROM _gold_batch
        ) AS source
        ON target.track_id = source.track_id AND target.stage = source.stage
        WHEN MATCHED THEN UPDATE SET *
        WHEN NOT MATCHED THEN INSERT *
        """
    )

for track_id, err in failures:
    spark.sql(
        f"""
        MERGE INTO {STATUS_TABLE} AS target
        USING (SELECT '{track_id}' AS track_id, 'pipeline' AS stage, 'failed' AS status,
                      CAST(NULL AS BIGINT) AS job_run_id, '{err[:500].replace("'", "")}' AS error_message,
                      current_timestamp() AS updated_time) AS source
        ON target.track_id = source.track_id AND target.stage = source.stage
        WHEN MATCHED THEN UPDATE SET *
        WHEN NOT MATCHED THEN INSERT *
        """
    )

dbutils.notebook.exit(str(len(rows)))
