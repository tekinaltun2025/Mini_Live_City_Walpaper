#!/bin/bash
# Mini City Studio'yu başlatır (zaten çalışıyorsa yalnızca tarayıcıyı açar).
D="$(cd "$(dirname "$0")" && pwd)"
if ! curl -s -m 1 http://127.0.0.1:8765/api/ping >/dev/null 2>&1; then
  nohup python3 "$D/server.py" >"$D/server.log" 2>&1 &
  for i in 1 2 3 4 5 6 7 8 9 10; do sleep 0.4; curl -s -m 1 http://127.0.0.1:8765/api/ping >/dev/null 2>&1 && break; done
fi
xdg-open http://127.0.0.1:8765 >/dev/null 2>&1
