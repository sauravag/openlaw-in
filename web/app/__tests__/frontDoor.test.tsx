// Which front page a visitor gets: the landing page or the app.
import { afterEach, describe, expect, it, vi } from 'vitest'

const readSession = vi.fn()
vi.mock('@/lib/auth/session', () => ({ readSession: () => readSession() }))

afterEach(() => {
  vi.resetModules()
  vi.doUnmock('@/lib/authMode')
  readSession.mockReset()
})

async function frontDoor(authEnabled: boolean, language?: string) {
  vi.doMock('@/lib/authMode', () => ({ AUTH_ENABLED: authEnabled }))
  const { default: Page } = await import('../page')
  const { default: Landing } = await import('@/components/landing/Landing')
  const { default: HomeApp } = await import('@/components/HomeApp')
  const element = await Page({ searchParams: Promise.resolve({ language }) })
  return { element, Landing, HomeApp }
}

describe('front door', () => {
  it('shows a signed-out Mode B visitor the landing page', async () => {
    readSession.mockResolvedValue(null)
    const { element, Landing } = await frontDoor(true)

    expect(element.type).toBe(Landing)
    expect(element.props.language).toBe('en')
  })

  it('carries Hindi through to the landing page', async () => {
    readSession.mockResolvedValue(null)
    const { element } = await frontDoor(true, 'hi')

    expect(element.props.language).toBe('hi')
  })

  it('shows a signed-in person the app', async () => {
    readSession.mockResolvedValue({ access_token: 'x' })
    const { element, HomeApp } = await frontDoor(true)

    expect(element.type).toBe(HomeApp)
  })

  it('never shows the landing page in Mode A, and does not read a session', async () => {
    const { element, HomeApp } = await frontDoor(false)

    expect(element.type).toBe(HomeApp)
    expect(readSession).not.toHaveBeenCalled()
  })
})
