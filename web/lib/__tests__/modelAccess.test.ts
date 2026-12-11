import { afterEach, describe, expect, it, vi } from 'vitest'
import {
  fetchModelAccess,
  fetchModelCatalogue,
  removeOpenRouterKey,
  saveOpenRouterKey,
} from '../modelAccess'

const ACCESS = {
  free_questions_total: 10,
  free_questions_remaining: 7,
  has_key: true,
  key_hint: '9f3c',
  model: 'meta/muse-ember-1.1:free',
}
const MODEL = {
  id: 'meta/muse-ember-1.1:free',
  name: 'Muse Ember',
  prompt_per_million: 0,
  completion_per_million: 0,
  context_length: 1048576,
  is_free: true,
  verified: true,
}

function respond(status: number, body?: unknown) {
  return vi.fn(async (..._args: unknown[]) =>
    body === undefined ? new Response(null, { status }) : Response.json(body, { status }),
  )
}

afterEach(() => vi.unstubAllGlobals())

describe('fetchModelAccess', () => {
  it('returns the allowance and key status', async () => {
    vi.stubGlobal('fetch', respond(200, ACCESS))
    expect(await fetchModelAccess()).toEqual({ kind: 'ok', access: ACCESS })
  })

  it('rejects a body of the wrong shape rather than trusting it', async () => {
    vi.stubGlobal('fetch', respond(200, { ...ACCESS, free_questions_remaining: 'seven' }))
    expect(await fetchModelAccess()).toEqual({ kind: 'failed' })
  })

  it('distinguishes being signed out from a failure', async () => {
    vi.stubGlobal('fetch', respond(401, { detail: 'Sign up' }))
    expect(await fetchModelAccess()).toEqual({ kind: 'signedOut' })
  })

  it('fails closed on a network error', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => { throw new TypeError('offline') }))
    expect(await fetchModelAccess()).toEqual({ kind: 'failed' })
  })
})

describe('fetchModelCatalogue', () => {
  it('returns the eligible models', async () => {
    vi.stubGlobal('fetch', respond(200, { models: [MODEL] }))
    expect(await fetchModelCatalogue()).toEqual({ kind: 'ok', models: [MODEL] })
  })

  it('fails when any entry is malformed', async () => {
    vi.stubGlobal('fetch', respond(200, { models: [MODEL, { id: 'broken' }] }))
    expect(await fetchModelCatalogue()).toEqual({ kind: 'failed' })
  })
})

describe('saveOpenRouterKey', () => {
  it('sends the key once, as JSON, and returns the new status', async () => {
    const fetchMock = respond(200, ACCESS)
    vi.stubGlobal('fetch', fetchMock)

    const outcome = await saveOpenRouterKey('sk-or-v1-abc', 'meta/muse-ember-1.1:free')

    expect(outcome).toEqual({ kind: 'ok', access: ACCESS })
    const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit]
    expect(url).toBe('/api/openlaw/account/openrouter-key')
    expect(init.method).toBe('PUT')
    expect(JSON.parse(init.body as string)).toEqual({
      api_key: 'sk-or-v1-abc',
      model: 'meta/muse-ember-1.1:free',
    })
  })

  it("surfaces the server's own explanation when the key is refused", async () => {
    vi.stubGlobal('fetch', respond(422, { detail: 'OpenRouter did not accept that key.' }))
    expect(await saveOpenRouterKey('sk-or-v1-bad', 'm')).toEqual({
      kind: 'refused',
      detail: 'OpenRouter did not accept that key.',
    })
  })

  it('reports a failure without inventing an explanation', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => { throw new TypeError('offline') }))
    expect(await saveOpenRouterKey('sk-or-v1-x', 'm')).toEqual({ kind: 'failed' })
  })
})

describe('removeOpenRouterKey', () => {
  it('is true on 204', async () => {
    vi.stubGlobal('fetch', respond(204))
    expect(await removeOpenRouterKey()).toBe(true)
  })

  it('is false otherwise', async () => {
    vi.stubGlobal('fetch', respond(500, { detail: 'x' }))
    expect(await removeOpenRouterKey()).toBe(false)
  })
})
