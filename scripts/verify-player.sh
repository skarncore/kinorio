#!/usr/bin/env bash
# Автопроверка нативного плеера CinePick на подключённой приставке (D-071).
#
# Проверяет без глаз, пульта и ресивера:
#   - probe узнаёт fps до prepare() и ставит режим до первого кадра;
#   - плеер получил частоту кадров из контейнера;
#   - AFR-запрос виден в SurfaceFlinger даже на дисплее с одним режимом;
#   - запрос помечен OnlySeamless (как и задумано в плеере);
#   - если у дисплея несколько режимов — активный режим совпал с контентом;
#   - после выхода запрос AFR снят;
#   - поддержка HDR/DV и текущий формат вывода звука (PCM или passthrough).
#
# Требует только adb. Только для dev-приставки или эмулятора: на NAS не
# запускать (D-049).
#
# Использование:
#   scripts/verify-player.sh
#   URL=https://…/movie.mkv MIME=video/x-matroska FPS=23.976 scripts/verify-player.sh
#   HDR_URL=https://…/hdr10.mp4 HDR_MIME=video/mp4 scripts/verify-player.sh
#
# Коды выхода: 0 — всё, что удалось проверить, прошло; 1 — есть FAIL;
# 2 — нет adb-устройства.
set -uo pipefail

PKG="com.cinepick.tv"
ACT="$PKG/.PlayerActivity"
URL="${URL:-https://media.w3.org/2010/05/sintel/trailer.mp4}"
MIME="${MIME:-video/mp4}"
FPS="${FPS:-24}"
WAIT="${WAIT:-12}"

if [[ -z "${ADB:-}" ]]; then
  if [[ -x "$HOME/Library/Android/sdk/platform-tools/adb" ]]; then
    ADB="$HOME/Library/Android/sdk/platform-tools/adb"
  else
    ADB="adb"
  fi
fi

if ! "$ADB" get-state >/dev/null 2>&1; then
  echo "нет adb-устройства: подключите приставку или запустите эмулятор" >&2
  exit 2
fi

fails=0
skips=0
pass() { printf 'ok:   %s\n' "$*"; }
fail() { printf 'FAIL: %s\n' "$*"; fails=$((fails + 1)); }
skip() { printf 'skip: %s\n' "$*"; skips=$((skips + 1)); }

sf() { "$ADB" shell dumpsys SurfaceFlinger 2>/dev/null; }

# PlayerActivity намеренно не экспортирована, поэтому shell её запускать не
# вправе. На эмуляторе и debug-сборке am start проходит, на приставке нужен
# su (X96 X6 прошит с root). Без этого проверка на живом ТВ не стартует.
start_player() {
  local url="$1" mime="$2" out
  out=$("$ADB" shell am start -n "$ACT" -e url "$url" -e mime "$mime" 2>&1)
  if grep -q "SecurityException" <<<"$out"; then
    if "$ADB" shell 'su 0 id' 2>/dev/null | grep -q 'uid=0'; then
      out=$("$ADB" shell su 0 /system/bin/am start -n "$ACT" \
        -e url "$url" -e mime "$mime" 2>&1)
    fi
  fi
  if grep -qE "SecurityException|Error:" <<<"$out"; then
    printf '%s\n' "$out" >&2
    fail "не удалось запустить плеер: activity не экспортирована, su недоступен"
    return 1
  fi
  return 0
}

# 1. Системная настройка «Match content frame rate»: при never AFR молчит.
pref=$("$ADB" shell cmd display get-match-content-frame-rate-pref 2>/dev/null | tr -d '\r')
if [[ "$pref" == *"type: 0"* ]]; then
  fail "Match content frame rate = never, AFR выключен системой"
elif [[ -z "$pref" || "$pref" == *"Unknown command"* ]]; then
  skip "команда cmd display недоступна на этой прошивке"
else
  pass "$pref"
fi

# 2. Запуск тестового потока.
"$ADB" shell am force-stop "$PKG" >/dev/null 2>&1 || true
"$ADB" logcat -c >/dev/null 2>&1 || true
start_player "$URL" "$MIME" || true

fmt=""
for ((i = 0; i < WAIT; i++)); do
  fmt=$("$ADB" logcat -d -s CinePickPlayer 2>/dev/null \
    | sed -n 's/.*video format frameRate=\([-0-9.]*\).*/\1/p' | tail -1)
  probe=$("$ADB" logcat -d -s CinePickPlayer 2>/dev/null \
    | sed -n 's/.*AFR probe [a-z]* fps=\([0-9.]*\).*/\1/p' | tail -1)
  [[ -n "$fmt" || -n "$probe" ]] && break
  sleep 1
done

if [[ -n "$probe" ]] \
    && awk -v a="$probe" -v f="$FPS" 'BEGIN { d = a - f; if (d < 0) d = -d; exit !(d < 0.05) }'; then
  pass "AFR probe знает fps=${probe} до prepare()"
elif [[ -z "$fmt" ]]; then
  fail "плеер не сообщил частоту кадров за ${WAIT} с (поток не играет?)"
elif [[ "$fmt" == "-1"* ]]; then
  fail "контейнер не отдаёт частоту кадров (frameRate=$fmt): AFR не включится"
else
  pass "Format.frameRate=$fmt"
fi

# 2b. При известной заранее частоте режим должен быть выставлен до первого
# кадра: строка «AFR applied before first frame» идёт раньше сообщения
# декодера о формате видео.
player_log=$("$ADB" logcat -d -s CinePickPlayer 2>/dev/null)
probe_fps=$(printf '%s\n' "$player_log" \
  | sed -n 's/.*AFR probe [a-z]* fps=\([0-9.]*\).*/\1/p' | tail -1)
if [[ -n "$probe_fps" ]]; then
  pre_line=$(printf '%s\n' "$player_log" \
    | grep -n "AFR applied before first frame" | head -1 | cut -d: -f1)
  fmt_line=$(printf '%s\n' "$player_log" \
    | grep -n "video format frameRate=" | head -1 | cut -d: -f1)
  if [[ -n "$pre_line" ]] && { [[ -z "$fmt_line" ]] || (( pre_line < fmt_line )); }; then
    pass "AFR применён до первого кадра"
  else
    fail "AFR применён после старта декодера (probe был, порядок нарушен)"
  fi
else
  skip "probe не дал fps (MIME/контейнер): AFR идёт через onVideoInputFormatChanged"
fi

# 3. Запрос AFR: на Android 12+ его видно в SurfaceFlinger, на 11 —
# только в логе плеера (эта SurfaceFlinger поле не печатает).
fps_fmt=$(printf '%.2f' "$FPS")
player_log=$("$ADB" logcat -d -s CinePickPlayer 2>/dev/null)
afr_req=$(printf '%s\n' "$player_log" \
  | sed -n 's/.*AFR \([0-9.]*\)$/\1/p' | tail -1)
if sf | grep -q "requestedFrameRate: {${fps_fmt} Hz"; then
  pass "SurfaceFlinger: requestedFrameRate ${fps_fmt} Гц"
elif [[ -n "$afr_req" ]] \
    && awk -v a="$afr_req" -v f="$FPS" 'BEGIN { d = a - f; if (d < 0) d = -d; exit !(d < 0.05) }'; then
  if sf | grep -q "requestedFrameRate"; then
    fail "плеер запросил ${afr_req} Гц, но SurfaceFlinger запрос не принял"
  else
    skip "SurfaceFlinger этой версии AFR не показывает; плеер запросил ${afr_req} Гц"
  fi
else
  fail "нет ни requestedFrameRate ${fps_fmt} Гц, ни строки AFR в логе плеера"
fi

map=$(sf | sed -n '/Frame Rate (Explicit)/,/^$/p')
if [[ -n "$map" ]] && grep -q "OnlySeamless" <<<"$map"; then
  pass "AFR помечен OnlySeamless"
elif [[ -n "$map" ]] && grep -q "Always" <<<"$map"; then
  skip "AFR помечен Always: в настройках плеера выбрана стратегия «всегда»"
elif [[ -n "$map" ]] && grep -q "requestedFrameRate" <<<"$map"; then
  fail "AFR есть, но не OnlySeamless: на части ТВ это чёрный экран"
else
  skip "SurfaceFlinger не показывает политику AFR (другой Android)"
fi

# 4. Фактическая смена режима — только если режимов больше одного.
modes=$(sf | sed -n '/displayModes=/,/displayManagerPolicy=/p' \
  | grep -o 'vsyncRate=[0-9.]*' | cut -d= -f2 | sort -u)
active=$(sf | grep -m1 "activeMode=" | grep -o 'vsyncRate=[0-9.]*' | cut -d= -f2)
if [[ -z "$modes" ]]; then
  # Android 11: режимы и активный id — в dumpsys display
  display_dump=$("$ADB" shell dumpsys display 2>/dev/null)
  modes=$(printf '%s\n' "$display_dump" | grep -o 'fps=[0-9.]*' \
    | cut -d= -f2 | sort -u)
  active_id=$(printf '%s\n' "$display_dump" \
    | sed -n 's/.*mActiveModeId=\([0-9][0-9]*\).*/\1/p' | head -1)
  active=$(printf '%s\n' "$display_dump" \
    | grep -o "id=${active_id}[^}]*fps=[0-9.]*" \
    | grep -o 'fps=[0-9.]*' | cut -d= -f2 | head -1)
fi
mode_count=$(printf '%s\n' "$modes" | grep -c . || true)
if (( mode_count > 1 )); then
  if awk -v a="$active" -v f="$FPS" 'BEGIN { d = a - f; if (d < 0) d = -d; exit !(d < 0.05) }'; then
    pass "активный режим ${active} Гц совпал с контентом"
  else
    fail "активный режим ${active} Гц, ожидался ${FPS} Гц"
  fi
else
  skip "у дисплея один режим (${active:-?} Гц): фактическую смену не проверить"
fi

# 5. HDR/DV: сначала возможности HWC, потом (если задан сэмпл) dataspace.
hwc=$(sf | grep -m1 "HWC Support:")
if [[ "$hwc" == *"hdr10=true"* || "$hwc" == *"dv=true"* ]]; then
  echo "HDR: ${hwc#"${hwc%%[![:space:]]*}"}"
  if [[ -n "${HDR_URL:-}" ]]; then
    "$ADB" shell am force-stop "$PKG" >/dev/null 2>&1 || true
    start_player "$HDR_URL" "${HDR_MIME:-video/mp4}" || true
    sleep 6
    if ds=$(sf | grep -m1 -E "dataspace=.*BT2020|dataspace=.*PQ|dataspace=.*HLG"); then
      pass "HDR-вывод: $ds"
    else
      fail "HDR-контент, но dataspace не BT2020/PQ"
    fi
  else
    skip "HDR поддерживается, но HDR_URL не задан"
  fi
else
  skip "HDR/DV не поддерживается дисплеем или HWC"
fi

# 6. Звук: passthrough виден по формату HAL, иначе это PCM.
caps=$("$ADB" logcat -d -s CinePickPlayer 2>/dev/null \
  | sed -n 's/.*audio passthrough: //p' | tail -1)
if [[ -n "$caps" ]]; then
  pass "audio caps: $caps"
else
  skip "плеер не сообщил аудио-возможности (старая сборка?)"
fi

audio=$("$ADB" shell dumpsys media.audio_flinger 2>/dev/null \
  | grep -m1 -E "AUDIO_FORMAT_(IEC61937|AC3|EAC3|DTS|DTS_HD|TRUEHD)" || true)
if [[ -n "$audio" ]]; then
  pass "passthrough: ${audio#"${audio%%[![:space:]]*}"}"
else
  skip "сейчас PCM: для passthrough нужен поток с AC-3/DTS и ресивер"
fi

# 7. Меню дорожек: UP открывает список, в нём есть аудио или субтитры.
"$ADB" shell input keyevent 19 >/dev/null 2>&1 || true
sleep 1
if "$ADB" shell uiautomator dump /sdcard/cinepick-ui.xml >/dev/null 2>&1 \
  && "$ADB" shell cat /sdcard/cinepick-ui.xml 2>/dev/null | grep -qE "Аудио:|Субтитры:"; then
  pass "меню дорожек открывается"
else
  skip "uiautomator недоступен или в потоке нет дорожек"
fi
"$ADB" shell input keyevent 4 >/dev/null 2>&1 || true

# 7. После выхода запрос AFR должен исчезнуть.
"$ADB" shell am force-stop "$PKG" >/dev/null 2>&1 || true
sleep 1
if sf | grep -A1 "SurfaceView\[$PKG" | grep -q "requestedFrameRate"; then
  fail "после выхода AFR-запрос остался"
elif "$ADB" logcat -d -s CinePickPlayer 2>/dev/null | grep -q "AFR reset"; then
  pass "после выхода AFR снят (AFR reset в логе)"
else
  pass "после выхода AFR-запрос снят"
fi

echo
if (( fails > 0 )); then
  echo "итог: FAIL ($fails), skip $skips"
  exit 1
fi
echo "итог: ok, skip $skips"
exit 0
