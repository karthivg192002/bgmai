#!/bin/bash
set -e
PORT="${DATABRICKS_APP_PORT:-${PORT:-8000}}"
export ASPNETCORE_URLS="http://0.0.0.0:${PORT}"

# This container image doesn't ship libicu, which .NET needs for culture-aware globalization by
# default; run in invariant mode instead (fine here -- no culture-specific formatting is used).
export DOTNET_SYSTEM_GLOBALIZATION_INVARIANT=1

# The deployed source directory is read-only, and a single self-contained .NET build exceeds the
# workspace file size limit (10MB) as one file (e.g. System.Private.CoreLib.dll alone is ~14MB).
# So the build is shipped here as a split, gzip-compressed tarball (each part < 10MB) and
# reassembled + extracted into a writable temp directory at startup instead.
RUNDIR="${TMPDIR:-/tmp}/bgm-app-run"
rm -rf "$RUNDIR"
mkdir -p "$RUNDIR"
cat app.tar.gz.part* > /tmp/bgm-app.tar.gz
tar xzf /tmp/bgm-app.tar.gz -C "$RUNDIR"
chmod +x "$RUNDIR/BgmService.Api"
cd "$RUNDIR"
exec ./BgmService.Api
