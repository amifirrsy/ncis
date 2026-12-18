#!/usr/bin/env bash
# Запуск демо-стенда НЦИС-КВЭ (только стандартная библиотека Python 3).
#   ./run.sh                 — порт 8787, БД app/ncis_kve.db (создаётся при первом запуске)
#   PORT=9000 ./run.sh       — другой порт
#   ./run.sh --reset         — пересоздать демо-БД с нуля
#   ./run.sh --no-seed       — не наполнять пустую БД демо-данными
set -euo pipefail

DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$DIR"

PORT="${PORT:-8787}"
HOST="${HOST:-127.0.0.1}"
export NCIS_DB="${NCIS_DB:-$DIR/app/ncis_kve.db}"

if ! command -v python3 >/dev/null 2>&1; then
  echo "Не найден python3. Установите Python 3.10+ и повторите запуск." >&2
  exit 1
fi

exec python3 app/server.py --host "$HOST" --port "$PORT" "$@"
