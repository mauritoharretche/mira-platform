import { describe, expect, it, vi } from "vitest";

import { probeApiReadiness } from "./api-health";

describe("probeApiReadiness", () => {
  it("returns healthy for an upstream success", async () => {
    const fetchImplementation = vi.fn().mockResolvedValue(Response.json({ status: "ok" }));

    await expect(probeApiReadiness(fetchImplementation, "http://127.0.0.1:8000")).resolves.toEqual({
      status: "healthy",
      httpStatus: 200,
    });
  });

  it("refuses non-loopback targets before fetching", async () => {
    const fetchImplementation = vi.fn();
    await expect(probeApiReadiness(fetchImplementation, "http://external.invalid")).resolves.toEqual({ status: "unavailable", httpStatus: 503 });
    expect(fetchImplementation).not.toHaveBeenCalled();
  });

  it("rejects a successful HTML/error body and preserves a bounded abort signal", async () => {
    const fetchImplementation = vi.fn().mockResolvedValue(new Response("private upstream", { status: 200 }));
    await expect(probeApiReadiness(fetchImplementation, "http://127.0.0.1:8000")).resolves.toEqual({ status: "unavailable", httpStatus: 503 });
    expect(fetchImplementation.mock.calls[0][1].signal).toBeInstanceOf(AbortSignal);
    expect(fetchImplementation.mock.calls[0][1].redirect).toBe("error");
  });

  it("does not equate HTTP success with readiness", async () => {
    const fetchImplementation = vi.fn().mockResolvedValue(Response.json({ status: "unavailable" }));
    await expect(probeApiReadiness(fetchImplementation, "http://127.0.0.1:8000")).resolves.toEqual({ status: "unavailable", httpStatus: 503 });
  });

  it("maps an upstream 503 to an unavailable response", async () => {
    const fetchImplementation = vi.fn().mockResolvedValue(new Response(null, { status: 503 }));

    await expect(probeApiReadiness(fetchImplementation, "http://127.0.0.1:8000")).resolves.toEqual({
      status: "unavailable",
      httpStatus: 503,
    });
  });

  it("maps an abort timeout to an unavailable response", async () => {
    const fetchImplementation = vi.fn().mockRejectedValue(new DOMException("timeout", "AbortError"));

    await expect(probeApiReadiness(fetchImplementation, "http://127.0.0.1:8000")).resolves.toEqual({
      status: "unavailable",
      httpStatus: 503,
    });
  });

  it("maps a network error to an unavailable response", async () => {
    const fetchImplementation = vi.fn().mockRejectedValue(new TypeError("network failure"));

    await expect(probeApiReadiness(fetchImplementation, "http://127.0.0.1:8000")).resolves.toEqual({
      status: "unavailable",
      httpStatus: 503,
    });
  });
});
