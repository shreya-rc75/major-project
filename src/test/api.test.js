import { describe, expect, it } from "vitest";
import api, { ApiError, parseError, setAccessToken } from "../services/api.js";
import { err, mockFetch } from "./helpers.js";

describe("api client", () => {
  it("turns backend error envelopes into ApiError with a readable message", async () => {
    const res = new Response(JSON.stringify({ error: { code: "validation_error", message: "Invalid request data",
      details: [{ field: "full_name", message: "Field required" }] } }), { status: 422 });
    const e = await parseError(res);
    expect(e).toBeInstanceOf(ApiError);
    expect(e.status).toBe(422);
    expect(e.message).toBe("full_name: Field required");
  });

  it("sends the bearer token and silently refreshes once on 401", async () => {
    let first = true;
    const { calls } = mockFetch({
      "GET /api/patients": () => (first ? ((first = false), err(401, "unauthorized", "expired")) : [200, { items: [], total: 0, page: 1, size: 20 }]),
      "POST /api/auth/refresh": () => [200, { access_token: "new-token", user: {} }],
    });
    setAccessToken("old-token");
    const page = await api.listPatients({ q: "asha", page: 1 });
    expect(page.total).toBe(0);
    expect(calls.map((c) => c.key)).toEqual(["GET /api/patients", "POST /api/auth/refresh", "GET /api/patients"]);
    expect(calls[0].headers.Authorization).toBe("Bearer old-token");
    expect(calls[2].headers.Authorization).toBe("Bearer new-token");
  });

  it("reports network failures clearly", async () => {
    globalThis.fetch = () => Promise.reject(new TypeError("Failed to fetch"));
    await expect(api.stats()).rejects.toMatchObject({ code: "network_error" });
  });
});
