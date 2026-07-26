# Integrating BGM Recommendations Into Another Project

A standalone guide for calling the Infinity Studio BGM Service from a different codebase to get
background-music recommendations matched to an emotion, scene, or intensity. No Databricks
knowledge required on the calling side — just HTTP.

## What this gives you

Given an emotional parameter (and optionally a free-text scene description), the API returns a
ranked list of background-music tracks semantically matched to that mood — not just exact
tag-matching, but real semantic similarity (e.g. searching "Ghost walking in an abandoned house"
surfaces Horror/Mystery tracks even without those exact words appearing anywhere in the data).

**Known emotion categories in this catalog**: `Comedy`, `Dramatic`, `Emotional`, `Funky`, `Horror`,
`Meditation`, `Mysterious`, `Sad`, `Thriller` — but `emotion` and `scene` are free text, so you're
not limited to this list; it's simply what the current sample catalog was seeded with.

## Base URL

| Environment | Base URL |
|---|---|
| Local dev instance | `http://localhost:5074` (or whatever port you run it on) |
| Docker / docker-compose | `http://localhost:8080` |
| Kubernetes | your ingress/service URL for `bgm-api` |
| Databricks Apps | requires an authenticated Databricks session (SSO or a proper OAuth
  bearer token for the workspace) in front of the request — not a bare API key, see
  [docs/DATABRICKS_APPS_DEPLOYMENT.md](DATABRICKS_APPS_DEPLOYMENT.md) |

There is no API-key/auth layer on the API itself in this build — see
[Security notes](API.md#security-notes) before exposing it outside a trusted network.

## The one endpoint you need: `POST /api/music/recommend`

**Request**
```json
{
  "emotion": "Horror",
  "scene": "Ghost walking in an abandoned house",
  "intensity": "High",
  "topK": 5
}
```
All three of `emotion` / `scene` / `intensity` are optional, but at least one must be present.
`topK` defaults to 10 (max 100).

**Response**
```json
{
  "queryText": "Emotion: Horror. Scene: Ghost walking in an abandoned house. Intensity: High",
  "cacheHit": false,
  "tracks": [
    {
      "trackId": "trk_100217e7eecc497f9f2409d0201a90f5",
      "fileName": "DarkForest.mp3",
      "primaryEmotion": "Horror",
      "secondaryEmotion": "Mystery",
      "mood": "Dark",
      "intensity": "High",
      "bpm": 74.2,
      "energy": 0.32,
      "valence": 0.19,
      "score": 0.91
    }
  ]
}
```
`score` is a semantic similarity score (higher = better match); results are already sorted
descending. Use `tracks[i].trackId` to fetch the audio file itself or full metadata (see below).

### curl
```bash
curl -X POST http://localhost:5074/api/music/recommend \
  -H "Content-Type: application/json" \
  -d '{"emotion":"Comedy","scene":"Characters bantering in a busy kitchen","intensity":"Medium","topK":5}'
```

### JavaScript / TypeScript (fetch)
```javascript
async function recommendTracks({ emotion, scene, intensity, topK = 5 }) {
  const res = await fetch("http://localhost:5074/api/music/recommend", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ emotion, scene, intensity, topK }),
  });
  if (!res.ok) throw new Error(`Recommend failed: ${res.status}`);
  return (await res.json()).tracks; // array of track objects, see shape above
}

const tracks = await recommendTracks({
  emotion: "Sad",
  scene: "A character reading an old letter alone",
  intensity: "Low",
});
```

### Python (requests)
```python
import requests

def recommend_tracks(emotion=None, scene=None, intensity=None, top_k=5, base_url="http://localhost:5074"):
    resp = requests.post(f"{base_url}/api/music/recommend", json={
        "emotion": emotion, "scene": scene, "intensity": intensity, "topK": top_k,
    })
    resp.raise_for_status()
    return resp.json()["tracks"]

tracks = recommend_tracks(emotion="Mysterious", scene="Investigator examines a locked room")
```

## Other endpoints you may want

| Method & path | Use it for |
|---|---|
| `GET /api/music?emotion=Horror&limit=50` | Browse/list the whole catalog, optionally filtered by exact emotion match |
| `GET /api/music/{trackId}` | Full metadata for one track (features + emotion) |
| `POST /api/music/upload` (multipart, field `file`) | Add a new track to the catalog — kicks off async AI processing, see below |
| `GET /api/music/{trackId}/status` | Poll processing status after an upload |
| `GET /api/health` | Liveness/readiness check |

Full request/response reference for every endpoint: [API.md](API.md).

## If you also want to contribute new tracks

`POST /api/music/upload` accepts an audio file and returns immediately with a `trackId` and
`202 Accepted` — the track isn't searchable yet at that point. Poll
`GET /api/music/{trackId}/status` (`overallStatus`: `Processing` / `Completed` / `Failed`) until
`Completed`, then it's available to `/recommend` results. Processing (feature extraction, AI
emotion classification, embedding) typically takes 1-3 minutes per track once the pipeline's
compute is warm.

```bash
curl -X POST http://localhost:5074/api/music/upload -F "file=@NewTrack.mp3"
# -> {"trackId": "trk_...", "status": "Processing", ...}

curl http://localhost:5074/api/music/trk_.../status
# poll until "overallStatus": "Completed"
```

## Error handling

- `400 Bad Request` — validation error (e.g. no `emotion`/`scene`/`intensity` given to
  `/recommend`), body is `{"error": "message"}`.
- `404 Not Found` — unknown `trackId`, or a track whose pipeline hasn't reached the gold-catalog
  stage yet.
- `5xx` — the API couldn't reach its Databricks backend; retry with backoff, and check
  `/api/health` if failures persist.

## CORS

If you're calling this from a browser-based frontend on a different origin, the API has CORS
enabled (`AllowAnyOrigin`) in its default configuration — no preflight setup needed on your side
for local/dev use. Tighten this (see `Program.cs`, `AddCors`) before exposing a production
deployment to arbitrary origins.
