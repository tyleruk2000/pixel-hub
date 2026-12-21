import { describe, expect, it, vi } from "vitest";
import { ApiClient, ApiError, parseErrorBody, type FetchLike } from "./client";
import { endpoints } from "./endpoints";

function respond(status: number, body?: unknown, headers: Record<string, string> = {}): Response {
  return new Response(body === undefined ? null : JSON.stringify(body), { status, headers });
}

function recorder(response: Response) {
  const calls: { input: string; init: RequestInit }[] = [];
  const fetch: FetchLike = (input, init) => {
    calls.push({ input, init });
    return Promise.resolve(response);
  };
  return { calls, fetch };
}

describe("ApiClient", () => {
  it("sends JSON with the session cookie for writes", async () => {
    const { calls, fetch } = recorder(respond(200, { ok: true }));
    const client = new ApiClient({ fetch });
    await expect(client.request("PUT", "/api/x", { a: 1 })).resolves.toEqual({ ok: true });
    const [call] = calls;
    expect(call?.init.method).toBe("PUT");
    expect(call?.init.credentials).toBe("same-origin");
    expect(call?.init.body).toBe('{"a":1}');
    expect((call?.init.headers as Record<string, string>)["Content-Type"]).toBe("application/json");
  });

  it("sends the JSON content type even without a body (DELETE)", async () => {
    const { calls, fetch } = recorder(respond(204));
    await new ApiClient({ fetch }).request("DELETE", "/api/session");
    expect((calls[0]?.init.headers as Record<string, string>)["Content-Type"]).toBe("application/json");
    expect(calls[0]?.init.body).toBeUndefined();
  });

  it("bypasses the browser cache and omits content type on reads", async () => {
    const { calls, fetch } = recorder(respond(200, []));
    await new ApiClient({ fetch }).get("/api/apps");
    expect(calls[0]?.init.cache).toBe("no-store");
    expect((calls[0]?.init.headers as Record<string, string>)["Content-Type"]).toBeUndefined();
  });

  it("normalises errors and reports 401", async () => {
    const onUnauthorized = vi.fn();
    const client = new ApiClient({ fetch: recorder(respond(401, { detail: "not logged in" })).fetch, onUnauthorized });
    const error = await client.get("/api/apps").catch((e: unknown) => e);
    expect(error).toBeInstanceOf(ApiError);
    expect((error as ApiError).status).toBe(401);
    expect((error as ApiError).message).toBe("not logged in");
    expect(onUnauthorized).toHaveBeenCalledOnce();
  });

  it("reads Retry-After on 429", async () => {
    const client = new ApiClient({ fetch: recorder(respond(429, { detail: "slow down" }, { "Retry-After": "8" })).fetch });
    const error = (await client.get("/x").catch((e: unknown) => e)) as ApiError;
    expect(error.retryAfter).toBe(8);
  });

  it("turns network failures into a status 0 error", async () => {
    const client = new ApiClient({ fetch: () => Promise.reject(new TypeError("offline")) });
    const error = (await client.get("/x").catch((e: unknown) => e)) as ApiError;
    expect(error.status).toBe(0);
    expect(error.message).toMatch(/Cannot reach/);
  });

  it("strips the config envelope from app config errors", async () => {
    const body = { detail: [{ loc: ["body", "config", "color"], msg: "Value error, not a colour: 'plaid'", type: "value_error" }] };
    const api = endpoints(new ApiClient({ fetch: recorder(respond(422, body)).fetch }));
    const error = (await api.putAppConfig("clock", { color: "plaid" }).catch((e: unknown) => e)) as ApiError;
    expect(error.fieldErrors).toEqual({ color: "not a colour: 'plaid'" });
    expect(error.message).toBe("color: not a colour: 'plaid'");
  });
});

describe("parseErrorBody", () => {
  it("handles nested locations, several errors and odd bodies", () => {
    const detail = [
      { loc: ["body", "location", "latitude"], msg: "too big" },
      { loc: ["body", "units"], msg: "bad" },
      { loc: ["body", "units"], msg: "second message ignored" },
      "garbage",
    ];
    expect(parseErrorBody(422, { detail })).toEqual({
      message: "Some values are not valid.",
      fieldErrors: { "location.latitude": "too big", units: "bad" },
    });
    expect(parseErrorBody(500, "oops").message).toMatch(/HTTP 500/);
    expect(parseErrorBody(404, undefined).message).toBe("Not found.");
  });
});
