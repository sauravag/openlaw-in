import { notFound } from "@/lib/auth/routeHelpers";
import { AUTH_ENABLED } from "@/lib/authMode";
import { proxyToBackend } from "@/lib/backend";

export const dynamic = "force-dynamic";

/**
 * Save (PUT) or forget (DELETE) the signed-in person's own OpenRouter key.
 *
 * Both are writes, so `proxyToBackend` refuses a cross-site request before
 * anything is forwarded: a page elsewhere must not be able to swap in its
 * own key and read every question this person asks. The key travels to the
 * backend once, in the PUT body, and no response here ever carries it back.
 */
export async function PUT(request: Request): Promise<Response> {
  if (!AUTH_ENABLED) return notFound();
  return proxyToBackend(request, "/account/openrouter-key");
}

export async function DELETE(request: Request): Promise<Response> {
  if (!AUTH_ENABLED) return notFound();
  return proxyToBackend(request, "/account/openrouter-key");
}
