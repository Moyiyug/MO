#!/usr/bin/env bash
# Fresh isolated MO stack for real-frontend tests: new sqlite DB + runtime dir, own ports.
# usage: e2e_stack.sh <name> <api_port> <web_port> <kernel:on|off>   (expects DEEPSEEK_API_KEY in env)
set -euo pipefail
NAME=$1 API=$2 WEB=$3 K=$4
ROOT=$(cd "$(dirname "$0")/../.." && pwd); D=/tmp/mo-e2e/$NAME
for p in $API $WEB; do pid=$(ss -ltnp "sport = :$p" | grep -o "pid=[0-9]*" | cut -d= -f2 | head -1 || true); [ -n "$pid" ] && kill "$pid" && sleep 1 || true; done
rm -rf "$D"; mkdir -p "$D/runtime" "$D/sessions" "$D/ws"
cp -r "$ROOT/apps/api/mo_api/kernel" "$D/ws/mo-kernel"
export RUNTIME_DIR=$D/runtime DATABASE_URL=sqlite:///$D/runtime/mo.db CHECKPOINT_DB_PATH=$D/runtime/ckpt.db \
  EXECUTE_CHECKPOINT_DB_PATH=$D/runtime/exec.db CHROMA_INDEX_DIR=$D/runtime/chroma PAPER_INDEX_DIR=$D/runtime/papers \
  MO_KERNEL_SESSION_DIR=$D/sessions MO_KERNEL_WORKSPACE_ROOT=$D/ws MO_AGENT_KERNEL=$K
if [ "$K" = on ]; then for f in PROPOSAL GUIDED REPORT QA REPO COMPACTION FROZEN_TOOLS MEMORY; do export MO_KERNEL_$f=on; done; fi
export MO_CACHE_LOG=$D/cache.jsonl MO_PROMPT_TRACE=$D/prompt-trace
cd "$ROOT/apps/api" && setsid nohup .venv/bin/python -m uvicorn mo_api.main:app --host 127.0.0.1 --port "$API" < /dev/null > "$D/api.log" 2>&1 &
echo $! > "$D/api.pid"
cd "$ROOT/apps/web" && VITE_API_BASE_URL=http://127.0.0.1:$API setsid nohup ./node_modules/.bin/vite --host 127.0.0.1 --port "$WEB" --strictPort < /dev/null > "$D/web.log" 2>&1 &
echo $! > "$D/web.pid"
for i in $(seq 60); do curl -sf "http://127.0.0.1:$API/health" >/dev/null 2>&1 && break; sleep 1; done
echo "stack $NAME api=$API web=$WEB kernel=$K dir=$D"
