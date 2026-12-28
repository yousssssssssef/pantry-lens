#!/bin/zsh
set -eu
cd "${0:A:h}"
python_bin="$PWD/../../../.venv/bin/python"
if [[ ! -x "$python_bin" || ! -r server.py || ! -r Nutri.html || ! -r bridge.js ]]; then
    print -u2 'Run Start Nutri.command at the repository root and build the full catalog first.'
    print -u2 'For the offline show, open Nutri.html directly.'
    exit 1
fi
exec "$python_bin" -B -u server.py "$@"
