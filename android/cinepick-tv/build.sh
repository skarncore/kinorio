#!/bin/sh
# Сборка APK CinePick TV (D-071).
#
# Gradle в репозитории не лежит: скрипт скачивает дистрибутив по пину в
# .tooling/ и проверяет SHA-256. Нужны JDK 17, Android SDK (platform
# android-35, build-tools 35.0.0) и сеть для зависимостей Media3.
set -eu

ROOT="$(cd "$(dirname "$0")" && pwd)"
SDK="${ANDROID_HOME:-$HOME/Library/Android/sdk}"
BT="$SDK/build-tools/35.0.0"
JAVA_HOME="${JAVA_HOME:-/Library/Java/JavaVirtualMachines/axiomjdk-jdk-17.jdk/Contents/Home}"

GRADLE_VERSION="8.9"
GRADLE_SHA256="d725d707bfabd4dfdc958c624003b3c80accc03f7037b5122c4b1d0ef15cecab"

cd "$ROOT"

# SemVer: MAJOR.MINOR.PATCH из файла version, PATCH растёт на каждой сборке.
# versionCode — номер коммита, он всегда монотонно растёт (нужно Android).
VERSION_FILE="$ROOT/version"
if [ ! -f "$VERSION_FILE" ]; then
  echo "1.0.0" > "$VERSION_FILE"
fi
BASE=$(head -1 "$VERSION_FILE" | tr -d '[:space:]')
MAJOR=${BASE%%.*}
REST=${BASE#*.}
MINOR=${REST%%.*}
PATCH=${REST#*.}
BUMP="${BUMP:-patch}"
case "$BUMP" in
  major) MAJOR=$((MAJOR + 1)); MINOR=0; PATCH=0 ;;
  minor) MINOR=$((MINOR + 1)); PATCH=0 ;;
  *) PATCH=$((PATCH + 1)) ;;
esac
VERSION_NAME="$MAJOR.$MINOR.$PATCH"
echo "$VERSION_NAME" > "$VERSION_FILE"
VERSION_CODE=$(git -C "$ROOT/../.." rev-list --count HEAD 2>/dev/null || echo 1)
echo "версия APK: $VERSION_NAME (code $VERSION_CODE)"
printf '{"version_name":"%s","version_code":%s}\n' "$VERSION_NAME" "$VERSION_CODE" \
  > "$ROOT/version.json"

# Gradle без wrapper: дистрибутив качается один раз в .tooling/.
TOOLING="$ROOT/.tooling"
GRADLE_BIN="$TOOLING/gradle-$GRADLE_VERSION/bin/gradle"
if [ ! -x "$GRADLE_BIN" ]; then
  mkdir -p "$TOOLING"
  ZIP="$TOOLING/gradle-$GRADLE_VERSION-bin.zip"
  echo "скачиваем Gradle $GRADLE_VERSION…"
  curl -fL --retry 3 -o "$ZIP" \
    "https://services.gradle.org/distributions/gradle-$GRADLE_VERSION-bin.zip"
  echo "$GRADLE_SHA256  $ZIP" | shasum -a 256 -c -
  unzip -q -o "$ZIP" -d "$TOOLING"
  rm -f "$ZIP"
fi

# AGP иначе не найдёт SDK: ANDROID_HOME может быть пустым.
printf 'sdk.dir=%s\n' "$SDK" > "$ROOT/local.properties"

JAVA_HOME="$JAVA_HOME" ANDROID_HOME="$SDK" \
  "$GRADLE_BIN" --no-daemon -p "$ROOT" \
  -PappVersionName="$VERSION_NAME" -PappVersionCode="$VERSION_CODE" \
  assembleDebug

# JVM-тесты чистой логики (AFR) — без приставки и без эмулятора.
if [ "${RUN_TESTS:-0}" = "1" ]; then
  echo "тесты JVM…"
  JAVA_HOME="$JAVA_HOME" ANDROID_HOME="$SDK" \
    "$GRADLE_BIN" --no-daemon -p "$ROOT" testDebugUnitTest
fi

APK_BUILT=$(find "$ROOT/out/outputs/apk/debug" -maxdepth 1 -name '*.apk' | head -1)
if [ -z "$APK_BUILT" ]; then
  echo "APK не найден в out/outputs/apk/debug" >&2
  exit 1
fi
cp "$APK_BUILT" "$ROOT/cinepick-tv.apk"

"$BT/apksigner" verify --print-certs "$ROOT/cinepick-tv.apk"
echo "готово: $ROOT/cinepick-tv.apk"
