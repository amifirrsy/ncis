#!/usr/bin/env bash
# Запуск локального ЭЦП-сервиса NCANode (https://github.com/ncanode-kz/NCANode)
# для демо-стенда НЦИС-КВЭ. Требуется Java 17+ (и curl/unzip при первой загрузке).
#
#   ./run_ncanode.sh                      — порт 14579, файлы в ./.ncanode
#   NCANODE_PORT=14580 ./run_ncanode.sh   — другой порт (тогда задайте NCANODE_URL приложению)
#   NCANODE_JAR=/path/NCANode.jar ./run_ncanode.sh — использовать уже скачанный jar
#
# Скрипт кладёт тестовый корневой сертификат стенда (app/demo_keys/demo_ca.crt)
# в кэш доверенных УЦ NCANode под URL http://127.0.0.1:8787/ncanode/demo-ca.crt,
# чтобы NCANode доверял тестовому демо-ключу. Для реальных сертификатов НУЦ РК
# используются штатные корни pki.gov.kz / root.gov.kz.
set -euo pipefail

DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

NCANODE_VERSION="${NCANODE_VERSION:-3.5.1}"
export NCANODE_PORT="${NCANODE_PORT:-14579}"
NCANODE_HOME="${NCANODE_HOME:-$DIR/.ncanode}"
JAR="${NCANODE_JAR:-$NCANODE_HOME/NCANode-${NCANODE_VERSION}.jar}"
CACHE="${NCANODE_CACHE_DIR:-$NCANODE_HOME/cache}"
DEMO_CA_URL="${NCANODE_DEMO_CA_URL:-http://127.0.0.1:8787/ncanode/demo-ca.crt}"
DEMO_CA_FILE="$DIR/app/demo_keys/demo_ca.crt"
BASE_CA_URLS="${NCANODE_BASE_CA_URLS:-http://pki.gov.kz/cert/nca_rsa.crt http://pki.gov.kz/cert/nca_gost.crt http://pki.gov.kz/cert/root_gost_2022.cer http://root.gov.kz/cert/root_gost_2020.cer http://root.gov.kz/cert/root_rsa_2020.cer http://pki.gov.kz/cert/nca_gost_2022.cer}"

if ! command -v java >/dev/null 2>&1; then
  echo "Не найден java. Установите Java 17+ (например: brew install --cask temurin) и повторите запуск." >&2
  exit 1
fi

if [ ! -f "$JAR" ]; then
  for tool in curl unzip; do
    if ! command -v "$tool" >/dev/null 2>&1; then
      echo "Не найден $tool — нужен для первой загрузки NCANode ${NCANODE_VERSION}." >&2
      exit 1
    fi
  done
  mkdir -p "$NCANODE_HOME"
  ZIP="$NCANODE_HOME/NCANode-${NCANODE_VERSION}.zip"
  URL="https://github.com/ncanode-kz/NCANode/releases/download/${NCANODE_VERSION}/NCANode-${NCANODE_VERSION}.zip"
  echo "Скачиваем NCANode ${NCANODE_VERSION} (~129 МБ) из GitHub Releases…"
  curl -fSL --retry 2 -o "$ZIP" "$URL"
  echo "Распаковываем $JAR…"
  unzip -p "$ZIP" "NCANode-${NCANODE_VERSION}.jar" > "$JAR"
  rm -f "$ZIP"
fi

if [ ! -f "$DEMO_CA_FILE" ]; then
  echo "Не найден $DEMO_CA_FILE. Запустите app/demo_keys/gen_demo_key.sh." >&2
  exit 1
fi

# Доверенный тестовый корень стенда: NCANode кэширует УЦ по SHA-1 от URL.
mkdir -p "$CACHE/ca" "$CACHE/crl"
if command -v shasum >/dev/null 2>&1; then
  CA_KEY="$(printf '%s' "$DEMO_CA_URL" | shasum -a 1 | awk '{print toupper($1)}')"
else
  CA_KEY="$(printf '%s' "$DEMO_CA_URL" | sha1sum | awk '{print toupper($1)}')"
fi
cp -f "$DEMO_CA_FILE" "$CACHE/ca/${CA_KEY}.cer"

export NCANODE_CACHE_DIR="$CACHE"
export NCANODE_CA_URL="${BASE_CA_URLS} ${DEMO_CA_URL}"

echo "Запуск NCANode на http://127.0.0.1:${NCANODE_PORT} (кэш: $CACHE)…"
# shellcheck disable=SC2086
exec java ${JAVA_OPTS:--Xmx512m} -jar "$JAR"
