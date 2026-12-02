export type ApiHealthResult = {
  status: "healthy" | "unavailable";
  httpStatus: 200 | 503;
};

const TIMEOUT_MS = 3_000;

export async function probeApiReadiness(
  fetchImplementation: typeof fetch = fetch,
  baseUrl = process.env.MIRA_API_BASE_URL ?? "http://127.0.0.1:8000",
): Promise<ApiHealthResult> {
  try {
    const origin = new URL(baseUrl);
    if (!["http:", "https:"].includes(origin.protocol) ||
        !["127.0.0.1", "localhost", "[::1]"].includes(origin.hostname) ||
        origin.username || origin.password || origin.pathname !== "/" || origin.search || origin.hash) {
      return { status: "unavailable", httpStatus: 503 };
    }
    const response = await fetchImplementation(`${origin.origin}/api/v1/health/ready/`, {
      cache: "no-store",
      redirect: "error",
      headers: { Accept: "application/json" },
      signal: AbortSignal.timeout(TIMEOUT_MS),
    });

    if (response.status !== 200 || !response.headers.get("content-type")?.startsWith("application/json")) {
      return { status: "unavailable", httpStatus: 503 };
    }
    const body: unknown = await response.json();
    return typeof body === "object" && body !== null && "status" in body && body.status === "ok"
      ? { status: "healthy", httpStatus: 200 }
      : { status: "unavailable", httpStatus: 503 };
  } catch {
    return { status: "unavailable", httpStatus: 503 };
  }
}
