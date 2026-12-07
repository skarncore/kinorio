declare global {
  interface Window {
    YT?: any;
    onYouTubeIframeAPIReady?: () => void;
  }
}

let ytPromise: Promise<any> | null = null;

export function loadYouTube(): Promise<any> {
  if (window.YT?.Player) return Promise.resolve(window.YT);
  if (!ytPromise) {
    ytPromise = new Promise((resolve, reject) => {
      const script = document.createElement("script");
      let settled = false;
      let timer = 0;

      // при ошибке промис нельзя оставлять в кэше: иначе один таймаут
      // навсегда отключает трейлеры до перезагрузки страницы
      const fail = (message: string) => {
        if (settled) return;
        settled = true;
        window.clearTimeout(timer);
        script.remove();
        ytPromise = null;
        reject(new Error(message));
      };

      script.src = "https://www.youtube.com/iframe_api";
      script.async = true;
      script.onerror = () => fail("YouTube API failed to load");
      window.onYouTubeIframeAPIReady = () => {
        if (settled) return;
        settled = true;
        window.clearTimeout(timer);
        resolve(window.YT);
      };
      document.head.appendChild(script);
      timer = window.setTimeout(() => fail("YouTube API timeout"), 8000);
    });
  }
  return ytPromise;
}
