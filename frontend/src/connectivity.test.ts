import { describe, expect, it } from "vitest";
import { summarizeConnectivity } from "./connectivity";
import type { ConnectivityHost } from "./types";

function host(
  id: string,
  role: ConnectivityHost["role"],
  ok = true,
): ConnectivityHost {
  return {
    id,
    name: id,
    host: `${id}.example`,
    url: `https://${id}.example/`,
    role,
    ips: [],
    ok,
    status: ok ? 200 : null,
    latency_ms: 1,
    message: ok ? null : "нет ответа",
  };
}

const allOk = () => [
  host("google", "baseline"),
  host("yandex", "baseline"),
  host("tmdb_api", "required"),
  host("tmdb_images", "required"),
  host("wikidata", "required"),
  host("wikipedia", "required"),
  host("radarr_metadata", "companion"),
  host("sonarr_metadata", "companion"),
  host("tvdb_images", "companion"),
  host("telegram", "optional"),
];

describe("connectivity summary", () => {
  it("says everything works when all hosts answer", () => {
    const summary = summarizeConnectivity(allOk());
    expect(summary?.tone).toBe("ok");
  });

  it("ignores optional hosts", () => {
    const hosts = allOk().map((item) =>
      item.role === "optional" ? { ...item, ok: false } : item,
    );
    expect(summarizeConnectivity(hosts)?.tone).toBe("ok");
  });

  it("reports blocked TMDb", () => {
    const hosts = allOk().map((item) =>
      item.id === "tmdb_api" ? { ...item, ok: false } : item,
    );
    const summary = summarizeConnectivity(hosts);
    expect(summary?.tone).toBe("fail");
    expect(summary?.title).toContain("TMDb");
  });

  it("warns when only Wikidata is down", () => {
    const hosts = allOk().map((item) =>
      item.id === "wikidata" ? { ...item, ok: false } : item,
    );
    const summary = summarizeConnectivity(hosts);
    expect(summary?.tone).toBe("warn");
    expect(summary?.title).toContain("wikidata");
  });

  it("fails when Radarr metadata is blocked", () => {
    const hosts = allOk().map((item) =>
      item.id === "radarr_metadata" ? { ...item, ok: false } : item,
    );
    const summary = summarizeConnectivity(hosts);
    expect(summary?.tone).toBe("fail");
    expect(summary?.title).toContain("Метаданные");
  });

  it("still warns when baseline sites are blocked but services work", () => {
    const hosts = allOk().map((item) =>
      item.role === "baseline" ? { ...item, ok: false } : item,
    );
    expect(summarizeConnectivity(hosts)?.tone).toBe("warn");
  });

  it("returns nothing before the first check", () => {
    expect(summarizeConnectivity([])).toBeNull();
  });
});
