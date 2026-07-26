# BGM Service — Infinity Studio AI Background Music Recommendation Engine

Lightweight ASP.NET Core Web API backed by a Databricks AI pipeline (Unity Catalog, Delta Lake,
Auto Loader, Foundation Model Serving, Mosaic AI Vector Search) for emotion-aware, semantic BGM
recommendations.

- Architecture and design rationale: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)
- Full API reference: [docs/API.md](docs/API.md)
- **Integrating from another project**: [docs/INTEGRATION_GUIDE.md](docs/INTEGRATION_GUIDE.md) —
  copy-paste curl/JS/Python for emotion+scene-based recommendation calls
- **Test/demo console (upload + browse + recommend UI)**: a self-contained browser UI, points at
  a running instance of this API via the URL field in its header (defaults to
  `http://localhost:5074`)
- **Live on Databricks Apps**: `https://bgm-service-api-7474648313177093.aws.databricksapps.com`
  (see [docs/DATABRICKS_APPS_DEPLOYMENT.md](docs/DATABRICKS_APPS_DEPLOYMENT.md) for how it's
  deployed, the real bugs that took to get it running, and how to redeploy)

## Repository layout

```
src/BgmService.Api/     ASP.NET Core Web API (.NET 9, minimal APIs)
  Endpoints/            Route groups (MusicEndpoints, HealthEndpoints)
  Services/             DatabricksClient, caching (Redis / in-memory)
  Options/               Strongly-typed config (DatabricksOptions)
  Models/                Request/response DTOs
databricks/
  sql/                  Unity Catalog + Delta Lake DDL
  notebooks/            Pipeline stages (ingest, features, emotion, embeddings, vector sync)
  dlt/                  Delta Live Tables version of the ingestion pipeline
  jobs/                 Databricks Job definition (source of truth for the deployed job)
scripts/                Provisioning helpers (SQL DDL runner, notebook deploy)
terraform/              IaC for the Databricks resources (reproducible environment)
deploy/k8s/             Kubernetes manifests
.github/workflows/      CI/CD pipeline
Dockerfile, docker-compose.yml
```

---

## How to work on this project

### 1. Get set up

You need:
- .NET 9 SDK
- Python 3.10+ with `requests` installed (for the provisioning scripts) — `pip install requests`
- A Databricks workspace with Unity Catalog enabled, a SQL Warehouse, and Foundation Model Serving
  endpoints for chat + embeddings (defaults: `databricks-meta-llama-3-3-70b-instruct` and
  `databricks-bge-large-en` — any chat/embeddings endpoint your workspace has works, it's just
  config)
- A Personal Access Token for that workspace (Databricks UI → profile icon → Settings → Developer
  → Access tokens)

Set credentials as environment variables for every terminal session you use — **never** put the
token in `appsettings*.json`, a notebook, or any file that gets committed:

```bash
export DATABRICKS_HOST=https://your-workspace-host
export DATABRICKS_TOKEN=dapi...
```

### 2. First-time Databricks provisioning

Only needed once per workspace (or per new environment):

```bash
python scripts/databricks_sql.py databricks/sql/00_schema_ddl.sql   # schema, volumes, tables
python scripts/deploy_notebooks.py .                                # upload notebooks

# Create the Job (databricks/jobs/bgm_pipeline_job.json via POST /api/2.1/jobs/create),
# a Vector Search endpoint, and a Delta Sync index on gold_track_catalog.
# Either call the REST API directly (see docs/ARCHITECTURE.md section 2 for exact payloads used),
# or `terraform apply` the equivalent resources under terraform/ against a fresh workspace.
```

Record the resulting `job_id`, warehouse id, and Vector Search endpoint/index names in
`src/BgmService.Api/appsettings.json` (`Databricks` section) — these are plain config, not secrets.

### 3. The day-to-day loop: editing a pipeline notebook

The notebooks in `databricks/notebooks/` are the **source of truth** — the copies in the Databricks
workspace are just a deployed artifact of them. Never hand-edit a notebook in the Databricks UI and
consider it done; always edit the `.py` file here first.

```bash
# 1. Edit databricks/notebooks/0X_whatever.py
# 2. Redeploy it (overwrite=True, safe to run repeatedly):
python scripts/deploy_notebooks.py .
# 3. If you changed a task's parameters/dependencies/environment, also update
#    databricks/jobs/bgm_pipeline_job.json and push it:
python - <<'EOF'
import json, os, requests
job = json.load(open("databricks/jobs/bgm_pipeline_job.json"))
requests.post(f'{os.environ["DATABRICKS_HOST"]}/api/2.1/jobs/reset',
               headers={"Authorization": f'Bearer {os.environ["DATABRICKS_TOKEN"]}'},
               json={"job_id": <your_job_id>, "new_settings": job}).raise_for_status()
EOF
# 4. Test just the one stage without re-running the whole pipeline from scratch:
#    trigger a run-now (or repair an existing run) with job_parameters {"track_id": "...", "batch_limit": "1"}
#    and rerun_tasks limited to the stage(s) you changed plus everything downstream of it.
```

**Adding a new pipeline stage**: add a notebook under `databricks/notebooks/`, add a `task` block to
`bgm_pipeline_job.json` (and the matching `task`/`environment` block in `terraform/main.tf` if you
want Terraform to stay authoritative for a second environment), redeploy notebooks, `jobs/reset`.

**Changing the gold schema** (new feature/column): update `databricks/sql/00_schema_ddl.sql`
*and* the matching `column` blocks in `terraform/main.tf`, then apply the DDL change with
`ALTER TABLE ... ADD COLUMNS` via `scripts/databricks_sql.py` (or a fresh `CREATE TABLE IF NOT EXISTS`
run is a no-op on existing tables — Delta won't alter columns for you). Update the C# `TrackDto` /
`RowParsing` helpers and the Vector Search index's `columns_to_sync` if the API needs to read/return
the new field.

### 4. Working on the API

```bash
export DATABRICKS_TOKEN=dapi...
cd src/BgmService.Api
dotnet run
```

Swagger UI at `http://localhost:<port>/swagger`. Without `Redis:ConnectionString` configured, the
API falls back to an in-memory cache automatically — fine for local dev, not for multi-replica prod
(see [docs/API.md](docs/API.md#post-apimusicrecommend)).

Project conventions:
- Minimal API endpoints live in `Endpoints/*.cs`, one static class per resource group, mapped in
  `Program.cs`.
- All Databricks calls go through `IDatabricksClient` (`Services/DatabricksClient.cs`) — don't call
  Databricks REST endpoints directly from an endpoint handler.
- Any user-supplied value that ends up in a SQL statement **must** go through the `parameters`
  dictionary (`:name` placeholders), never string interpolation — see `ExecuteSqlAsync`.
- Config lives in `Options/DatabricksOptions.cs` bound from the `Databricks` section.
- Auth to Databricks is pluggable via `IDatabricksTokenProvider`: `OAuthTokenProvider` (used
  automatically when `DATABRICKS_CLIENT_ID`/`DATABRICKS_CLIENT_SECRET` are set — this is how the
  app authenticates as itself when running on Databricks Apps, no PAT involved) or
  `StaticTokenProvider` (falls back to a `DATABRICKS_TOKEN` PAT for local/dev). See `Program.cs`.

Rebuild after changes:
```bash
dotnet build src/BgmService.Api/BgmService.Api.csproj
```

### 5. Running with Docker Compose (API + Redis)

```bash
cp .env.example .env   # fill in DATABRICKS_TOKEN
docker compose up --build
```

If you see a `dotnet publish` failure inside the Docker build referencing a Windows-only NuGet
fallback path, it means local `bin/`/`obj/` folders leaked into the build context — they're excluded
via `.dockerignore` already; delete any stale `src/BgmService.Api/bin` and `obj` and rebuild if you
ever hit this.

### 6. Quick smoke test (any environment)

```bash
curl http://localhost:8080/api/health

curl -X POST http://localhost:8080/api/music/upload -F "file=@some_track.mp3"
# -> {"trackId": "trk_...", "status": "Processing", ...}

curl http://localhost:8080/api/music/trk_.../status   # poll until overallStatus == "Completed"

curl -X POST http://localhost:8080/api/music/recommend \
  -H "Content-Type: application/json" \
  -d '{"emotion":"Horror","scene":"Ghost walking in an abandoned house","intensity":"High","topK":5}'
```

Full request/response shapes for every endpoint: [docs/API.md](docs/API.md).

Prefer a UI over curl? Open `ui/bgm_console.html` directly in a browser (no build step) — it talks
to whatever API base URL you enter in its header field (defaults to `http://localhost:5074`) and
gives you drag-and-drop upload with live pipeline status, a filterable catalog browser, and an
emotion/scene recommend form.

### 7. Testing

There's no automated test project yet (`.github/workflows/ci-cd.yml` skips the test step if none is
found). If you add one, put it at `tests/BgmService.Api.Tests/` so CI picks it up automatically —
`dotnet new xunit` is the path of least resistance. Until then, the smoke test above against a real
(or `docker compose`) instance is the verification method.

### 8. Troubleshooting (real issues hit while building this)

- **A track never leaves "Processing"** — check `GET /api/music/{trackId}/status` for a `failed`
  stage's `errorMessage` first. Then check the corresponding Databricks Job run
  (`/api/2.1/jobs/runs/get?run_id=...` or the Databricks UI Job Runs page) for the notebook's actual
  stack trace — the status table's message is truncated to 500 chars.
- **`403 rate limit of 0` calling a Model Serving endpoint** — that specific foundation model isn't
  entitled/enabled for your workspace yet; switch `ClassificationEndpoint`/`EmbeddingEndpoint` to a
  different available endpoint (list them with `GET /api/2.0/serving-endpoints`) rather than waiting.
- **`[Errno 2] No such file or directory: dbfs:/Volumes/...`** in feature extraction — some code path
  is passing the Auto Loader `path` column (which carries a `dbfs:` scheme prefix) straight to
  `open()`/`librosa.load()`. Strip the prefix first (see `to_local_path` in
  `02_feature_extraction.py`).
- **`CANNOT_DETERMINE_TYPE` from `spark.createDataFrame`** — usually a `Row(**dict, some_col=None)`
  where `some_col` is `None` for every row, so Spark can't infer its type. Add the column via
  `.withColumn(..., F.current_timestamp())` (or `F.lit(None).cast(...)`) *after* creating the
  DataFrame instead of inside the `Row(...)` constructor.
- **Vector Search index stuck in `ONLINE_UPDATING_PIPELINE_RESOURCES` / sync returns "Pipeline is in
  state CREATED"** — this is the index's first-time backend provisioning, observed to take 20-40+
  minutes on a fresh `STANDARD` endpoint in this workspace. It's one-time; poll
  `GET /api/2.0/vector-search/indexes/{name}` until `detailed_state` is no longer `*_UPDATING_*`
  before expecting `/api/music/recommend` to return results.
- **`Endpoint contains anti-forgery metadata` on `/api/music/upload`** — minimal API endpoints that
  bind `IFormFile` require `.DisableAntiforgery()` on the route unless you've wired up the
  antiforgery middleware; already applied on that endpoint, keep it if you add more file-upload
  routes.

### 9. Deploying

- **API on Databricks Apps** (how the live instance is actually running):
  `bash scripts/deploy_databricks_app.sh` — see
  [docs/DATABRICKS_APPS_DEPLOYMENT.md](docs/DATABRICKS_APPS_DEPLOYMENT.md) for the full story
  (several real, non-obvious bugs had to be fixed to get .NET running there at all: a 10MB
  per-file workspace limit, a read-only source directory, a missing ICU library, and switching
  auth from a PAT to the app's own auto-provisioned OAuth service-principal identity).
- **API on Kubernetes** (alternative/external hosting): `docker build` → push to a registry →
  `kubectl apply -f deploy/k8s/` (see `deploy/k8s/secret.yaml.example` for the token secret — never
  commit the real one), or let `.github/workflows/ci-cd.yml` do it on push to `main` (needs
  `DATABRICKS_HOST`, `DATABRICKS_TOKEN`, `KUBE_CONFIG_BASE64` as GitHub Environment secrets).
- **Databricks resources** (schema/tables/job/vector search): `terraform apply` in `terraform/`
  against a new workspace, or rerun the `scripts/*.py` provisioning helpers directly against an
  existing one (that's what the live hackathon deployment used — see `docs/ARCHITECTURE.md`
  section 2 for why).

### 10. Known gaps (fair warning if you build on this)

- No auth layer on the API itself (see [docs/API.md](docs/API.md#security-notes)).
- No global exception-handling middleware — uncaught errors fall through to ASP.NET Core's default
  behavior.
- Audio features are DSP heuristics (librosa), not a trained model — see
  `docs/ARCHITECTURE.md` section 6 before treating them as ground truth.
- No multi-tenant isolation yet (single shared catalog/schema).
