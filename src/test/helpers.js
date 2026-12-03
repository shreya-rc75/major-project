import { vi } from "vitest";

/** Route-based fetch mock: { "POST /api/auth/login": (body) => [status, json] } */
export function mockFetch(routes) {
  const calls = [];
  const fn = vi.fn(async (url, opts = {}) => {
    const method = opts.method || "GET";
    const path = new URL(url, "http://localhost").pathname;
    const key = `${method} ${path}`;
    calls.push({ key, body: opts.body ? JSON.parse(opts.body) : undefined, headers: opts.headers });
    const handler = routes[key];
    const [status, json] = handler ? handler(opts.body ? JSON.parse(opts.body) : undefined, opts) : [404, { error: { code: "not_found", message: `No mock for ${key}` } }];
    return new Response(json === null ? null : JSON.stringify(json), { status, headers: { "Content-Type": "application/json" } });
  });
  globalThis.fetch = fn;
  return { fn, calls };
}

export const USER = { id: 1, email: "doc@example.com", full_name: "Dr Doc", role: "clinician", is_active: true, totp_enabled: true, created_at: "2026-11-01T00:00:00" };
export const err = (status, code, message, details) => [status, { error: { code, message, details } }];
