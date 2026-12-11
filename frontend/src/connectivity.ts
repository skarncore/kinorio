import type { ConnectivityHost } from "./types";

export interface ConnectivitySummary {
  tone: "ok" | "warn" | "fail";
  title: string;
  text: string;
}

function names(hosts: ConnectivityHost[]): string {
  return hosts.map((host) => host.name).join(", ");
}

/**
 * Вердикт по проверке внешних адресов.
 *
 * Контрольные сайты (Google, Яндекс) отвечают только за диагностику: если
 * TMDb работает, а они нет — CinePick это не мешает. А вот метаданные
 * Radarr и Sonarr — отдельная группа: без них библиотека живёт, но новые
 * фильмы и сериалы не добавляются.
 */
export function summarizeConnectivity(
  hosts: ConnectivityHost[],
): ConnectivitySummary | null {
  if (!hosts.length) return null;

  const baseline = hosts.filter((host) => host.role === "baseline");
  const required = hosts.filter((host) => host.role === "required");
  const companions = hosts.filter((host) => host.role === "companion");
  const internet = baseline.some((host) => host.ok);
  const requiredFailed = required.filter((host) => !host.ok);
  const companionFailed = companions.filter((host) => !host.ok);
  const tmdbFailed = required.some(
    (host) =>
      (host.id === "tmdb_api" || host.id === "tmdb_images") && !host.ok,
  );

  if (!internet && (requiredFailed.length || companionFailed.length)) {
    return {
      tone: "fail",
      title: "Сервер не видит интернет",
      text:
        "Ни Google, ни Яндекс не ответили, а нужные сервисы недоступны. " +
        "Проверьте сеть, DNS, VPN или прокси на сервере CinePick.",
    };
  }
  if (!internet) {
    return {
      tone: "warn",
      title: "Внешние сервисы доступны, но Google и Яндекс не отвечают",
      text:
        "На работу CinePick это не влияет: контрольные сайты нужны только " +
        "для диагностики.",
    };
  }
  if (tmdbFailed) {
    return {
      tone: "fail",
      title: "Интернет работает, но TMDb недоступен",
      text:
        "Google или Яндекс отвечают, а TMDb — нет. Обычно это блокировка на " +
        "стороне провайдера, DNS-заглушка или фильтрация. Именно поэтому ключ " +
        "не проходит проверку. Помогает TMDB_BASE_URL=https://api.tmdb.org/3.",
    };
  }
  if (requiredFailed.length) {
    return {
      tone: "warn",
      title: `TMDb работает, но ${names(requiredFailed)} недоступны`,
      text:
        "Каталог, поиск и постеры работают, а страница персоны останется без " +
        "биографии, связей или наград.",
    };
  }
  if (companionFailed.length) {
    return {
      tone: "fail",
      title: `Метаданные Radarr и Sonarr недоступны: ${names(companionFailed)}`,
      text:
        "Новые фильмы и сериалы добавляться не будут: Radarr и Sonarr не " +
        "смогут получить метаданные и ответят ошибкой 500. Обычно это " +
        "блокировка на стороне провайдера или DNS-заглушка.",
    };
  }
  return {
    tone: "ok",
    title: "Интернет работает, внешние адреса доступны",
    text:
      "Сервер видит TMDb, Wikidata, Википедию и метаданные Radarr и Sonarr. " +
      "Можно вставлять ключ.",
  };
}
