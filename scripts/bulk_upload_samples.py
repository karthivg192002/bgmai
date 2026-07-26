"""Upload every audio file under a directory tree to the running BgmService API and record the
returned track_id/status URL per file for later polling."""
import json
import os
import sys

import requests

API_BASE = sys.argv[2] if len(sys.argv) > 2 else "http://localhost:5074"
ROOT = sys.argv[1]
EXTS = (".mp3", ".wav", ".flac", ".m4a", ".ogg")

results = []
for dirpath, _, filenames in os.walk(ROOT):
    for name in sorted(filenames):
        if not name.lower().endswith(EXTS):
            continue
        category = os.path.basename(dirpath)
        path = os.path.join(dirpath, name)
        with open(path, "rb") as f:
            resp = requests.post(f"{API_BASE}/api/music/upload",
                                  files={"file": (name, f, "audio/mpeg")}, timeout=60)
        if resp.status_code not in (200, 202):
            print(f"FAILED {category}/{name}: {resp.status_code} {resp.text[:200]}")
            continue
        data = resp.json()
        data["category"] = category
        data["fileName"] = name
        results.append(data)
        print(f"Uploaded {category}/{name} -> {data['trackId']}")

with open("scratch_upload_results.json", "w") as f:
    json.dump(results, f, indent=2)
print(f"\n{len(results)} files uploaded. Results saved to scratch_upload_results.json")
