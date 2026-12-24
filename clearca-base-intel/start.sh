#!/usr/bin/env bash
# Start (or restart) the ClearCA Base Intel API + cloudflared quick tunnel.
# Quick-tunnel URLs change on restart; this rewrites PUBLIC_URL.txt and restarts uvicorn so the 402 resource URL matches.
set -euo pipefail
cd "$(dirname "$0")"
PORT=8405
if [ -f uvicorn.pid ]; then kill "$(cat uvicorn.pid)" 2>/dev/null || true; fi
if [ -f cloudflared.pid ]; then kill "$(cat cloudflared.pid)" 2>/dev/null || true; fi
sleep 1
rm -f PUBLIC_URL.txt
nohup .venv/bin/uvicorn app:app --host 0.0.0.0 --port "$PORT" > uvicorn.log 2>&1 &
echo $! > uvicorn.pid
nohup /home/box/.local/bin/cloudflared tunnel --url "http://127.0.0.1:$PORT" --no-autoupdate --protocol http2 > cloudflared.log 2>&1 &
echo $! > cloudflared.pid
for i in $(seq 1 30); do
  URL=$(grep -o 'https://[a-z0-9-]*.trycloudflare.com' cloudflared.log | head -1 || true)
  [ -n "$URL" ] && break; sleep 1
done
echo "$URL" > PUBLIC_URL.txt
kill "$(cat uvicorn.pid)" 2>/dev/null || true; sleep 1
nohup .venv/bin/uvicorn app:app --host 0.0.0.0 --port "$PORT" > uvicorn.log 2>&1 &
echo $! > uvicorn.pid
sleep 8
echo "public: $URL"
