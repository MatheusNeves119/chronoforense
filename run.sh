#!/usr/bin/env sh
set -eu
cd "$(dirname "$0")"

PY="${PYTHON:-python3}"

if [ ! -x .venv/bin/python ]; then
    echo "Criando ambiente virtual em .venv ..."
    "$PY" -m venv .venv
    .venv/bin/python -m pip install --upgrade pip >/dev/null
    .venv/bin/python -m pip install -r requirements.txt
fi

PYTHONPATH="$(pwd)/backend" exec .venv/bin/python -m app.cli serve --open "$@"
