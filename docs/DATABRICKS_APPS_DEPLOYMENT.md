# Deploying the API on Databricks Apps

The ASP.NET Core API is deployed directly inside the Databricks workspace using
[Databricks Apps](https://docs.databricks.com/en/dev-tools/databricks-apps/index.html), rather
than (or in addition to) an external Kubernetes cluster. This runs the API on Databricks-managed
compute, authenticated to the rest of the platform via its own auto-provisioned OAuth identity.

**Live app**: `bgm-service-api` — `https://bgm-service-api-7474648313177093.aws.databricksapps.com`
(access requires Databricks SSO login or a proper OAuth token for the workspace; a personal access
token is not accepted by the app's front door — see [Auth model](#auth-model)).

## Redeploying

```bash
export DATABRICKS_HOST=https://your-workspace-host
export DATABRICKS_TOKEN=dapi...
export MSYS_NO_PATHCONV=1   # Git Bash / Windows only -- see note in the script
bash scripts/deploy_databricks_app.sh
```

This builds a self-contained linux-x64 publish, packages it, uploads it, and triggers a new
deployment. `deploy/databricks-apps/app.yaml` and `run.sh` are the source of truth for the app's
startup command; edit those, not the copies under `app_deploy/` (a build artifact, gitignored).

## Why this needed real work (not just "upload and go")

Every one of these was found by actually deploying and inspecting real failures, not guessed at:

1. **10MB per-file limit.** A self-contained .NET publish has one file
   (`System.Private.CoreLib.dll`) around 14MB uncompressed — over the Databricks Workspace file
   size limit, which rejects the deployment outright (`File size imported is ... exceeded max
   size (10485760 bytes)`). Fix: ship the whole publish output as a single gzip-compressed tarball
   split into <10MB chunks, reassembled by `run.sh` at container startup into a writable temp dir.

2. **Read-only source directory.** The deployed source path is mounted read-only, so
   `chmod +x` on the binary in place fails (`Read-only file system`) and crashes the startup
   script under `set -e`. Fix: extract the reassembled tarball into `$TMPDIR` (writable) and run
   from there instead of the read-only source path.

3. **No libicu in the container image.** .NET's default globalization stack needs ICU; this
   image doesn't have it, so the process fails fast on startup
   (`Couldn't find a valid ICU package installed on the system`). Fix:
   `export DOTNET_SYSTEM_GLOBALIZATION_INVARIANT=1` before launching (invariant mode — fine here,
   the app does no culture-specific formatting).

4. **Auth: use the app's own OAuth identity, not a copied PAT.** Databricks Apps auto-provisions
   an OAuth service principal per app and injects `DATABRICKS_CLIENT_ID` / `DATABRICKS_CLIENT_SECRET`
   automatically. The API (`Program.cs`) prefers these via a client-credentials token exchange
   (`OAuthTokenProvider`) and only falls back to a `DATABRICKS_TOKEN` PAT for local/dev runs
   outside Databricks Apps. This means **no personal credential is ever embedded in the deployed
   app** — grant the service principal (its `service_principal_client_id`, visible via
   `GET /api/2.0/apps/{name}`) whatever it needs directly:
   - `CAN_USE` on the SQL Warehouse (`/api/2.0/permissions/warehouses/{id}`)
   - `CAN_MANAGE_RUN` on the pipeline Job (`/api/2.0/permissions/jobs/{id}`)
   - `CAN_USE` on the Vector Search endpoint (`/api/2.0/permissions/vector-search-endpoints/{id}`)
   - `USE CATALOG` / `USE SCHEMA` / `SELECT, MODIFY` on `workspace.bgm`, and
     `READ VOLUME, WRITE VOLUME` on its volumes (plain `GRANT ... TO \`<client_id>\`` SQL)

## Debugging without log access

`databricks apps logs` and the app's own URL both require an interactive OAuth/SSO login —
neither works from a headless PAT-only environment. Two things that did work here, if you need
them again:
- **A disposable diagnostic app** running a trivial command (e.g. `python3 -m http.server`) that
  uploads its own `env`/filesystem/whoami output to a Unity Catalog volume via `urllib` +
  `DATABRICKS_CLIENT_ID`/`SECRET`, read back afterward with your PAT via the normal
  `/api/2.0/fs/files/...` API. This is how the ICU and read-only-filesystem bugs above were found.
- **A localhost self-test inside `run.sh`**: after starting the real binary in the background,
  `curl http://localhost:$PORT/api/health` etc. from *inside* the container. This bypasses the
  external OAuth-gated proxy entirely (it only gates the public URL, not loopback), letting you
  verify the real deployed binary's actual HTTP responses end-to-end without any browser/SSO.

## `databricks sync` caveat

The Databricks CLI's `sync` command hit an unreliable local caching bug during this deployment —
it would silently report `Initial Sync Complete` while uploading nothing, even to brand-new
destination paths, after its local snapshot cache got out of sync with a manually-deleted remote
directory. `scripts/upload_app_files.py` (plain `POST /api/2.0/workspace/import` per file) is used
instead in `deploy_databricks_app.sh` and is completely reliable for this size of file set (a
handful of files); reach for `sync` only for larger/iterative notebook development, and if it
reports success with suspiciously little output, verify with a `workspace/list` call before
trusting it.
