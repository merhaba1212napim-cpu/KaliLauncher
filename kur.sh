#!/bin/sh
# Linux / macOS / ARM kartlar: bagimliliklari sanal ortama kurar ve arayuzu (tarayicida) acar.
set -e
cd "$(dirname "$0")"
python3 -m venv .venv
. .venv/bin/activate
pip install -r requirements.txt
python app.py "$@"
