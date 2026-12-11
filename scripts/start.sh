#!/bin/bash
# Restart paper trading on InstaBox dev after a resume/suspend.
# Run on the dev machine: bash /data/workspace/paper-trading/scripts/start.sh
set -u
cd /data/workspace/paper-trading
pkill -f "streamlit run app/app.py" 2>/dev/null || true
pkill -f "cloudflared tunnel" 2>/dev/null || true
sleep 2
./venv/bin/streamlit run app/app.py --server.port 8501 --server.address 0.0.0.0 > /tmp/streamlit.log 2>&1 &
cloudflared tunnel --config /data/home/.cloudflared/config.yml run > /tmp/cloudflared.log 2>&1 &
sleep 10
curl -s -o /dev/null -w "localhost:8501 %{http_code}\n" http://127.0.0.1:8501/
curl -s -m 20 -A "Mozilla/5.0" -o /dev/null -w "paper.nasspace.my.id %{http_code}\n" https://paper.nasspace.my.id/
