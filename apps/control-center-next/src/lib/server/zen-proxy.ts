/** Build a constrained upstream URL and request options for the read-only proxy. */

export function buildZenUpstreamUrl(
  resource: string,
  configuredBase: string,
  search: string,
): URL {
  const upstream = new URL(
    resource,
    configuredBase.endsWith("/") ? configuredBase : configuredBase + "/",
  );
  upstream.search = search;
  if (
    upstream.protocol !== "https:" &&
    upstream.hostname !== "localhost" &&
    upstream.hostname !== "127.0.0.1"
  ) {
    throw new Error("HTTPS required");
  }
  if (upstream.username || upstream.password) {
    throw new Error("Upstream credentials in URL are prohibited");
  }
  return upstream;
}

export function buildZenUpstreamRequestOptions(cookie: string | null) {
  return {
    method: "GET" as const,
    cache: "no-store" as const,
    redirect: "error" as const,
    signal: AbortSignal.timeout(8000),
    headers: {
      accept: "application/json",
      ...(cookie ? { cookie } : {}),
    },
  };
}
