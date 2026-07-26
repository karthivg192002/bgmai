"""Import the BGM pipeline notebooks into the Databricks workspace.

Credentials come from DATABRICKS_HOST / DATABRICKS_TOKEN env vars.
"""
import base64
import os
import sys

import requests

WORKSPACE_ROOT = "/Shared/bgm_service"

NOTEBOOKS = [
    ("databricks/notebooks/01_ingest_autoloader.py", f"{WORKSPACE_ROOT}/notebooks/01_ingest_autoloader"),
    ("databricks/notebooks/02_feature_extraction.py", f"{WORKSPACE_ROOT}/notebooks/02_feature_extraction"),
    ("databricks/notebooks/03_emotion_classification.py", f"{WORKSPACE_ROOT}/notebooks/03_emotion_classification"),
    ("databricks/notebooks/04_embedding_generation.py", f"{WORKSPACE_ROOT}/notebooks/04_embedding_generation"),
    ("databricks/notebooks/05_vector_index_sync.py", f"{WORKSPACE_ROOT}/notebooks/05_vector_index_sync"),
    ("databricks/dlt/bgm_medallion_pipeline.py", f"{WORKSPACE_ROOT}/dlt/bgm_medallion_pipeline"),
]


def host_token():
    return os.environ["DATABRICKS_HOST"].rstrip("/"), os.environ["DATABRICKS_TOKEN"]


def import_notebook(local_path, remote_path):
    host, token = host_token()
    headers = {"Authorization": f"Bearer {token}"}
    with open(local_path, "r", encoding="utf-8") as f:
        content = f.read()
    payload = {
        "path": remote_path,
        "format": "SOURCE",
        "language": "PYTHON",
        "content": base64.b64encode(content.encode("utf-8")).decode("ascii"),
        "overwrite": True,
    }
    resp = requests.post(f"{host}/api/2.0/workspace/import", headers=headers, json=payload, timeout=30)
    resp.raise_for_status()
    print(f"Imported {local_path} -> {remote_path}")


def mkdirs(remote_dir):
    host, token = host_token()
    headers = {"Authorization": f"Bearer {token}"}
    resp = requests.post(
        f"{host}/api/2.0/workspace/mkdirs", headers=headers, json={"path": remote_dir}, timeout=30
    )
    resp.raise_for_status()


if __name__ == "__main__":
    repo_root = sys.argv[1] if len(sys.argv) > 1 else "."
    mkdirs(f"{WORKSPACE_ROOT}/notebooks")
    mkdirs(f"{WORKSPACE_ROOT}/dlt")
    for local, remote in NOTEBOOKS:
        import_notebook(os.path.join(repo_root, local), remote)
