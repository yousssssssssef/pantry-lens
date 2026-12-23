#!/bin/zsh
set -eu
cd "${0:A:h}"
export PATH="/opt/homebrew/bin:/usr/local/bin:$PATH"
if curl -fsS --max-time 2 http://127.0.0.1:8731/api/info 2>/dev/null | grep -q all-MiniLM; then
    open http://127.0.0.1:8731
    exit 0
fi
runtime="$PWD/.venv"
if [[ ! -x "$runtime/bin/python" ]]; then
    if command -v uv >/dev/null; then
        uv venv --python 3.11 "$runtime"
    else
        python3.11 -m venv "$runtime"
    fi
fi
if ! cmp -s requirements.txt "$runtime/pantry-lock"; then
    if command -v uv >/dev/null; then
        uv pip install --python "$runtime/bin/python" -r requirements.txt
    else
        "$runtime/bin/python" -m pip install -r requirements.txt
    fi
    cp requirements.txt "$runtime/pantry-lock"
fi
echo 'Pantry Lens is starting. Leave this window open. Press Control-C to stop.'
( for n in {1..60}; do
    if curl -fsS http://127.0.0.1:8731/api/info 2>/dev/null | grep -q all-MiniLM; then
        open http://127.0.0.1:8731
        break
    fi
    sleep 1
done ) &
exec "$runtime/bin/python" -m uvicorn app:app --host 127.0.0.1 --port 8731
