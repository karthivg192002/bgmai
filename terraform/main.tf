# Unity Catalog schema, volumes, and Delta tables
# NOTE: the live hackathon deployment was provisioned directly via the Databricks REST API
# (scripts/databricks_sql.py, scripts/deploy_notebooks.py) for iteration speed. This Terraform
# config is the reproducible/portable version of the same resources for a clean environment
# or a second workspace -- apply it there rather than re-importing over the live one.

resource "databricks_schema" "bgm" {
  catalog_name = var.catalog_name
  name         = var.schema_name
  comment      = "Infinity Studio background-music AI pipeline: metadata, features, embeddings"
}

resource "databricks_volume" "audio_raw" {
  catalog_name     = var.catalog_name
  schema_name      = databricks_schema.bgm.name
  name             = "audio_raw"
  volume_type      = "MANAGED"
  comment          = "Landing zone for uploaded audio files, watched by Auto Loader"
}

resource "databricks_volume" "audio_archive" {
  catalog_name = var.catalog_name
  schema_name  = databricks_schema.bgm.name
  name         = "audio_archive"
  volume_type  = "MANAGED"
  comment      = "Archived audio files after successful processing; also holds streaming checkpoints"
}

resource "databricks_sql_table" "bronze_audio_files" {
  catalog_name       = var.catalog_name
  schema_name        = databricks_schema.bgm.name
  name               = "bronze_audio_files"
  table_type         = "MANAGED"
  data_source_format = "DELTA"

  column { name = "track_id"; type = "string" }
  column { name = "file_path"; type = "string" }
  column { name = "file_name"; type = "string" }
  column { name = "file_size"; type = "bigint" }
  column { name = "modification_time"; type = "timestamp" }
  column { name = "ingest_time"; type = "timestamp" }
  column { name = "status"; type = "string" }

  comment = "Bronze layer: raw audio file arrivals ingested via Auto Loader"
}

resource "databricks_sql_table" "silver_audio_features" {
  catalog_name       = var.catalog_name
  schema_name        = databricks_schema.bgm.name
  name               = "silver_audio_features"
  table_type         = "MANAGED"
  data_source_format = "DELTA"

  column { name = "track_id"; type = "string" }
  column { name = "bpm"; type = "double" }
  column { name = "tempo"; type = "double" }
  column { name = "musical_key"; type = "string" }
  column { name = "mode"; type = "string" }
  column { name = "loudness_db"; type = "double" }
  column { name = "duration_sec"; type = "double" }
  column { name = "energy"; type = "double" }
  column { name = "danceability"; type = "double" }
  column { name = "acousticness"; type = "double" }
  column { name = "instrumentalness"; type = "double" }
  column { name = "valence"; type = "double" }
  column { name = "spectral_centroid"; type = "double" }
  column { name = "processed_time"; type = "timestamp" }

  comment = "Silver layer: DSP-derived audio features (librosa heuristics)"
}

resource "databricks_sql_table" "silver_emotion_classification" {
  catalog_name       = var.catalog_name
  schema_name        = databricks_schema.bgm.name
  name               = "silver_emotion_classification"
  table_type         = "MANAGED"
  data_source_format = "DELTA"

  column { name = "track_id"; type = "string" }
  column { name = "primary_emotion"; type = "string" }
  column { name = "secondary_emotion"; type = "string" }
  column { name = "intensity"; type = "string" }
  column { name = "mood"; type = "string" }
  column { name = "confidence"; type = "double" }
  column { name = "tags"; type = "array<string>" }
  column { name = "model_name"; type = "string" }
  column { name = "classified_time"; type = "timestamp" }

  comment = "Silver layer: AI-classified emotional metadata from Databricks Model Serving"
}

resource "databricks_sql_table" "gold_track_catalog" {
  catalog_name       = var.catalog_name
  schema_name        = databricks_schema.bgm.name
  name               = "gold_track_catalog"
  table_type         = "MANAGED"
  data_source_format = "DELTA"

  column { name = "track_id"; type = "string" }
  column { name = "file_name"; type = "string" }
  column { name = "file_path"; type = "string" }
  column { name = "bpm"; type = "double" }
  column { name = "tempo"; type = "double" }
  column { name = "musical_key"; type = "string" }
  column { name = "mode"; type = "string" }
  column { name = "loudness_db"; type = "double" }
  column { name = "duration_sec"; type = "double" }
  column { name = "energy"; type = "double" }
  column { name = "danceability"; type = "double" }
  column { name = "acousticness"; type = "double" }
  column { name = "instrumentalness"; type = "double" }
  column { name = "valence"; type = "double" }
  column { name = "primary_emotion"; type = "string" }
  column { name = "secondary_emotion"; type = "string" }
  column { name = "intensity"; type = "string" }
  column { name = "mood"; type = "string" }
  column { name = "confidence"; type = "double" }
  column { name = "tags"; type = "array<string>" }
  column { name = "embedding_text"; type = "string" }
  column { name = "embedding"; type = "array<float>" }
  column { name = "embedding_model"; type = "string" }
  column { name = "updated_time"; type = "timestamp" }

  properties = {
    "delta.enableChangeDataFeed" = "true"
  }

  comment = "Gold layer: query-ready track catalog, source table for Mosaic AI Vector Search"
}

resource "databricks_sql_table" "track_processing_status" {
  catalog_name       = var.catalog_name
  schema_name        = databricks_schema.bgm.name
  name               = "track_processing_status"
  table_type         = "MANAGED"
  data_source_format = "DELTA"

  column { name = "track_id"; type = "string" }
  column { name = "stage"; type = "string" }
  column { name = "status"; type = "string" }
  column { name = "job_run_id"; type = "bigint" }
  column { name = "error_message"; type = "string" }
  column { name = "updated_time"; type = "timestamp" }

  comment = "API-facing processing status per track, updated by each pipeline stage"
}

# Notebooks

resource "databricks_notebook" "ingest_autoloader" {
  path     = "${var.notebook_workspace_root}/notebooks/01_ingest_autoloader"
  language = "PYTHON"
  source   = "${path.module}/../databricks/notebooks/01_ingest_autoloader.py"
}

resource "databricks_notebook" "feature_extraction" {
  path     = "${var.notebook_workspace_root}/notebooks/02_feature_extraction"
  language = "PYTHON"
  source   = "${path.module}/../databricks/notebooks/02_feature_extraction.py"
}

resource "databricks_notebook" "emotion_classification" {
  path     = "${var.notebook_workspace_root}/notebooks/03_emotion_classification"
  language = "PYTHON"
  source   = "${path.module}/../databricks/notebooks/03_emotion_classification.py"
}

resource "databricks_notebook" "embedding_generation" {
  path     = "${var.notebook_workspace_root}/notebooks/04_embedding_generation"
  language = "PYTHON"
  source   = "${path.module}/../databricks/notebooks/04_embedding_generation.py"
}

resource "databricks_notebook" "vector_index_sync" {
  path     = "${var.notebook_workspace_root}/notebooks/05_vector_index_sync"
  language = "PYTHON"
  source   = "${path.module}/../databricks/notebooks/05_vector_index_sync.py"
}

resource "databricks_notebook" "dlt_medallion_pipeline" {
  path     = "${var.notebook_workspace_root}/dlt/bgm_medallion_pipeline"
  language = "PYTHON"
  source   = "${path.module}/../databricks/dlt/bgm_medallion_pipeline.py"
}

# Multi-task Job (serverless compute -- this workspace only supports serverless)

resource "databricks_job" "bgm_pipeline" {
  name                = "bgm-ai-pipeline"
  max_concurrent_runs = 4
  timeout_seconds     = 3600

  tags = { project = "infinity-studio-bgm" }

  parameter {
    name    = "track_id"
    default = ""
  }
  parameter {
    name    = "batch_limit"
    default = "200"
  }

  environment {
    environment_key = "bgm_env"
    spec {
      client       = "3"
      dependencies = ["librosa==0.10.2", "databricks-sdk", "mlflow"]
    }
  }

  task {
    task_key         = "ingest_autoloader"
    environment_key  = "bgm_env"
    notebook_task {
      notebook_path = databricks_notebook.ingest_autoloader.path
      base_parameters = {
        catalog = var.catalog_name
        schema  = var.schema_name
      }
    }
  }

  task {
    task_key        = "feature_extraction"
    environment_key = "bgm_env"
    depends_on { task_key = "ingest_autoloader" }
    notebook_task {
      notebook_path = databricks_notebook.feature_extraction.path
      base_parameters = {
        catalog      = var.catalog_name
        schema       = var.schema_name
        track_id     = "{{job.parameters.track_id}}"
        batch_limit  = "{{job.parameters.batch_limit}}"
      }
    }
  }

  task {
    task_key        = "emotion_classification"
    environment_key = "bgm_env"
    depends_on { task_key = "feature_extraction" }
    notebook_task {
      notebook_path = databricks_notebook.emotion_classification.path
      base_parameters = {
        catalog                 = var.catalog_name
        schema                  = var.schema_name
        track_id                = "{{job.parameters.track_id}}"
        batch_limit             = "{{job.parameters.batch_limit}}"
        classification_endpoint = var.classification_endpoint
      }
    }
  }

  task {
    task_key        = "embedding_generation"
    environment_key = "bgm_env"
    depends_on { task_key = "emotion_classification" }
    notebook_task {
      notebook_path = databricks_notebook.embedding_generation.path
      base_parameters = {
        catalog            = var.catalog_name
        schema             = var.schema_name
        track_id           = "{{job.parameters.track_id}}"
        batch_limit        = "{{job.parameters.batch_limit}}"
        embedding_endpoint = var.embedding_endpoint
      }
    }
  }

  task {
    task_key        = "vector_index_sync"
    environment_key = "bgm_env"
    depends_on { task_key = "embedding_generation" }
    notebook_task {
      notebook_path = databricks_notebook.vector_index_sync.path
      base_parameters = {
        index_name = databricks_vector_search_index.gold_track_catalog.name
      }
    }
  }

  schedule {
    quartz_cron_expression = var.job_schedule_cron
    timezone_id             = "UTC"
    pause_status            = var.job_schedule_paused ? "PAUSED" : "UNPAUSED"
  }
}

# Vector Search

resource "databricks_vector_search_endpoint" "bgm" {
  name          = var.vector_search_endpoint_name
  endpoint_type = "STANDARD"
}

resource "databricks_vector_search_index" "gold_track_catalog" {
  name          = "${var.catalog_name}.${var.schema_name}.gold_track_catalog_index"
  endpoint_name = databricks_vector_search_endpoint.bgm.name
  primary_key   = "track_id"
  index_type    = "DELTA_SYNC"

  delta_sync_index_spec {
    source_table  = "${var.catalog_name}.${var.schema_name}.gold_track_catalog"
    pipeline_type = "TRIGGERED"
    embedding_vector_columns {
      name                = "embedding"
      embedding_dimension = var.embedding_dimension
    }
  }

  depends_on = [databricks_sql_table.gold_track_catalog]
}
