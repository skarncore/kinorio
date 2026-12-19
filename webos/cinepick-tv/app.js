(function () {
  "use strict";

  var STORAGE_KEY = "cinepick.webos.server";
  var FRAME_NAME = "cinepick-webos";
  var SEEK_STEP_MS = 10000;
  var PROGRESS_INTERVAL_MS = 10000;

  var KEY = {
    ENTER: 13,
    LEFT: 37,
    RIGHT: 39,
    ESC: 27,
    PLAY: 415,
    PAUSE: 19,
    PLAY_PAUSE: 10252,
    BACK: 461
  };

  function byId(id) {
    return document.getElementById(id);
  }

  var setupScreen = byId("setup");
  var setupForm = byId("setup-form");
  var serverInput = byId("server-url");
  var setupError = byId("setup-error");
  var appView = byId("app-view");
  var frame = byId("app-frame");
  var player = byId("player");
  var video = byId("video");
  var playerTitle = byId("player-title");
  var playerStatus = byId("player-status");
  var playerTime = byId("player-time");
  var playerFill = byId("player-fill");

  var active = null;
  var playerFailed = false;

  function normalizeServer(value) {
    var raw = String(value || "").trim();
    if (!raw) return null;
    if (!/^https?:\/\//i.test(raw)) raw = "http://" + raw;
    try {
      var url = new URL(raw);
      if (url.protocol !== "http:" && url.protocol !== "https:") return null;
      if (!url.hostname) return null;
      return (url.origin + url.pathname).replace(/\/+$/, "");
    } catch (err) {
      return null;
    }
  }

  function safeHttpUrl(value) {
    if (!value) return null;
    try {
      var url = new URL(String(value), frame.src || location.href);
      if (url.protocol !== "http:" && url.protocol !== "https:") return null;
      return url.toString();
    } catch (err) {
      return null;
    }
  }

  function storedServer() {
    try {
      return normalizeServer(localStorage.getItem(STORAGE_KEY));
    } catch (err) {
      return null;
    }
  }

  function saveServer(value) {
    try {
      localStorage.setItem(STORAGE_KEY, value);
    } catch (err) {
      /* без localStorage адрес останется только до перезапуска */
    }
  }

  function showSetup(message) {
    closePlayer(true);
    appView.classList.add("hidden");
    setupScreen.classList.remove("hidden");
    serverInput.value = storedServer() || "";
    setupError.textContent = message || "";
    frame.src = "about:blank";
    window.setTimeout(function () {
      try {
        serverInput.focus();
      } catch (err) {
        /* ignore */
      }
    }, 50);
  }

  function showApp(server) {
    setupScreen.classList.add("hidden");
    appView.classList.remove("hidden");
    setupError.textContent = "";
    var target = server + "/?webos=1";
    if (frame.src !== target) frame.src = target;
    window.setTimeout(function () {
      try {
        frame.focus();
      } catch (err) {
        /* ignore */
      }
    }, 100);
  }

  function formatTime(seconds) {
    var total = Math.max(0, Math.floor(Number(seconds) || 0));
    var h = Math.floor(total / 3600);
    var m = Math.floor((total % 3600) / 60);
    var s = total % 60;
    function pad(value) {
      return value < 10 ? "0" + value : String(value);
    }
    if (h > 0) return h + ":" + pad(m) + ":" + pad(s);
    return pad(m) + ":" + pad(s);
  }

  function updateTime() {
    var duration = isFinite(video.duration) ? video.duration : 0;
    var current = isFinite(video.currentTime) ? video.currentTime : 0;
    playerTime.textContent = formatTime(current) + " / " + formatTime(duration);
    playerFill.style.width = duration > 0 ? ((current / duration) * 100).toFixed(2) + "%" : "0%";
  }

  function setStatus(text) {
    playerStatus.textContent = text || "";
  }

  function sendProgress(positionMs, played) {
    if (!active || !active.itemId) return;
    try {
      frame.contentWindow.postMessage(
        {
          source: "cinepick-webos-host",
          type: "progress",
          itemId: active.itemId,
          positionMs: Math.max(0, Math.round(Number(positionMs) || 0)),
          played: Boolean(played)
        },
        "*"
      );
    } catch (err) {
      /* прогресс не должен ломать плеер */
    }
  }

  function closePlayer(skipProgress) {
    if (!active) {
      player.classList.add("hidden");
      return;
    }
    var info = active;
    if (!skipProgress && !info.ended && !playerFailed) {
      sendProgress((video.currentTime || 0) * 1000, Boolean(video.ended));
    }
    active = null;
    playerFailed = false;
    try {
      video.pause();
    } catch (err) {
      /* ignore */
    }
    video.removeAttribute("src");
    try {
      video.load();
    } catch (err) {
      /* ignore */
    }
    setStatus("");
    player.classList.add("hidden");
    try {
      frame.focus();
    } catch (err) {
      /* ignore */
    }
  }

  function openFallback() {
    var target = active && active.fallbackUrl;
    if (!target) return;
    closePlayer(true);
    frame.src = target;
    try {
      frame.focus();
    } catch (err) {
      /* ignore */
    }
  }

  function failPlayback(message) {
    playerFailed = true;
    setStatus(
      active && active.fallbackUrl
        ? message + " · OK — открыть в Jellyfin, Back — закрыть"
        : message + " · Back — закрыть"
    );
  }

  function startPlayback(payload) {
    var url = safeHttpUrl(payload.url);
    if (!url) {
      failPlayback("Некорректный адрес потока");
      return;
    }
    closePlayer(true);
    active = {
      itemId: payload.itemId ? String(payload.itemId) : "",
      title: String(payload.title || "CinePick"),
      fallbackUrl: safeHttpUrl(payload.fallbackUrl),
      durationMs: Number(payload.durationMs) || 0,
      startMs: Math.max(0, Number(payload.startMs) || 0),
      lastProgressAt: 0,
      ended: false
    };
    playerFailed = false;
    playerTitle.textContent = active.title;
    setStatus("Загрузка…");
    updateTime();
    player.classList.remove("hidden");
    video.setAttribute("autoplay", "");
    video.setAttribute("playsinline", "");
    video.setAttribute("webkit-playsinline", "");
    try {
      player.focus();
    } catch (err) {
      /* ignore */
    }
    video.src = url;
    video.load();
    var started;
    try {
      started = video.play();
    } catch (err) {
      started = null;
    }
    if (started && typeof started.catch === "function") {
      started.catch(function () {
        if (!active || playerFailed) return;
        setStatus("Нажмите OK, чтобы начать воспроизведение");
      });
    }
  }

  function togglePlayback() {
    if (!active) return;
    if (playerFailed) {
      if (active.fallbackUrl) openFallback();
      else closePlayer(true);
      return;
    }
    if (video.paused || video.ended) {
      var started = null;
      try {
        started = video.play();
      } catch (err) {
        started = null;
      }
      if (started && typeof started.catch === "function") {
        started.catch(function () {
          if (active && !playerFailed) {
            setStatus("Не удалось запустить воспроизведение");
          }
        });
      }
    } else {
      video.pause();
    }
  }

  function seekBy(deltaMs) {
    if (!active || playerFailed) return;
    var duration = video.duration;
    if (!isFinite(duration) || duration <= 0) return;
    var next = Math.max(0, Math.min(duration - 0.5, video.currentTime + deltaMs / 1000));
    try {
      video.currentTime = next;
    } catch (err) {
      /* ignore */
    }
    updateTime();
  }

  video.addEventListener("click", togglePlayback);

  video.addEventListener("loadedmetadata", function () {
    if (active && active.startMs > 0) {
      var sec = active.startMs / 1000;
      var duration = isFinite(video.duration) ? video.duration : 0;
      if (!duration || sec < duration - 1) {
        try {
          video.currentTime = sec;
        } catch (err) {
          /* ignore */
        }
      }
    }
    updateTime();
  });

  video.addEventListener("playing", function () {
    if (!active) return;
    playerFailed = false;
    setStatus("");
    updateTime();
  });

  video.addEventListener("waiting", function () {
    if (active && !playerFailed && !video.paused) setStatus("Буферизация…");
  });

  video.addEventListener("pause", function () {
    if (!active || active.ended || playerFailed) return;
    if (!video.ended) setStatus("Пауза");
  });

  video.addEventListener("timeupdate", function () {
    updateTime();
    if (!active || !active.itemId || video.paused || active.ended || playerFailed) {
      return;
    }
    var now = Date.now();
    if (now - active.lastProgressAt >= PROGRESS_INTERVAL_MS) {
      active.lastProgressAt = now;
      sendProgress((video.currentTime || 0) * 1000, false);
    }
  });

  video.addEventListener("ended", function () {
    if (!active) return;
    active.ended = true;
    sendProgress((video.currentTime || 0) * 1000, true);
    closePlayer(true);
  });

  video.addEventListener("error", function () {
    if (!active) return;
    failPlayback("Не удалось воспроизвести поток");
  });

  setupForm.addEventListener("submit", function (event) {
    event.preventDefault();
    var server = normalizeServer(serverInput.value);
    if (!server) {
      setupError.textContent = "Введите корректный HTTP- или HTTPS-адрес сервера.";
      serverInput.focus();
      return;
    }
    saveServer(server);
    showApp(server);
  });

  window.addEventListener("message", function (event) {
    if (!frame.contentWindow || event.source !== frame.contentWindow) return;
    var data = event.data;
    if (!data || data.source !== "cinepick-webos") return;
    if (data.type === "play") startPlayback(data);
  });

  document.addEventListener("keydown", function (event) {
    var code = event.keyCode || event.which;
    if (active) {
      if (code === KEY.BACK || code === KEY.ESC) {
        event.preventDefault();
        closePlayer(false);
        return;
      }
      if (
        code === KEY.ENTER ||
        code === KEY.PLAY ||
        code === KEY.PAUSE ||
        code === KEY.PLAY_PAUSE
      ) {
        event.preventDefault();
        togglePlayback();
        return;
      }
      if (code === KEY.LEFT) {
        event.preventDefault();
        seekBy(-SEEK_STEP_MS);
        return;
      }
      if (code === KEY.RIGHT) {
        event.preventDefault();
        seekBy(SEEK_STEP_MS);
        return;
      }
    }
  });

  window.addEventListener("load", function () {
    var server = storedServer();
    if (server) showApp(server);
    else showSetup("");
  });
})();
