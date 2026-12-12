import type { Metadata } from 'next'
import { notFound } from 'next/navigation'
import SettingsView from '@/components/settings/SettingsView'
import { AUTH_ENABLED } from '@/lib/authMode'

export const dynamic = 'force-dynamic'

export const metadata: Metadata = {
  title: 'Settings — OpenLaw.in',
  robots: { index: false },
}

/**
 * Mode B only: free questions left and the person's own OpenRouter key.
 * Mode A has no accounts, so the page does not exist there.
 */
export default async function SettingsPage({
  searchParams,
}: {
  searchParams: Promise<{ language?: string }>
}) {
  if (!AUTH_ENABLED) notFound()
  const { language } = await searchParams
  return <SettingsView language={language === 'hi' ? 'hi' : 'en'} />
}
