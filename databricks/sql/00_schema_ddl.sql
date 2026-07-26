-- BGM Service: Unity Catalog schema, volumes, and Delta Lake medallion tables
-- Catalog reused: `workspace` (already has managed storage in this metastore, so no
-- external storage credential/location has to be configured for a hackathon deploy).

CREATE SCHEMA IF NOT EXISTS workspace.bgm
COMMENT 'Infinity Studio background-music AI pipeline: metadata, features, embeddings';

-- Managed volumes: landing zone Auto Loader watches, plus an archive for processed files.
CREATE VOLUME IF NOT EXISTS workspace.bgm.audio_raw
COMMENT 'Landing zone for uploaded audio files, watched by Auto Loader';

CREATE VOLUME IF NOT EXISTS workspace.bgm.audio_archive
COMMENT 'Archived audio files after successful processing';

-- Bronze: raw file arrival metadata captured by Auto Loader
CREATE TABLE IF NOT EXISTS workspace.bgm.bronze_audio_files (
  track_id       STRING NOT NULL,
  file_path      STRING NOT NULL,
  file_name      STRING NOT NULL,
  file_size      BIGINT,
  modification_time TIMESTAMP,
  ingest_time    TIMESTAMP,
  status         STRING
) USING DELTA
COMMENT 'Bronze layer: raw audio file arrivals ingested via Auto Loader'
TBLPROPERTIES (delta.enableChangeDataFeed = true);

-- Silver: extracted audio features (BPM, tempo, key, energy, ...)
CREATE TABLE IF NOT EXISTS workspace.bgm.silver_audio_features (
  track_id         STRING NOT NULL,
  bpm              DOUBLE,
  tempo            DOUBLE,
  musical_key      STRING,
  mode             STRING,
  loudness_db      DOUBLE,
  duration_sec     DOUBLE,
  energy           DOUBLE,
  danceability     DOUBLE,
  acousticness     DOUBLE,
  instrumentalness DOUBLE,
  valence          DOUBLE,
  spectral_centroid DOUBLE,
  processed_time   TIMESTAMP
) USING DELTA
COMMENT 'Silver layer: DSP-derived audio features (librosa heuristics)';

-- Silver: AI emotion classification (foundation model output)
CREATE TABLE IF NOT EXISTS workspace.bgm.silver_emotion_classification (
  track_id          STRING NOT NULL,
  primary_emotion   STRING,
  secondary_emotion  STRING,
  intensity         STRING,
  mood              STRING,
  confidence        DOUBLE,
  tags              ARRAY<STRING>,
  model_name        STRING,
  classified_time   TIMESTAMP
) USING DELTA
COMMENT 'Silver layer: AI-classified emotional metadata from Databricks Model Serving';

-- Gold: denormalized, query-ready + embedding-ready catalog for the API and Vector Search
CREATE TABLE IF NOT EXISTS workspace.bgm.gold_track_catalog (
  track_id          STRING NOT NULL,
  file_name         STRING,
  file_path         STRING,
  bpm               DOUBLE,
  tempo             DOUBLE,
  musical_key       STRING,
  mode              STRING,
  loudness_db       DOUBLE,
  duration_sec      DOUBLE,
  energy            DOUBLE,
  danceability      DOUBLE,
  acousticness      DOUBLE,
  instrumentalness  DOUBLE,
  valence           DOUBLE,
  primary_emotion   STRING,
  secondary_emotion STRING,
  intensity         STRING,
  mood              STRING,
  confidence        DOUBLE,
  tags              ARRAY<STRING>,
  embedding_text    STRING,
  embedding         ARRAY<FLOAT>,
  embedding_model   STRING,
  updated_time      TIMESTAMP
) USING DELTA
COMMENT 'Gold layer: query-ready track catalog, source table for Mosaic AI Vector Search'
TBLPROPERTIES (delta.enableChangeDataFeed = true);

-- Job/task run bookkeeping so the API can poll processing status for an uploaded track
CREATE TABLE IF NOT EXISTS workspace.bgm.track_processing_status (
  track_id      STRING NOT NULL,
  stage         STRING,
  status        STRING,
  job_run_id    BIGINT,
  error_message STRING,
  updated_time  TIMESTAMP
) USING DELTA
COMMENT 'API-facing processing status per track, updated by each pipeline stage';
