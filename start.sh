#!/usr/bin/env bash
# start.sh — one-command environment starter (idempotent, safe to re-run).
# Steps: 1) Docker daemon, 2) bridge container + port probe, 3) host executor.
# Comments in English; user-visible text in Russian. Stdlib/bash only.
set -u

# Always operate from the project root (the script's own directory).
cd "$(dirname "$0")"

BRIDGE_PORT="${BRIDGE_PORT:-8765}"
CONTAINER="work-marketing-bridge-1"

DOCKER_OK=0
BRIDGE_OK=0
EXEC_OK=0
DOCKER_MSG=""
BRIDGE_MSG=""
EXEC_MSG=""
FAIL_REASON=""

# --- Step 1: Docker daemon ---
if docker ps >/dev/null 2>&1; then
  DOCKER_OK=1
  DOCKER_MSG="Docker: уже работает"
else
  echo "Docker не отвечает — запускаю dockerd..."
  sudo -n nohup dockerd > /tmp/dockerd.log 2>&1 &
  # Poll up to ~30s until the daemon answers.
  for _ in $(seq 1 30); do
    if docker ps >/dev/null 2>&1; then
      DOCKER_OK=1
      break
    fi
    sleep 1
  done
  if [ "$DOCKER_OK" -eq 1 ]; then
    DOCKER_MSG="Docker: запущен скриптом"
  else
    DOCKER_MSG="Docker: НЕ ЗАПУЩЕН"
    FAIL_REASON="docker failed to start — see /tmp/dockerd.log"
  fi
fi

# --- Step 2: Bridge container ---
if [ "$DOCKER_OK" -eq 1 ]; then
  RUNNING=""
  if docker ps --format '{{.Names}}' 2>/dev/null | grep -qx "$CONTAINER"; then
    RUNNING="yes"
  else
    RUNNING="no"
  fi
  if [ "$RUNNING" = "yes" ]; then
    BRIDGE_MSG="Мост: уже работает"
  else
    echo "Мост не запущен — запускаю docker compose..."
    if docker compose up -d >/dev/null 2>&1; then
      BRIDGE_MSG="Мост: запущен скриптом"
    else
      BRIDGE_MSG="Мост: НЕ ЗАПУЩЕН (docker compose up -d завершился с ошибкой)"
      FAIL_REASON="bridge failed to start — docker compose up -d returned an error"
    fi
  fi
  # Wait (max ~20s) until the bridge port accepts connections.
  if [ -z "$FAIL_REASON" ]; then
    PORT_OPEN=0
    for _ in $(seq 1 20); do
      if python3 -c "import socket,sys; sys.exit(0 if socket.socket().connect_ex(('127.0.0.1', $BRIDGE_PORT)) == 0 else 1)" >/dev/null 2>&1; then
        PORT_OPEN=1
        break
      fi
      sleep 1
    done
    if [ "$PORT_OPEN" -eq 1 ]; then
      BRIDGE_OK=1
    else
      BRIDGE_MSG="Мост: НЕ ОТВЕЧАЕТ (порт $BRIDGE_PORT не открылся за 20с)"
      FAIL_REASON="bridge port $BRIDGE_PORT did not open within 20s — see docker compose logs"
    fi
  fi
else
  BRIDGE_MSG="Мост: пропущен (нет Docker)"
fi

# --- Step 3: Host executor ---
if pgrep -f "python3 bridge/host_executor.py" >/dev/null 2>&1; then
  EXEC_OK=1
  EXEC_MSG="Помощник: уже работает"
else
  echo "Помощник не запущен — запускаю host_executor..."
  # PIPELINE_MODEL can be overridden from the environment; default stays qwen flash.
  PIPELINE_MODEL="${PIPELINE_MODEL:-opencode-go/qwen3.8-flash}" nohup python3 bridge/host_executor.py >> .pipeline-executor.log 2>&1 &
  # Give it a moment, then verify it stayed up.
  sleep 2
  if pgrep -f "python3 bridge/host_executor.py" >/dev/null 2>&1; then
    EXEC_OK=1
    EXEC_MSG="Помощник: запущен скриптом"
  else
    EXEC_MSG="Помощник: НЕ ЗАПУЩЕН"
    FAIL_REASON="executor failed to start — see .pipeline-executor.log"
  fi
fi

# --- Final status ---
echo "$DOCKER_MSG"
echo "$BRIDGE_MSG"
echo "$EXEC_MSG"

if [ -z "$FAIL_REASON" ] && [ "$DOCKER_OK" -eq 1 ] && [ "$BRIDGE_OK" -eq 1 ] && [ "$EXEC_OK" -eq 1 ]; then
  echo "Всё работает — можно открывать карточку и жать Send snapshot"
  exit 0
else
  echo "ОШИБКА: $FAIL_REASON"
  exit 1
fi
