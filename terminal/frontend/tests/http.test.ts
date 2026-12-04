import { describe, expect, it, vi } from "vitest";
import { ApiError, request } from "../src/api/http";
import { ContractError } from "../src/lib/expect";
import { fakeBackend } from "./helpers";

const identity = (v: unknown) => v;

function backend(status: number, body: unknown) {
  const b = fakeBackend({ "GET /x": () => ({ status, body }), "POST /x": () => ({ status, body }) });
  vi.stubGlobal("fetch", b.fetchFn);
  return b;
}

/** Runs a request that must fail and returns what it failed with. */
async function failure(call: Promise<unknown>): Promise<ApiError> {
  try {
    await call;
  } catch (error) {
    return error as ApiError;
  }
  throw new Error("the request was expected to fail, but it succeeded");
}

describe("request", () => {
  it("sends no token header unless it is given one, and a JSON body only when there is one", async () => {
    const b = backend(200, { ok: 1 });
    expect(await request("GET", "/x", identity)).toEqual({ ok: 1 });
    expect(b.calls[0]?.headers["X-Admin-Token"]).toBeUndefined();
    expect(b.calls[0]?.headers["Content-Type"]).toBeUndefined();
    await request("POST", "/x", identity, { token: "secret-token", body: { a: 1 } });
    expect(b.calls[1]?.headers["X-Admin-Token"]).toBe("secret-token");
    expect(b.calls[1]?.headers["Content-Type"]).toBe("application/json");
    expect(b.calls[1]?.body).toEqual({ a: 1 });
    await request("GET", "/x", identity, { token: "" });
    expect(b.calls[2]?.headers["X-Admin-Token"]).toBeUndefined();
  });

  it("turns a market data refusal into its state and message", async () => {
    backend(503, { state: "auth_failed", detail: "bad signature" });
    const error = await failure(request("GET", "/x", identity));
    expect(error).toBeInstanceOf(ApiError);
    expect(error).toMatchObject({ status: 503, state: "auth_failed", message: "bad signature", unreachable: false });
  });

  it("turns a safety refusal into the list of reasons", async () => {
    backend(409, { denied: true, reasons: ["kill switch engaged", "mode is paper"] });
    const error = await failure(request("POST", "/x", identity));
    expect(error.reasons).toEqual(["kill switch engaged", "mode is paper"]);
    expect(error.message).toContain("kill switch engaged; mode is paper");
  });

  it("explains authorisation and validation failures", async () => {
    backend(401, { detail: "invalid or missing X-Admin-Token" });
    expect((await failure(request("GET", "/x", identity))).message).toBe("invalid or missing X-Admin-Token");
    backend(422, { detail: [{ loc: ["body"], msg: "bad" }] });
    expect((await failure(request("GET", "/x", identity))).message).toBe("The request was not valid.");
  });

  it("does not choke on an error page that is not JSON", async () => {
    vi.stubGlobal("fetch", async () => new Response("<html>bad gateway</html>", { status: 502 }));
    expect((await failure(request("GET", "/x", identity))).message).toBe("The backend answered with HTTP 502.");
  });

  it("reports an unreachable backend as status 0", async () => {
    vi.stubGlobal("fetch", async () => {
      throw new TypeError("Failed to fetch");
    });
    const error = await failure(request("GET", "/x", identity));
    expect(error).toMatchObject({ status: 0, unreachable: true });
    expect(error.message).toContain("Cannot reach the Gold Terminal backend");
  });

  it("lets an aborted call stay an abort", async () => {
    const controller = new AbortController();
    controller.abort();
    vi.stubGlobal("fetch", async () => {
      throw new DOMException("aborted", "AbortError");
    });
    const error = await failure(request("GET", "/x", identity, { signal: controller.signal }));
    expect(error).not.toBeInstanceOf(ApiError);
  });

  it("reports a reply of the wrong shape as an error that names the path", async () => {
    backend(200, { nope: true });
    const error = await failure(
      request("GET", "/x", () => {
        throw new ContractError("tick.bid: expected a number");
      }),
    );
    expect(error).toBeInstanceOf(ApiError);
    expect(error.message).toBe("Unexpected reply from /x: tick.bid: expected a number");
  });
});
