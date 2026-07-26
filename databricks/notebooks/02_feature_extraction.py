# Databricks notebook source
# BGM Pipeline - Stage 2: audio feature extraction
# Computes BPM/tempo/key/loudness/energy/danceability/acousticness/instrumentalness/valence
# with librosa DSP analysis. These are signal-derived heuristics (not a trained
# Spotify-style audio-features model) -- accurate enough to drive mood/energy based
# recommendation, called out explicitly so nobody mistakes them for ground truth.

dbutils.widgets.text("catalog", "workspace")
dbutils.widgets.text("schema", "bgm")
dbutils.widgets.text("track_id", "")
dbutils.widgets.text("batch_limit", "200")

catalog = dbutils.widgets.get("catalog")
schema = dbutils.widgets.get("schema")
single_track_id = dbutils.widgets.get("track_id").strip()
batch_limit = int(dbutils.widgets.get("batch_limit"))

BRONZE_TABLE = f"{catalog}.{schema}.bronze_audio_files"
SILVER_TABLE = f"{catalog}.{schema}.silver_audio_features"
STATUS_TABLE = f"{catalog}.{schema}.track_processing_status"

# COMMAND ----------

if single_track_id:
    pending_df = spark.sql(
        f"SELECT track_id, file_path, file_name FROM {BRONZE_TABLE} WHERE track_id = '{single_track_id}'"
    )
else:
    pending_df = spark.sql(
        f"""
        SELECT b.track_id, b.file_path, b.file_name
        FROM {BRONZE_TABLE} b
        LEFT ANTI JOIN {SILVER_TABLE} s ON b.track_id = s.track_id
        LIMIT {batch_limit}
        """
    )

pending = pending_df.collect()
print(f"{len(pending)} track(s) queued for feature extraction")

# COMMAND ----------

import numpy as np
import librosa

MAJOR_PROFILE = np.array([6.35, 2.23, 3.48, 2.33, 4.38, 4.09, 2.52, 5.19, 2.39, 3.66, 2.29, 2.88])
MINOR_PROFILE = np.array([6.33, 2.68, 3.52, 5.38, 2.60, 3.53, 2.54, 4.75, 3.98, 2.69, 3.34, 3.17])
PITCH_CLASSES = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]


def estimate_key(y, sr):
    chroma = librosa.feature.chroma_cqt(y=y, sr=sr)
    profile = chroma.mean(axis=1)
    best_score, best_key, best_mode = -1e9, "C", "major"
    for shift in range(12):
        major_corr = np.corrcoef(np.roll(profile, shift), MAJOR_PROFILE)[0, 1]
        minor_corr = np.corrcoef(np.roll(profile, shift), MINOR_PROFILE)[0, 1]
        if major_corr > best_score:
            best_score, best_key, best_mode = major_corr, PITCH_CLASSES[shift], "major"
        if minor_corr > best_score:
            best_score, best_key, best_mode = minor_corr, PITCH_CLASSES[shift], "minor"
    return best_key, best_mode


def to_local_path(file_path):
    # Auto Loader's `path` column carries a dbfs: scheme prefix; local file APIs
    # (open/librosa) need the plain filesystem path Unity Catalog Volumes expose.
    return file_path[len("dbfs:"):] if file_path.startswith("dbfs:") else file_path


def extract_features(file_path):
    y, sr = librosa.load(to_local_path(file_path), sr=22050, mono=True)
    duration_sec = float(librosa.get_duration(y=y, sr=sr))

    tempo, _ = librosa.beat.beat_track(y=y, sr=sr)
    bpm = float(np.atleast_1d(tempo)[0])

    rms = librosa.feature.rms(y=y)[0]
    energy = float(np.clip(np.mean(rms) * 8.0, 0.0, 1.0))
    loudness_db = float(20 * np.log10(max(np.mean(rms), 1e-6)))

    harmonic, percussive = librosa.effects.hpss(y)
    harmonic_e = float(np.sum(harmonic ** 2))
    percussive_e = float(np.sum(percussive ** 2))
    acousticness = float(np.clip(harmonic_e / max(harmonic_e + percussive_e, 1e-9), 0.0, 1.0))

    spectral_centroid = float(np.mean(librosa.feature.spectral_centroid(y=y, sr=sr)))
    brightness = float(np.clip(spectral_centroid / 4000.0, 0.0, 1.0))

    onset_env = librosa.onset.onset_strength(y=y, sr=sr)
    autocorr = librosa.autocorrelate(onset_env)
    beat_strength = float(np.clip(np.max(autocorr[1:]) / max(autocorr[0], 1e-9), 0.0, 1.0)) if len(autocorr) > 1 else 0.0
    tempo_in_dance_range = 1.0 if 90 <= bpm <= 132 else 0.6
    danceability = float(np.clip(beat_strength * tempo_in_dance_range, 0.0, 1.0))

    key, mode = estimate_key(y, sr)
    mode_valence = 0.65 if mode == "major" else 0.35
    tempo_valence = float(np.clip((bpm - 60) / 120.0, 0.0, 1.0))
    valence = float(np.clip(0.5 * mode_valence + 0.3 * tempo_valence + 0.2 * brightness, 0.0, 1.0))

    S = np.abs(librosa.stft(y))
    freqs = librosa.fft_frequencies(sr=sr)
    vocal_band = S[(freqs >= 300) & (freqs <= 3400), :]
    vocal_ratio = float(np.sum(vocal_band ** 2) / max(np.sum(S ** 2), 1e-9))
    instrumentalness = float(np.clip(1.0 - vocal_ratio, 0.0, 1.0))

    return {
        "bpm": round(bpm, 2),
        "tempo": round(bpm, 2),
        "musical_key": key,
        "mode": mode,
        "loudness_db": round(loudness_db, 2),
        "duration_sec": round(duration_sec, 2),
        "energy": round(energy, 4),
        "danceability": round(danceability, 4),
        "acousticness": round(acousticness, 4),
        "instrumentalness": round(instrumentalness, 4),
        "valence": round(valence, 4),
        "spectral_centroid": round(spectral_centroid, 2),
    }

# COMMAND ----------

rows = []
failures = []
for r in pending:
    try:
        feats = extract_features(r["file_path"])
        feats["track_id"] = r["track_id"]
        rows.append(feats)
    except Exception as e:  # keep one bad file from failing the whole batch
        failures.append((r["track_id"], str(e)))

print(f"Extracted features for {len(rows)} track(s); {len(failures)} failure(s)")

# COMMAND ----------

from pyspark.sql import Row
from pyspark.sql import functions as F

if rows:
    features_df = spark.createDataFrame([Row(**row) for row in rows]).withColumn(
        "processed_time", F.current_timestamp()
    )
    features_df.createOrReplaceTempView("_features_batch")
    spark.sql(
        f"""
        MERGE INTO {SILVER_TABLE} AS target
        USING _features_batch AS source
        ON target.track_id = source.track_id
        WHEN MATCHED THEN UPDATE SET *
        WHEN NOT MATCHED THEN INSERT *
        """
    )
    spark.sql(
        f"""
        MERGE INTO {STATUS_TABLE} AS target
        USING (
            SELECT track_id, 'features' AS stage, 'completed' AS status,
                   CAST(NULL AS BIGINT) AS job_run_id, CAST(NULL AS STRING) AS error_message,
                   current_timestamp() AS updated_time
            FROM _features_batch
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
        USING (SELECT '{track_id}' AS track_id, 'features' AS stage, 'failed' AS status,
                      CAST(NULL AS BIGINT) AS job_run_id, '{err[:500].replace("'", "")}' AS error_message,
                      current_timestamp() AS updated_time) AS source
        ON target.track_id = source.track_id AND target.stage = source.stage
        WHEN MATCHED THEN UPDATE SET *
        WHEN NOT MATCHED THEN INSERT *
        """
    )

dbutils.notebook.exit(str(len(rows)))
