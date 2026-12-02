#!/usr/bin/env bash
cd "$(dirname "$0")/.."
exec python scripts/publish_weekly.py --serve "$@"
