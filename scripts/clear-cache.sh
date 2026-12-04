#!/usr/bin/env bash
# Delete synthesised data, images, logs and sessions older than a number of days you choose.
# Uploaded files that a notebook still uses stay. Settings and keys stay.
set -euo pipefail
cd "$(dirname "$0")/.."

echo "Delete synthesised data, images, logs and sessions older than how many days?"
read -r days
if ! [[ "$days" =~ ^[0-9]+$ ]]; then
  echo "Enter a whole number of days."
  exit 1
fi

echo "This deletes items older than ${days} days."
echo "Files in notebooks stay."
echo "Settings and keys stay."
echo "Type yes to delete."
read -r answer
if [[ "$answer" != "yes" ]]; then
  echo "Nothing was deleted."
  exit 0
fi

PY=".venv/bin/python"
if [[ ! -x "$PY" ]]; then
  PY="python3"
fi
export PYTHONPATH=src
"$PY" -m prophet_agent.cache_clear --days "$days"
