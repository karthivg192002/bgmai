# BGM Service API Reference

Base URL (local): `http://localhost:5074` (or whatever `dotnet run` / your container binds to).
Base URL (Docker/K8s): `http://<host>:8080`.

Interactive Swagger UI is served at `/swagger` in every environment.

All request/response bodies are JSON unless noted otherwise (upload is `multipart/form-data`).
There is no authentication on the API itself in this build (see [Security notes](#security-notes)
at the bottom) — the API authenticates *to Databricks* using a server-side token; callers of this
API are not required to hold a Databricks credential.

---

## `GET /api/health`

Liveness/readiness probe. Checks connectivity to the SQL Warehouse and the Vector Search endpoint,
and reports which cache backend is active.

**Response `200`**
```json
{
  "status": "Healthy",
  "sqlWarehouseReachable": true,
  "vectorSearchReachable": true,
  "cacheBackend": "in-memory"
}
```
`status` is `"Healthy"` only if both dependency checks pass, otherwise `"Degraded"`. `cacheBackend`
is `"redis"` when `Redis:ConnectionString` is configured, `"in-memory"` otherwise.

Used as the Kubernetes `readinessProbe`/`livenessProbe` target (`deploy/k8s/deployment.yaml`).

---

## `POST /api/music/upload`

Uploads an audio file, lands it in the Unity Catalog `audio_raw` volume, and triggers the
Databricks pipeline Job for that one track (`run-now` with a `track_id` job parameter — the whole
5-stage pipeline runs just for this file, not a full-catalog batch).

**Request**: `multipart/form-data`, field name `file`.

```bash
curl -X POST http://localhost:5074/api/music/upload -F "file=@DarkForest.mp3"
```

**Response `202 Accepted`**
```json
{
  "trackId": "trk_100217e7eecc497f9f2409d0201a90f5",
  "status": "Processing",
  "jobRunId": 154584447901361,
  "message": "File uploaded; pipeline run triggered. Poll the status URL for progress."
}
```
`Location` header points at `/api/music/{trackId}/status`.

**`400 Bad Request`** if the uploaded file is empty.

Supported extensions picked up by the pipeline's Auto Loader glob: `.mp3 .wav .flac .m4a .ogg`.

---

## `GET /api/music/{trackId}/status`

Poll after upload. Returns one entry per pipeline stage that has reported in so far.

```bash
curl http://localhost:5074/api/music/trk_100217e7eecc497f9f2409d0201a90f5/status
```

**Response `200`**
```json
{
  "trackId": "trk_100217e7eecc497f9f2409d0201a90f5",
  "overallStatus": "Completed",
  "stages": [
    { "stage": "upload", "status": "completed", "errorMessage": null, "updatedTime": "2026-07-25T21:19:38Z" },
    { "stage": "ingest", "status": "completed", "errorMessage": null, "updatedTime": "2026-07-25T21:20:21Z" },
    { "stage": "features", "status": "completed", "errorMessage": null, "updatedTime": "2026-07-25T21:31:12Z" },
    { "stage": "emotion", "status": "completed", "errorMessage": null, "updatedTime": "2026-07-25T21:36:24Z" },
    { "stage": "pipeline", "status": "completed", "errorMessage": null, "updatedTime": "2026-07-25T21:36:56Z" }
  ]
}
```

`overallStatus` is one of:
- `"Processing"` — at least one stage still pending/running, none failed
- `"Completed"` — a `pipeline` stage entry exists with `status: "completed"` (set by the final
  embedding-generation notebook once the gold row is written)
- `"Failed"` — any stage reported `status: "failed"` (see `errorMessage` on that entry)

**`404 Not Found`** if `trackId` is unknown (typo, or upload never happened).

---

## `GET /api/music/{trackId}`

Full denormalized track record from the gold catalog (only present once the pipeline has reached
the `embedding_generation` stage).

```bash
curl http://localhost:5074/api/music/trk_100217e7eecc497f9f2409d0201a90f5
```

**Response `200`**
```json
{
  "trackId": "trk_100217e7eecc497f9f2409d0201a90f5",
  "fileName": "DarkForest.mp3",
  "features": {
    "bpm": 74.2, "tempo": 74.2, "musicalKey": "D#", "mode": "minor",
    "loudnessDb": -16.69, "durationSec": 187.4,
    "energy": 0.32, "danceability": 0.41, "acousticness": 0.61,
    "instrumentalness": 0.94, "valence": 0.19
  },
  "emotion": {
    "primaryEmotion": "Horror", "secondaryEmotion": "Mystery",
    "intensity": "High", "mood": "Dark", "confidence": 0.93,
    "tags": ["ambient", "forest", "dread"]
  }
}
```

**`404 Not Found`** — `{"error": "Track '...' not found in gold catalog (still processing?)"}`.
Poll `/status` first; a 404 here usually just means the pipeline hasn't reached the final stage yet.

---

## `GET /api/music?emotion=&limit=`

List/browse tracks in the gold catalog.

| Query param | Type | Default | Notes |
|---|---|---|---|
| `emotion` | string | none | Case-insensitive exact match on `primary_emotion` |
| `limit` | int | 50 | Clamped to `1..500` |

```bash
curl "http://localhost:5074/api/music?emotion=Horror&limit=20"
```

**Response `200`**: array of the same track object shape as `GET /api/music/{trackId}`.

---

## `POST /api/music/recommend`

Semantic recommendation: embeds the request text and queries the Mosaic AI Vector Search index,
so it matches by meaning rather than requiring an exact emotion-tag match.

**Request**
```json
{
  "emotion": "Horror",
  "scene": "Ghost walking in an abandoned house",
  "intensity": "High",
  "topK": 5
}
```
All of `emotion` / `scene` / `intensity` are optional but at least one is required; `topK` defaults
to 10, clamped to `1..100`.

```bash
curl -X POST http://localhost:5074/api/music/recommend \
  -H "Content-Type: application/json" \
  -d '{"emotion":"Horror","scene":"Ghost walking in an abandoned house","intensity":"High","topK":5}'
```

**Response `200`**
```json
{
  "queryText": "Emotion: Horror. Scene: Ghost walking in an abandoned house. Intensity: High",
  "cacheHit": false,
  "tracks": [
    {
      "trackId": "trk_...",
      "fileName": "DarkForest.mp3",
      "primaryEmotion": "Horror",
      "secondaryEmotion": "Mystery",
      "mood": "Dark",
      "intensity": "High",
      "bpm": 74.2,
      "energy": 0.32,
      "valence": 0.19,
      "score": 0.912
    }
  ]
}
```
`score` is the Vector Search similarity score (higher = more relevant); results are ordered
descending by score. Repeat identical queries (`emotion`+`scene`+`intensity`+`topK`, case/whitespace
normalized) are served from cache for 5 minutes (`cacheHit: true`), backed by Redis if configured or
an in-process cache otherwise — **not shared across replicas without Redis**, so configure
`Redis:ConnectionString` for any multi-replica deployment (see `deploy/k8s/`).

**`400 Bad Request`** if none of `emotion`/`scene`/`intensity` are provided.

---

## Error shape

Errors from validation are `{"error": "human-readable message"}`. Uncaught exceptions currently
surface as the ASP.NET Core developer exception page in `Development` and a generic 500 in
`Production` — there's no custom global exception middleware yet (see README's "Known gaps" if you
pick this up).

## Security notes

- The API itself has no auth layer (no API key/JWT check) — add one (API key, OAuth, or put it
  behind an API gateway) before exposing it outside a trusted network.
- `track_id` and `emotion` filter values are passed to Databricks SQL as **named parameters**
  (`:track_id`), not string-interpolated, so they're not a SQL-injection vector even though they're
  user-controlled route/query values.
- The Databricks PAT lives only in the `DATABRICKS_TOKEN` env var (or a K8s Secret) — never in
  `appsettings*.json`, never logged.
