"""Upload arbitrary (non-notebook) files to a Databricks workspace path via the Workspace Import
API, bypassing `databricks sync` (which was hitting a stale local cache / snapshot issue).
"""
import base64
import os
import sys

import requests


def host_token():
    return os.environ["DATABRICKS_HOST"].rstrip("/"), os.environ["DATABRICKS_TOKEN"]


def mkdirs(remote_dir):
    host, token = host_token()
    headers = {"Authorization": f"Bearer {token}"}
    resp = requests.post(f"{host}/api/2.0/workspace/mkdirs", headers=headers,
                          json={"path": remote_dir}, timeout=30)
    resp.raise_for_status()


def import_file(local_path, remote_path):
    host, token = host_token()
    headers = {"Authorization": f"Bearer {token}"}
    with open(local_path, "rb") as f:
        content = f.read()
    payload = {
        "path": remote_path,
        "format": "AUTO",
        "content": base64.b64encode(content).decode("ascii"),
        "overwrite": True,
    }
    resp = requests.post(f"{host}/api/2.0/workspace/import", headers=headers, json=payload, timeout=120)
    resp.raise_for_status()
    print(f"Uploaded {os.path.basename(local_path)} ({len(content)} bytes) -> {remote_path}")


if __name__ == "__main__":
    local_dir = sys.argv[1]
    remote_dir = sys.argv[2]
    mkdirs(remote_dir)
    for name in sorted(os.listdir(local_dir)):
        local_path = os.path.join(local_dir, name)
        if os.path.isfile(local_path):
            import_file(local_path, f"{remote_dir}/{name}")
