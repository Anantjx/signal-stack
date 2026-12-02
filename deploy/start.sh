#!/usr/bin/env bash
set -euo pipefail

: "${SIGNAL_STACK_WEB_USER:?Set SIGNAL_STACK_WEB_USER}"
: "${SIGNAL_STACK_WEB_PASSWORD:?Set the SIGNAL_STACK_WEB_PASSWORD secret}"
umask 077
mkdir -p /tmp/signal-stack-nginx
printf '%s\n' "$SIGNAL_STACK_WEB_PASSWORD" | htpasswd -nBi "$SIGNAL_STACK_WEB_USER" > /tmp/signal-stack-nginx/htpasswd
unset SIGNAL_STACK_WEB_PASSWORD

pids=()
stop_services() {
    if ((${#pids[@]})); then
        kill "${pids[@]}" 2>/dev/null || true
        wait "${pids[@]}" 2>/dev/null || true
    fi
}
trap stop_services EXIT
trap 'exit 143' TERM INT

python -m uvicorn app.main:app --host 127.0.0.1 --port 8000 &
pids+=("$!")
python -m streamlit run ui/app.py --server.address 127.0.0.1 --server.port 8501 \
    --server.headless true --server.maxUploadSize 5 --browser.gatherUsageStats false &
pids+=("$!")
nginx -e stderr -p /tmp/signal-stack-nginx -c "$PWD/deploy/nginx.conf" -g 'daemon off;' &
pids+=("$!")
wait -n "${pids[@]}"
