// The three Mode B settings proxies: forwarded in Mode B, absent in Mode A.
//
// Kept out of `proxy.test.ts`'s ROUTES table because that table runs with
// sign-in off, where these are deliberately a bare 404.
import { afterEach, describe, expect, it, vi } from "vitest";

const ROUTES = [
  { mod: "../openlaw/account/model-access/route", method: "GET", backend: "/account/model-access" },
  { mod: "../openlaw/account/openrouter-key/route", method: "PUT", backend: "/account/openrouter-key" },
  { mod: "../openlaw/account/openrouter-key/route", method: "DELETE", backend: "/account/openrouter-key" },
  { mod: "../openlaw/models/openrouter/route", method: "GET", backend: "/models/openrouter" },
] as const;

type Handler = (req: Request) => Promise<Response>;

afterEach(() => {
  vi.resetModules();
  vi.doUnmock("@/lib/authMode");
  vi.unstubAllEnvs();
  vi.unstubAllGlobals();
});

async function load(mod: string, authEnabled: boolean) {
  vi.resetModules();
  vi.doMock("@/lib/authMode", () => ({ AUTH_ENABLED: authEnabled }));
  return (await import(/* @vite-ignore */ mod)) as Record<string, Handler>;
}

describe("Mode B settings proxies", () => {
  for (const route of ROUTES) {
    it(`${route.method} ${route.backend} forwards when sign-in is on`, async () => {
      vi.stubEnv("OPENLAW_API_URL", "http://backend.test");
      const fetchMock = vi.fn(async (..._args: unknown[]) => new Response(null, { status: 204 }));
      vi.stubGlobal("fetch", fetchMock);
      const mod = await load(route.mod, true);

      const init: RequestInit = { method: route.method };
      if (route.method === "PUT") init.body = JSON.stringify({ api_key: "k", model: "m" });
      const response = await mod[route.method](new Request("http://web/api/openlaw/x", init));

      expect(response.status).toBe(204);
      expect(fetchMock.mock.calls[0][0]).toBe(`http://backend.test${route.backend}`);
    });

    it(`${route.method} ${route.backend} is a bare 404 with sign-in off`, async () => {
      const fetchMock = vi.fn();
      vi.stubGlobal("fetch", fetchMock);
      const mod = await load(route.mod, false);

      const response = await mod[route.method](new Request("http://web/x", { method: route.method }));

      expect(response.status).toBe(404);
      expect(fetchMock).not.toHaveBeenCalled();
    });
  }

  it("refuses a cross-site attempt to swap in somebody else's key", async () => {
    // A page elsewhere planting its own key would receive every question
    // this person asks. `proxyToBackend`'s CSRF check runs first.
    vi.stubEnv("OPENLAW_API_URL", "http://backend.test");
    const fetchMock = vi.fn();
    vi.stubGlobal("fetch", fetchMock);
    const mod = await load("../openlaw/account/openrouter-key/route", true);

    const response = await mod.PUT(
      new Request("http://web/api/openlaw/account/openrouter-key", {
        method: "PUT",
        headers: { "sec-fetch-site": "cross-site", origin: "https://evil.example" },
        body: JSON.stringify({ api_key: "attacker", model: "m" }),
      }),
    );

    expect(response.status).toBe(403);
    expect(fetchMock).not.toHaveBeenCalled();
  });
});
