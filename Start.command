#!/bin/sh
set -eu
cd "$(dirname "$0")"
exec .venv/bin/python -m uvicorn service.api:app --host 127.0.0.1 --port 8765 --no-access-log
