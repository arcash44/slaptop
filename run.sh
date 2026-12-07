#!/usr/bin/env bash
# Start slaptop locally:  ./run.sh   then open http://localhost:8000   (Ctrl+C to stop)
# The real script is server/run.sh.
exec "$(dirname "$0")/server/run.sh" "$@"
