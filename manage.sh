#!/usr/bin/env bash
# manage.sh — LRS System management CLI
# Usage: ./manage.sh <command> [args]
#
# Commands (local):
#   start           Start the FastAPI server locally (uvicorn)
#   stop            Stop a running server (kills uvicorn process)
#   test            Run all pytest tests
#   health          Check server health
#
# Commands (trade lifecycle):
#   close           Close an open trade  (--id ID --exit PRICE --reason "text")
#   open            List all open trades
#   history         List recent closed trades  [--limit N]
#   import          Sync trades.json → vault.csv
#   stats           Print vault stats report
#
# Commands (agent):
#   sync            Manually trigger the 5 PM brain sync
#   reset           Reset agent session (called at 6 PM automatically)
#   brain           Show current brain.json
#
# Commands (Docker / production):
#   docker-start    Build and start with docker compose
#   docker-stop     Stop docker compose services
#   docker-logs     Tail docker compose logs
#   docker-rebuild  Rebuild image and restart (after code changes)

set -euo pipefail

BASE_URL="${LRS_BASE_URL:-http://localhost:8000}"
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"

# ── Helpers ───────────────────────────────────────────────────────────

_require_server() {
    if ! curl -sf "${BASE_URL}/health" > /dev/null 2>&1; then
        echo "ERROR: Server not reachable at ${BASE_URL}. Run: ./manage.sh start"
        exit 1
    fi
}

_json_get() {
    curl -sf "${BASE_URL}${1}" | python3 -m json.tool
}

_json_post() {
    local endpoint="$1"
    local body="${2:-{}}"
    curl -sf -X POST "${BASE_URL}${endpoint}" \
        -H "Content-Type: application/json" \
        -d "${body}" | python3 -m json.tool
}

# ── Commands ──────────────────────────────────────────────────────────

cmd_start() {
    echo "[LRS] Starting server..."
    cd "${SCRIPT_DIR}"
    python3 -m uvicorn main:app --host 0.0.0.0 --port 8000 --reload
}

cmd_stop() {
    echo "[LRS] Stopping server..."
    pkill -f "uvicorn main:app" && echo "Server stopped." || echo "No running server found."
}

cmd_test() {
    echo "[LRS] Running tests..."
    cd "${SCRIPT_DIR}"
    python3 -m pytest tests/ -v
}

cmd_health() {
    _require_server
    _json_get "/health"
}

cmd_close() {
    _require_server
    local trade_id="" exit_price="" reason=""

    while [[ $# -gt 0 ]]; do
        case "$1" in
            --id)     trade_id="$2";    shift 2 ;;
            --exit)   exit_price="$2";  shift 2 ;;
            --reason) reason="$2";      shift 2 ;;
            *) echo "Unknown arg: $1"; exit 1 ;;
        esac
    done

    if [[ -z "$trade_id" || -z "$exit_price" || -z "$reason" ]]; then
        echo "Usage: ./manage.sh close --id TRADE_ID --exit PRICE --reason \"text\""
        exit 1
    fi

    body=$(python3 -c "import json; print(json.dumps({'trade_id': '${trade_id}', 'exit_price': ${exit_price}, 'exit_reason': '${reason}'}))")
    _json_post "/trades/close" "$body"
}

cmd_open() {
    _require_server
    _json_get "/trades/open"
}

cmd_history() {
    _require_server
    local limit=50
    while [[ $# -gt 0 ]]; do
        case "$1" in
            --limit) limit="$2"; shift 2 ;;
            *) shift ;;
        esac
    done
    _json_get "/trades/history?limit=${limit}"
}

cmd_import() {
    _require_server
    _json_post "/vault/import"
}

cmd_stats() {
    if curl -sf "${BASE_URL}/health" > /dev/null 2>&1; then
        _json_get "/vault/stats"
    else
        # Fallback: run directly without server
        cd "${SCRIPT_DIR}"
        python3 -m tools.vault_stats
    fi
}

cmd_sync() {
    _require_server
    echo "[LRS] Triggering manual brain sync..."
    _json_post "/sync"
}

cmd_reset() {
    _require_server
    echo "[LRS] Resetting agent session..."
    _json_post "/agents/reset"
}

cmd_brain() {
    _require_server
    _json_get "/brain"
}

cmd_docker_start() {
    echo "[LRS] Building and starting with Docker Compose..."
    cd "${SCRIPT_DIR}"
    docker compose up -d --build
    echo "[LRS] Waiting for server..."
    for i in $(seq 1 12); do
        if curl -sf "${BASE_URL}/health" > /dev/null 2>&1; then
            echo "[LRS] Server ready."
            curl -sf "${BASE_URL}/health" | python3 -m json.tool
            return
        fi
        sleep 3
    done
    echo "[LRS] ERROR: Server did not start in time. Check: docker compose logs"
}

cmd_docker_stop() {
    echo "[LRS] Stopping Docker Compose services..."
    cd "${SCRIPT_DIR}"
    docker compose down
}

cmd_docker_logs() {
    cd "${SCRIPT_DIR}"
    docker compose logs -f
}

cmd_docker_rebuild() {
    echo "[LRS] Rebuilding and restarting..."
    cd "${SCRIPT_DIR}"
    docker compose down
    docker compose build --no-cache
    docker compose up -d
    echo "[LRS] Rebuild complete."
}

# ── Dispatch ──────────────────────────────────────────────────────────

COMMAND="${1:-help}"
shift || true

case "$COMMAND" in
    start)          cmd_start ;;
    stop)           cmd_stop ;;
    test)           cmd_test ;;
    health)         cmd_health ;;
    close)          cmd_close "$@" ;;
    open)           cmd_open ;;
    history)        cmd_history "$@" ;;
    import)         cmd_import ;;
    stats)          cmd_stats ;;
    sync)           cmd_sync ;;
    reset)          cmd_reset ;;
    brain)          cmd_brain ;;
    docker-start)   cmd_docker_start ;;
    docker-stop)    cmd_docker_stop ;;
    docker-logs)    cmd_docker_logs ;;
    docker-rebuild) cmd_docker_rebuild ;;
    help|*)
        echo "Usage: ./manage.sh <command> [args]"
        echo ""
        echo "Local:"
        echo "  start              Start the FastAPI server (uvicorn)"
        echo "  stop               Stop a running server"
        echo "  test               Run all pytest tests"
        echo "  health             Check server health"
        echo ""
        echo "Trade lifecycle:"
        echo "  close              Close an open trade"
        echo "                     --id ID --exit PRICE --reason \"text\""
        echo "  open               List all open trades"
        echo "  history            List recent closed trades [--limit N]"
        echo "  import             Sync trades.json → vault.csv"
        echo "  stats              Print vault stats report"
        echo ""
        echo "Agent:"
        echo "  sync               Manually trigger the 5 PM brain sync"
        echo "  reset              Reset agent session"
        echo "  brain              Show current brain.json"
        echo ""
        echo "Docker / production:"
        echo "  docker-start       Build and start with docker compose"
        echo "  docker-stop        Stop docker compose services"
        echo "  docker-logs        Tail docker compose logs"
        echo "  docker-rebuild     Rebuild image and restart"
        ;;
esac
