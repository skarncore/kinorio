#!/bin/sh
# Подготавливает Node.js 20+ для установщика CinePick и запускает install.mjs.
#
# Если на компьютере нет Node.js 20+, скрипт скачивает официальную сборку
# с nodejs.org в папку .runtime рядом с установщиком и проверяет SHA-256.
set -u

ROOT="$(cd "$(dirname "$0")" && pwd)"
NODE_VERSION="v24.24.0"
RUNTIME_DIR="$ROOT/.runtime"
NODE_DIR="$RUNTIME_DIR/node"

node_usable() {
  bin="$1"
  [ -x "$bin" ] || return 1
  major="$("$bin" -p "process.versions.node.split('.')[0]" 2>/dev/null || echo 0)"
  [ "${major:-0}" -ge 20 ] 2>/dev/null || return 1
  # Для @webos-tools/cli нужен npx (входит в официальную сборку Node.js).
  if command -v npx >/dev/null 2>&1; then
    return 0
  fi
  [ -f "$(dirname "$bin")/../lib/node_modules/npm/bin/npx-cli.js" ]
}

NODE_BIN=""
if command -v node >/dev/null 2>&1 && node_usable "$(command -v node)"; then
  NODE_BIN="$(command -v node)"
elif [ -x "$NODE_DIR/bin/node" ] && node_usable "$NODE_DIR/bin/node"; then
  NODE_BIN="$NODE_DIR/bin/node"
fi

if [ -z "$NODE_BIN" ]; then
  case "$(uname -s)" in
    Darwin) platform="darwin" ;;
    Linux) platform="linux" ;;
    *)
      echo "ОС $(uname -s) не поддерживается автоустановщиком (нужны Windows, macOS или Linux)."
      exit 1
      ;;
  esac
  case "$(uname -m)" in
    x86_64|amd64) arch="x64" ;;
    arm64|aarch64) arch="arm64" ;;
    *)
      echo "Архитектура $(uname -m) не поддерживается автоустановщиком."
      exit 1
      ;;
  esac

  archive="node-$NODE_VERSION-$platform-$arch.tar.gz"
  base_url="https://nodejs.org/dist/$NODE_VERSION"
  echo "Node.js 20+ не найден — скачиваю официальную сборку $NODE_VERSION ($platform-$arch, ~30–50 МБ)..."
  mkdir -p "$RUNTIME_DIR" || exit 1
  TMP_DIR="$RUNTIME_DIR/tmp-$$"
  rm -rf "$TMP_DIR"
  if ! mkdir -p "$TMP_DIR"; then
    echo "Не удалось создать папку $TMP_DIR."
    exit 1
  fi

  fail() {
    echo "$1"
    rm -rf "$TMP_DIR"
    exit 1
  }

  if command -v curl >/dev/null 2>&1; then
    curl -fL --retry 2 --progress-bar -o "$TMP_DIR/$archive" "$base_url/$archive" ||
      fail "Не удалось скачать Node.js. Проверьте интернет и повторите запуск."
    curl -fsSL --retry 2 -o "$TMP_DIR/SHASUMS256.txt" "$base_url/SHASUMS256.txt" ||
      fail "Не удалось скачать контрольные суммы Node.js. Повторите запуск."
  elif command -v wget >/dev/null 2>&1; then
    wget -O "$TMP_DIR/$archive" "$base_url/$archive" ||
      fail "Не удалось скачать Node.js. Проверьте интернет и повторите запуск."
    wget -O "$TMP_DIR/SHASUMS256.txt" "$base_url/SHASUMS256.txt" ||
      fail "Не удалось скачать контрольные суммы Node.js. Повторите запуск."
  else
    fail "Для скачивания Node.js нужен curl или wget."
  fi

  if command -v shasum >/dev/null 2>&1; then
    actual="$(shasum -a 256 "$TMP_DIR/$archive" | awk '{print $1}')"
  elif command -v sha256sum >/dev/null 2>&1; then
    actual="$(sha256sum "$TMP_DIR/$archive" | awk '{print $1}')"
  else
    fail "Не найден инструмент проверки SHA-256 (shasum или sha256sum)."
  fi
  expected="$(awk -v name="$archive" '$2 == name { print $1 }' "$TMP_DIR/SHASUMS256.txt")"
  if [ -z "$expected" ] || [ "$actual" != "$expected" ]; then
    fail "Контрольная сумма Node.js не совпала — скачивание повреждено. Повторите запуск."
  fi

  echo "Распаковываю Node.js..."
  mkdir -p "$TMP_DIR/extract" || fail "Не удалось создать папку для распаковки."
  tar -xzf "$TMP_DIR/$archive" -C "$TMP_DIR/extract" ||
    fail "Не удалось распаковать архив Node.js."
  extracted="$TMP_DIR/extract/node-$NODE_VERSION-$platform-$arch"
  if [ ! -x "$extracted/bin/node" ]; then
    fail "В архиве Node.js не найден исполняемый файл."
  fi
  rm -rf "$NODE_DIR"
  mv "$extracted" "$NODE_DIR" || fail "Не удалось установить Node.js в $NODE_DIR."
  rm -rf "$TMP_DIR"
  NODE_BIN="$NODE_DIR/bin/node"
  echo "Node.js установлен: $("$NODE_BIN" -v)"
fi

export PATH="$(dirname "$NODE_BIN"):$PATH"
exec "$NODE_BIN" "$ROOT/install.mjs" "$@"
