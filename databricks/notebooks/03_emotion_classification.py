# Databricks notebook source
# BGM Pipeline - Stage 3: AI emotion classification
# Classifies each track into emotional categories using an existing Databricks
# Model Serving foundation model endpoint (no custom model to train/host).
# Logs an MLflow run per batch for experiment tracking.

dbutils.widgets.text("catalog", "workspace")
dbutils.widgets.text("schema", "bgm")
dbutils.widgets.text("track_id", "")
dbutils.widgets.text("batch_limit", "200")
dbutils.widgets.text("classification_endpoint", "databricks-meta-llama-3-3-70b-instruct")

catalog = dbutils.widgets.get("catalog")
schema = dbutils.widgets.get("schema")
single_track_id = dbutils.widgets.get("track_id").strip()
batch_limit = int(dbutils.widgets.get("batch_limit"))
ENDPOINT = dbutils.widgets.get("classification_endpoint")

FEATURES_TABLE = f"{catalog}.{schema}.silver_audio_features"
BRONZE_TABLE = f"{catalog}.{schema}.bronze_audio_files"
EMOTION_TABLE = f"{catalog}.{schema}.silver_emotion_classification"
STATUS_TABLE = f"{catalog}.{schema}.track_processing_status"

# COMMAND ----------

if single_track_id:
    pending_df = spark.sql(
        f"""
        SELECT f.track_id, b.file_name, f.bpm, f.musical_key, f.mode, f.energy,
               f.danceability, f.acousticness, f.instrumentalness, f.valence, f.duration_sec
        FROM {FEATURES_TABLE} f JOIN {BRONZE_TABLE} b ON f.track_id = b.track_id
        WHERE f.track_id = '{single_track_id}'
        """
    )
else:
    pending_df = spark.sql(
        f"""
        SELECT f.track_id, b.file_name, f.bpm, f.musical_key, f.mode, f.energy,
               f.danceability, f.acousticness, f.instrumentalness, f.valence, f.duration_sec
        FROM {FEATURES_TABLE} f
        JOIN {BRONZE_TABLE} b ON f.track_id = b.track_id
        LEFT ANTI JOIN {EMOTION_TABLE} e ON f.track_id = e.track_id
        LIMIT {batch_limit}
        """
    )

pending = pending_df.collect()
print(f"{len(pending)} track(s) queued for emotion classification")

# COMMAND ----------

import json
import re
import mlflow.deployments

deploy_client = mlflow.deployments.get_deploy_client("databricks")

PROMPT_TEMPLATE = """You are an expert music supervisor tagging background-music tracks for an
audio drama platform (Infinity Studio). Classify the track below into emotional categories used
to match music to scenes (e.g. Horror, Sad, Happy, Calm, Comedy, Mystery, Tense, Romantic, Epic).

Track filename: {file_name}
Measured audio features:
- Tempo: {bpm} BPM, key {musical_key} {mode}
- Energy: {energy} (0-1), Danceability: {danceability} (0-1)
- Acousticness: {acousticness} (0-1), Instrumentalness: {instrumentalness} (0-1)
- Valence: {valence} (0-1, low = negative/dark mood, high = positive/bright mood)
- Duration: {duration_sec} seconds

Respond with ONLY a compact JSON object, no markdown fences, no commentary, matching exactly:
{{"PrimaryEmotion": "...", "SecondaryEmotion": "...", "Intensity": "Low|Medium|High",
  "Mood": "...", "Confidence": 0.0, "Tags": ["...", "..."]}}
"""


def classify(row):
    prompt = PROMPT_TEMPLATE.format(**row.asDict())
    response = deploy_client.predict(
        endpoint=ENDPOINT,
        inputs={
            "messages": [{"role": "user", "content": prompt}],
            "temperature": 0,
            "max_tokens": 300,
        },
    )
    content = response["choices"][0]["message"]["content"].strip()
    content = re.sub(r"^```(json)?|```$", "", content, flags=re.MULTILINE).strip()
    return json.loads(content)

# COMMAND ----------

import mlflow
import mlflow.pyfunc

mlflow.set_registry_uri("databricks-uc")
mlflow.set_experiment("/Shared/bgm_emotion_classification")


class EmotionClassifierWrapper(mlflow.pyfunc.PythonModel):
    """Registers the prompt + foundation-model endpoint as a versioned UC model
    so the classification logic (prompt, endpoint choice) is tracked like any
    other model artifact, even though the underlying inference is a foundation
    model rather than a custom-trained one."""

    def __init__(self, endpoint_name, prompt_template):
        self.endpoint_name = endpoint_name
        self.prompt_template = prompt_template

    def predict(self, context, model_input, params=None):
        import mlflow.deployments as _deploy

        client = _deploy.get_deploy_client("databricks")
        outputs = []
        for record in model_input.to_dict(orient="records"):
            prompt = self.prompt_template.format(**record)
            resp = client.predict(
                endpoint=self.endpoint_name,
                inputs={"messages": [{"role": "user", "content": prompt}], "temperature": 0, "max_tokens": 300},
            )
            outputs.append(resp["choices"][0]["message"]["content"])
        return outputs


results = []
failures = []
with mlflow.start_run(run_name="emotion_classification_batch") as run:
    mlflow.log_param("model_endpoint", ENDPOINT)
    mlflow.log_param("batch_size", len(pending))

    import pandas as pd
    from mlflow.models import infer_signature

    sample_input = pd.DataFrame(
        [{"file_name": "example.mp3", "bpm": 120.0, "musical_key": "C", "mode": "major",
          "energy": 0.5, "danceability": 0.5, "acousticness": 0.5, "instrumentalness": 0.8,
          "valence": 0.5, "duration_sec": 180.0}]
    )
    # Built by hand (not via a live predict() call) so logging a model version never has to
    # invoke the classification endpoint -- UC still requires an explicit input/output signature.
    sample_output = ['{"PrimaryEmotion": "Calm", "SecondaryEmotion": "Mystery", "Intensity": "Low", '
                     '"Mood": "Dark", "Confidence": 0.9, "Tags": ["ambient", "forest"]}']
    signature = infer_signature(sample_input, sample_output)

    mlflow.pyfunc.log_model(
        artifact_path="emotion_classifier",
        python_model=EmotionClassifierWrapper(ENDPOINT, PROMPT_TEMPLATE),
        registered_model_name="workspace.bgm.emotion_classifier",
        input_example=sample_input,
        signature=signature,
    )
    for row in pending:
        try:
            classification = classify(row)
            results.append(
                {
                    "track_id": row["track_id"],
                    "primary_emotion": classification.get("PrimaryEmotion"),
                    "secondary_emotion": classification.get("SecondaryEmotion"),
                    "intensity": classification.get("Intensity"),
                    "mood": classification.get("Mood"),
                    "confidence": float(classification.get("Confidence", 0.0)),
                    "tags": classification.get("Tags", []),
                    "model_name": ENDPOINT,
                }
            )
        except Exception as e:
            failures.append((row["track_id"], str(e)))

    avg_confidence = sum(r["confidence"] for r in results) / len(results) if results else 0.0
    mlflow.log_metric("tracks_classified", len(results))
    mlflow.log_metric("tracks_failed", len(failures))
    mlflow.log_metric("avg_confidence", avg_confidence)

print(f"Classified {len(results)} track(s); {len(failures)} failure(s)")

# COMMAND ----------

from pyspark.sql import Row
from pyspark.sql import functions as F

if results:
    emotion_df = spark.createDataFrame([Row(**r) for r in results]).withColumn(
        "classified_time", F.current_timestamp()
    )
    emotion_df.createOrReplaceTempView("_emotion_batch")
    spark.sql(
        f"""
        MERGE INTO {EMOTION_TABLE} AS target
        USING _emotion_batch AS source
        ON target.track_id = source.track_id
        WHEN MATCHED THEN UPDATE SET *
        WHEN NOT MATCHED THEN INSERT *
        """
    )
    spark.sql(
        f"""
        MERGE INTO {STATUS_TABLE} AS target
        USING (
            SELECT track_id, 'emotion' AS stage, 'completed' AS status,
                   CAST(NULL AS BIGINT) AS job_run_id, CAST(NULL AS STRING) AS error_message,
                   current_timestamp() AS updated_time
            FROM _emotion_batch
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
        USING (SELECT '{track_id}' AS track_id, 'emotion' AS stage, 'failed' AS status,
                      CAST(NULL AS BIGINT) AS job_run_id, '{err[:500].replace("'", "")}' AS error_message,
                      current_timestamp() AS updated_time) AS source
        ON target.track_id = source.track_id AND target.stage = source.stage
        WHEN MATCHED THEN UPDATE SET *
        WHEN NOT MATCHED THEN INSERT *
        """
    )

dbutils.notebook.exit(str(len(results)))
