import { notFound } from "@/lib/auth/routeHelpers";
import { AUTH_ENABLED } from "@/lib/authMode";
import { proxyToBackend } from "@/lib/backend";

export const dynamic = "force-dynamic";

/**
 * The OpenRouter models a person's own key may be used with -- only those
 * that can give OpenLaw the structured answers every reply depends on.
 */
export async function GET(request: Request): Promise<Response> {
  if (!AUTH_ENABLED) return notFound();
  return proxyToBackend(request, "/models/openrouter");
}
