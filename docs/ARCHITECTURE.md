# Infinity Studio BGM Service — Databricks-Backed AI Music Recommendation Engine

This document covers the full architecture, what was actually deployed to the live Databricks
workspace, and how to operate/redeploy it. It maps to the 16 requested deliverables at the bottom.

## 1. High-level architecture

```
Client (Infinity Studio)
      |
      v
POST /api/music/upload  -----utions--> ASP.NET Core Web API (BgmService.Api)
      |                                        |
      | audio file                             | metadata/query
      v                                        v
Unity Catalog Volume              Databricks SQL Warehouse (gold_track_catalog, status)
  workspace.bgm.audio_raw                      |
      |                                        v
      v                              Mosaic AI Vector Search
Databricks Job "bgm-ai-pipeline"      (workspace.bgm.gold_track_catalog_index)
  1. ingest_autoloader (Auto Loader, binaryFile, availableNow)
  2. feature_extraction (librosa DSP -> BPM/energy/valence/...)
  3. emotion_classification (Foundation Model Serving, JSON output)
  4. embedding_generation (Foundation Model embeddings)
  5. vector_index_sync (triggers Vector Search Delta Sync)
      |
      v
Delta Lake tables (bronze -> silver -> gold), Unity Catalog governed
```

The API triggers the job **per upload** with a `track_id` job parameter so a single new track is
processed end-to-end in one run (rather than waiting for a batch schedule), while the same job also
carries a paused 15-minute cron schedule as a catch-up safety net for any files dropped directly into
the volume outside the API.

## 2. What's live vs. what's IaC

This workspace already had Unity Catalog, a serverless SQL Warehouse, and several Foundation Model
Serving endpoints (Claude, Llama, GPT, GLM, Qwen, plus `bge-large-en`/`gte-large-en` embeddings)
pre-provisioned. Given that, the hackathon build:

- **Provisioned live, directly via REST/CLI** (fast iteration): Unity Catalog schema, volumes,
  Delta tables, notebooks, the multi-task Job, the Vector Search endpoint + index. See
  `scripts/databricks_sql.py` and `scripts/deploy_notebooks.py`.
- **Also expressed as Terraform** (`terraform/`) for reproducing the same resources in a second
  workspace or environment — it was not what actually created the live resources in this run, to
  avoid state-import churn mid-hackathon. Running `terraform apply` there stands up an equivalent
  environment from scratch.

Key live identifiers (also in `src/BgmService.Api/appsettings.json`):
- Workspace: `https://dbc-9cdea95b-cf07.cloud.databricks.com`
- Catalog/schema: `workspace.bgm`
- SQL Warehouse: `2a8b6b86472ad6f9` ("Serverless Starter Warehouse")
- Job: `bgm-ai-pipeline` (job_id `806766193180360`)
- Vector Search endpoint: `bgm-vector-search-endpoint` (STANDARD)
- Vector Search index: `workspace.bgm.gold_track_catalog_index` (TRIGGERED Delta Sync, 1024-dim)

This workspace is **serverless-only** (classic job clusters are rejected by policy), so the Job uses
a Jobs API `environment` block (`librosa`, `mlflow`, `databricks-sdk` as pip dependencies) rather than
a cluster spec.

## 3. Delta Lake schema (medallion)

See `databricks/sql/00_schema_ddl.sql` for the exact DDL. Summary:

| Table | Layer | Purpose |
|---|---|---|
| `bronze_audio_files` | Bronze | Raw file arrivals from Auto Loader (path, size, mtime) |
| `silver_audio_features` | Silver | librosa-derived DSP features per track |
| `silver_emotion_classification` | Silver | Foundation-model emotion/mood/intensity/tags |
| `gold_track_catalog` | Gold | Denormalized, query-ready + embedding column; **source table for Vector Search** |
| `track_processing_status` | Operational | Per-track, per-stage status the API polls |

`gold_track_catalog` has `delta.enableChangeDataFeed = true`, required for the Vector Search Delta
Sync index to detect changes.

## 4. Unity Catalog structure

Reused the existing `workspace` catalog (already has managed S3 storage in this metastore) rather
than creating a new catalog + external storage credential, which would need cloud-account-level
setup beyond a hackathon token. New schema: `workspace.bgm`, with two managed volumes:
`audio_raw` (Auto Loader landing zone) and `audio_archive` (streaming checkpoints / archived files).

## 5. Auto Loader

`databricks/notebooks/01_ingest_autoloader.py`. Uses `cloudFiles` format `binaryFile` over the
`audio_raw` volume, `trigger(availableNow=True)` (not a continuous stream, so it fits inside a
scheduled/on-demand Job run rather than needing an always-on cluster). Checkpoint lives under the
`audio_archive` volume so it's never mistaken for an audio file by the glob filter.

**track_id convention**: the API uploads as `{track_id}__{original_filename}` so the caller's
generated ID and the file the pipeline processes are the same identity end-to-end — the notebook
parses `track_id` from the filename prefix (falling back to a path hash for files dropped in
directly, e.g. via `Files > Upload` in the Databricks UI, without that prefix).

## 6. Feature extraction (audio DSP)

`databricks/notebooks/02_feature_extraction.py`, using `librosa`. Computes BPM/tempo, musical
key+mode (Krumhansl-Schmuckler chroma correlation), loudness, energy (RMS), acousticness
(harmonic/percussive ratio), danceability (beat-strength autocorrelation + tempo band), valence
(mode + tempo + spectral brightness), instrumentalness (vocal-band spectral ratio).

**These are DSP heuristics, not a trained Spotify-style audio-features model** — there was no
labeled dataset to train one against in this timeframe. They're good enough to drive
mood/energy-based recommendation and are clearly labeled as such in the notebook; swapping in a
trained regressor later only touches this one notebook.

## 7. AI emotion classification

`databricks/notebooks/03_emotion_classification.py`. Rather than training/hosting a custom
classifier, this calls an existing **Databricks Model Serving Foundation Model** endpoint
(chat-completions task) with a prompt containing the filename + measured features, forcing strict
JSON output (`PrimaryEmotion`, `SecondaryEmotion`, `Intensity`, `Mood`, `Confidence`, `Tags`).

Default model: `databricks-meta-llama-3-3-70b-instruct`. **Note:** `databricks-claude-sonnet-5` is
also available in this workspace but returned `403 rate limit of 0` during testing — Databricks
appears to gate that specific endpoint behind an account-level quota that wasn't enabled for this
workspace. The endpoint is a job/API parameter (`classification_endpoint`), so switching models
(e.g. back to Claude once quota is granted) is a one-line config change, no code change.

## 8. MLflow + Model Registry

Each classification batch run logs to the `/Shared/bgm_emotion_classification` MLflow experiment
(params: model endpoint, batch size; metrics: tracks classified/failed, avg confidence), and
registers the prompt+endpoint pairing as a versioned Unity Catalog model
(`workspace.bgm.emotion_classifier`) via `mlflow.pyfunc.log_model` with an explicit signature (UC
requires one; it can't be silently auto-inferred for a custom `PythonModel` without invoking the
live endpoint during logging, which we deliberately avoid).

## 9. Embedding generation + Vector Search

`databricks/notebooks/04_embedding_generation.py` builds a natural-language description per track
(emotion + mood + intensity + tempo/key/energy/valence + tags + filename) and embeds it with
`databricks-bge-large-en` (1024-dim). This text-embedding approach is what makes free-text scene
queries like *"Ghost walking in an abandoned house"* match tracks semantically, without a
purpose-built audio-embedding model (not available as a Databricks foundation endpoint).

The Vector Search index (`gold_track_catalog_index`) is a **Delta Sync index in TRIGGERED mode**
(not CONTINUOUS) — sync is kicked off explicitly by
`databricks/notebooks/05_vector_index_sync.py` at the end of each pipeline run, so there's no
always-on sync pipeline cost between uploads.

## 10. Databricks Job / Workflow

`databricks/jobs/bgm_pipeline_job.json` (also mirrored in `terraform/main.tf` as
`databricks_job.bgm_pipeline`): 5 sequential tasks (ingest -> features -> emotion -> embedding ->
vector sync), a serverless `environment` block for Python deps, job-level `parameters`
(`track_id`, `batch_limit`) referenced via `{{job.parameters.*}}` in each task so the same job
serves both the low-latency single-track path (API-triggered `run-now`) and a batch catch-up path
(the paused 15-min schedule, or a manual run with `track_id=""` to sweep everything unprocessed).

## 11. Delta Live Tables

`databricks/dlt/bgm_medallion_pipeline.py` expresses the ingestion+validation portion
(bronze arrival -> dedup -> `expect_or_drop` validated silver) as a native DLT pipeline. The live
deployment runs 01-04 as plain Job tasks instead, because feature extraction and emotion
classification make per-row calls to external Model Serving endpoints, which is more predictable to
retry/observe as discrete Job tasks (see "Debugging notes" below) than embedded in a DLT flow. Treat
the DLT file as the pattern to adopt if a pure ingestion-and-refinement pipeline (no external model
calls) is ever split out on its own.

## 12. SQL Warehouse

The existing `Serverless Starter Warehouse` is reused for both provisioning DDL and the API's
metadata reads (`SELECT ... FROM gold_track_catalog`, `track_processing_status`), via the
**SQL Statement Execution API** (`/api/2.0/sql/statements`) rather than a JDBC/ODBC driver — simpler
from .NET, no native driver dependency. All user-supplied values (`track_id`, `emotion` filter) are
passed as **named parameters** (`:track_id`), not string-interpolated, to avoid SQL injection.

## 13. ASP.NET Core integration

`src/BgmService.Api` (.NET 9 minimal API). Endpoints:

| Method & path | Purpose |
|---|---|
| `POST /api/music/upload` | Multipart upload -> Unity Catalog Volume (Files API) -> triggers Job run-now with `track_id` |
| `GET /api/music/{trackId}/status` | Per-stage processing status (poll after upload) |
| `GET /api/music/{trackId}` | Full track detail from `gold_track_catalog` |
| `GET /api/music?emotion=&limit=` | List/filter tracks |
| `POST /api/music/recommend` | `{emotion, scene, intensity, topK}` -> embed query -> Vector Search -> ranked tracks |
| `GET /api/health` | SQL Warehouse + Vector Search reachability, active cache backend |

Auth to Databricks: `DATABRICKS_TOKEN` env var only (never in `appsettings*.json` or committed
anywhere) as a bearer token on a typed `HttpClient`.

## 14. Caching

`ICacheService` abstraction with two implementations, selected at startup by whether
`Redis:ConnectionString` is configured: `RedisCacheService` (StackExchange.Redis) for real
deployments, `InMemoryCacheService` (`IMemoryCache`) as a zero-dependency fallback for local/dev/demo
runs. `/api/music/recommend` caches by normalized query text + topK for 5 minutes.

## 15. Docker / Kubernetes / CI/CD

- `Dockerfile`: multi-stage .NET 9 build, non-root user, listens on 8080.
- `docker-compose.yml`: API + Redis for local dev (`Redis__ConnectionString=redis:6379`).
- `deploy/k8s/`: `namespace.yaml`, `configmap.yaml` (non-secret config), `secret.yaml.example`
  (token goes in via `kubectl create secret` or a real secret manager, never committed),
  `deployment.yaml` (API 3 replicas + readiness/liveness probes on `/api/health`, plus a Redis
  deployment/service), `hpa.yaml` (CPU/memory-based autoscaling, 3-20 replicas).
- `.github/workflows/ci-cd.yml`: build+test .NET -> build & push Docker image to GHCR -> deploy
  notebooks to the workspace -> apply K8s manifests. Databricks/kube credentials come from GitHub
  Environment secrets (`DATABRICKS_HOST`, `DATABRICKS_TOKEN`, `KUBE_CONFIG_BASE64`), never checked in.

## 16. Terraform

`terraform/` mirrors the live UC schema/volumes/tables, notebooks, Job, and Vector Search
endpoint/index as `databricks_*` resources, for provisioning a second/clean environment. See
section 2 for why the live workspace was provisioned via REST/CLI instead of `terraform apply`.

---

## Scalability notes

- **Millions of tracks**: Delta Lake + Unity Catalog scale natively; Auto Loader ingests
  incrementally (checkpoint-tracked, no full rescans); Vector Search's Delta Sync index updates
  incrementally off the CDC feed rather than re-embedding the whole catalog each run.
- **Thousands of concurrent API requests**: the API is stateless (all state in Delta/UC), so it
  scales horizontally via the K8s HPA (3-20 replicas); the SQL Warehouse and Vector Search endpoint
  are both serverless and scale independently of the API tier.
- **Low latency**: `/recommend` is a single embedding call + a single Vector Search query (both
  serverless, sub-second typical), plus a 5-minute cache in front of repeat queries.
- **Multi-tenant**: not implemented in this pass — the natural extension is a `tenant_id` column on
  `gold_track_catalog` plus a Vector Search filter, and per-tenant Unity Catalog row-level security.

## Known limitations / honest caveats

- Audio features (BPM, energy, valence, etc.) are DSP heuristics, not a trained model — see
  section 6.
- `databricks-claude-sonnet-5` is rate-limited to 0 in this workspace; classification defaults to
  `databricks-meta-llama-3-3-70b-instruct` instead (config-only swap once quota is granted).
- The Job's cron schedule is deployed **PAUSED** — the API's per-upload `run-now` trigger is the
  primary path; unpause it (or set `job_schedule_paused = false` in Terraform) if you want a
  15-minute catch-up sweep too.
- Vector Search endpoint provisioning (first index on a fresh STANDARD endpoint) took over 20
  minutes in this workspace during testing — expect that lag once, not per-upload afterward.
