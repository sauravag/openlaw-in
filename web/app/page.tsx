import Landing from '@/components/landing/Landing'
import HomeApp from '@/components/HomeApp'
import { readSession } from '@/lib/auth/session'
import { AUTH_ENABLED } from '@/lib/authMode'

/**
 * The front door. In Mode B a signed-out visitor gets the landing page and
 * nothing that can ask a question (the backend refuses them anyway; this is
 * so they never meet a refusal). Signed in, or in Mode A, it is the app.
 *
 * Decided on the server from the session cookie, so the landing page is
 * fully rendered HTML -- no flash of the app, no client bundle for it.
 */
export default async function Page({
  searchParams,
}: {
  searchParams: Promise<{ language?: string }>
}) {
  if (AUTH_ENABLED && (await readSession()) === null) {
    const { language } = await searchParams
    return <Landing language={language === 'hi' ? 'hi' : 'en'} />
  }
  return <HomeApp />
}
