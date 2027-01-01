import { NextRequest, NextResponse } from "next/server";
import { removeFinancialFields } from "@/lib/server/customer-payload";
import { buildZenUpstreamRequestOptions, buildZenUpstreamUrl } from "@/lib/server/zen-proxy";
const READ_ROUTES = new Set(["v1/session", "v1/overview", "v1/sandboxes", "v1/executions", "v1/evidence", "v1/usage", "v1/templates", "v1/snapshots", "v1/clusters", "v1/observability", "v1/agents"]);
export async function GET(request: NextRequest, context: { params: Promise<{ path: string[] }> }) {
  const resource = (await context.params).path.join("/");
  if (!READ_ROUTES.has(resource)) return NextResponse.json({ code: "ROUTE_NOT_ALLOWED", message: "This customer API route is not available through the read-only proxy." }, { status: 404, headers: { "Cache-Control": "no-store" } });
  const configuredBase = process.env.ZEN_API_BASE_URL;
  if (!configuredBase) return NextResponse.json({ code: "BACKEND_UNAVAILABLE", message: "ZEN_API_BASE_URL is not configured. The dashboard is running without a connected Control Plane." }, { status: 503, headers: { "Cache-Control": "no-store" } });
  let upstream: URL;
  try {
    upstream = buildZenUpstreamUrl(
      resource,
      configuredBase,
      request.nextUrl.search,
    );
  } catch {
    return NextResponse.json({ code: "INVALID_UPSTREAM_CONFIGURATION", message: "The configured ZEN API origin is invalid." }, { status: 500, headers: { "Cache-Control": "no-store" } });
  }
  try {
    const response = await fetch(upstream, buildZenUpstreamRequestOptions(request.headers.get("cookie")));
    if (!(response.headers.get("content-type") ?? "").includes("application/json")) return NextResponse.json({ code: "INVALID_UPSTREAM_CONTENT_TYPE", message: "The ZEN API returned a non-JSON response." }, { status: 502, headers: { "Cache-Control": "no-store" } });
    const payload: unknown = await response.json();
    return NextResponse.json(removeFinancialFields(payload), { status: response.status, headers: { "Cache-Control": "no-store", ...(response.headers.get("x-request-id") ? { "x-request-id": response.headers.get("x-request-id") as string } : {}) } });
  } catch {
    return NextResponse.json({ code: "UPSTREAM_UNREACHABLE", message: "The ZEN Control Plane could not be reached. No runtime action was attempted." }, { status: 502, headers: { "Cache-Control": "no-store" } });
  }
}
