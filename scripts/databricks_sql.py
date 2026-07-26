"""Thin wrapper around the Databricks SQL Statement Execution API.

Credentials are read from DATABRICKS_HOST / DATABRICKS_TOKEN environment
variables only -- never hardcode a token in this file or commit one anywhere
in this repo.
"""
import os
import sys
import time
import json
import requests

WAREHOUSE_ID = os.environ.get("DATABRICKS_WAREHOUSE_ID", "2a8b6b86472ad6f9")


def _host_token():
    host = os.environ["DATABRICKS_HOST"].rstrip("/")
    token = os.environ["DATABRICKS_TOKEN"]
    return host, token


def run_statement(statement, warehouse_id=None, wait_seconds=50):
    host, token = _host_token()
    headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}
    body = {
        "statement": statement,
        "warehouse_id": warehouse_id or WAREHOUSE_ID,
        "wait_timeout": f"{wait_seconds}s",
        "on_wait_timeout": "CONTINUE",
    }
    resp = requests.post(f"{host}/api/2.0/sql/statements", headers=headers, json=body, timeout=wait_seconds + 10)
    resp.raise_for_status()
    result = resp.json()
    statement_id = result["statement_id"]

    while result["status"]["state"] in ("PENDING", "RUNNING"):
        time.sleep(1.5)
        resp = requests.get(f"{host}/api/2.0/sql/statements/{statement_id}", headers=headers, timeout=30)
        resp.raise_for_status()
        result = resp.json()

    if result["status"]["state"] != "SUCCEEDED":
        raise RuntimeError(f"Statement failed: {json.dumps(result['status'])}\nSQL: {statement[:200]}")
    return result


def split_sql_statements(sql_text):
    statements = []
    current = []
    for line in sql_text.splitlines():
        stripped = line.strip()
        if stripped.startswith("--"):
            continue
        current.append(line)
        if stripped.endswith(";"):
            stmt = "\n".join(current).strip().rstrip(";").strip()
            if stmt:
                statements.append(stmt)
            current = []
    tail = "\n".join(current).strip()
    if tail:
        statements.append(tail)
    return statements


def apply_sql_file(path):
    with open(path, "r", encoding="utf-8") as f:
        sql_text = f.read()
    statements = split_sql_statements(sql_text)
    for i, stmt in enumerate(statements, 1):
        preview = " ".join(stmt.split())[:90]
        print(f"[{i}/{len(statements)}] {preview}...")
        run_statement(stmt)
        print("  OK")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        print("Usage: python databricks_sql.py <path-to-sql-file>")
        sys.exit(1)
    apply_sql_file(sys.argv[1])
