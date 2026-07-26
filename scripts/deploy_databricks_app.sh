#!/bin/bash
# Builds the API as a self-contained linux-x64 binary, packages it to fit Databricks Workspace's
# 10MB per-file limit, uploads it, and triggers a Databricks Apps deployment.
#
# Requires DATABRICKS_HOST / DATABRICKS_TOKEN env vars, and an existing app named by APP_NAME
# (create one first: POST /api/2.0/apps {"name": "<APP_NAME>"}).
#
# On Windows/Git Bash, MSYS mangles any argument starting with "/" (like the remote workspace
# path) into a Windows path -- set MSYS_NO_PATHCONV=1 before running this script.
set -euo pipefail

APP_NAME="${APP_NAME:-bgm-service-api}"
WORKSPACE_PATH="${WORKSPACE_PATH:-/Workspace/Shared/bgm_service/app}"
REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
BUILD_DIR="$REPO_ROOT/publish_linux_full"
PACKAGE_DIR="$REPO_ROOT/app_deploy"

echo "== publishing self-contained linux-x64 build =="
rm -rf "$BUILD_DIR" "$PACKAGE_DIR"
dotnet publish "$REPO_ROOT/src/BgmService.Api/BgmService.Api.csproj" \
  -c Release -r linux-x64 --self-contained true -o "$BUILD_DIR"

echo "== packaging (tar.gz split into <10MB chunks) =="
mkdir -p "$PACKAGE_DIR"
tar czf "$PACKAGE_DIR/app.tar.gz" -C "$BUILD_DIR" .
(cd "$PACKAGE_DIR" && split -b 9000000 -d -a 2 app.tar.gz app.tar.gz.part && rm app.tar.gz)
cp "$REPO_ROOT/deploy/databricks-apps/app.yaml" "$PACKAGE_DIR/app.yaml"
cp "$REPO_ROOT/deploy/databricks-apps/run.sh" "$PACKAGE_DIR/run.sh"

echo "== uploading to $WORKSPACE_PATH =="
python "$REPO_ROOT/scripts/upload_app_files.py" "$PACKAGE_DIR" "$WORKSPACE_PATH"

echo "== triggering deployment =="
DEPLOYMENT=$(curl -sS -X POST -H "Authorization: Bearer $DATABRICKS_TOKEN" -H "Content-Type: application/json" \
  --data "{\"source_code_path\": \"$WORKSPACE_PATH\"}" \
  "$DATABRICKS_HOST/api/2.0/apps/$APP_NAME/deployments")
DEPLOYMENT_ID=$(echo "$DEPLOYMENT" | python -c "import json,sys; print(json.load(sys.stdin)['deployment_id'])")
echo "deployment_id=$DEPLOYMENT_ID"

echo "== waiting for deployment to finish =="
for _ in $(seq 1 40); do
  STATE=$(curl -sS -H "Authorization: Bearer $DATABRICKS_TOKEN" \
    "$DATABRICKS_HOST/api/2.0/apps/$APP_NAME/deployments/$DEPLOYMENT_ID" \
    | python -c "import json,sys; d=json.load(sys.stdin); print(d['status']['state'])")
  echo "  $STATE"
  [ "$STATE" = "SUCCEEDED" ] || [ "$STATE" = "FAILED" ] && break
  sleep 10
done

echo "== app status =="
curl -sS -H "Authorization: Bearer $DATABRICKS_TOKEN" "$DATABRICKS_HOST/api/2.0/apps/$APP_NAME" \
  | python -c "import json,sys; d=json.load(sys.stdin); print('app_status:', d['app_status']); print('url:', d['url'])"
