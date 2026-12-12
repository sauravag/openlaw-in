import { notFound } from "@/lib/auth/routeHelpers";
import { AUTH_ENABLED } from "@/lib/authMode";
import { proxyToBackend } from "@/lib/backend";

// Never cache: one signed-in person's own allowance and key status.
export const dynamic = "force-dynamic";

/**
 * Free questions left and whether the person has their own OpenRouter key
 * on file (its last four characters, never the key). Mode A has no accounts,
 * so this is a bare 404 there and calls nothing.
 */
export async function GET(request: Request): Promise<Response> {
  if (!AUTH_ENABLED) return notFound();
  return proxyToBackend(request, "/account/model-access");
}
