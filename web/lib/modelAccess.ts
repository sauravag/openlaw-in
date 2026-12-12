/**
 * Mode B settings calls: free questions left, the models a person's own
 * OpenRouter key may use, and saving or removing that key.
 *
 * Every response is shape-checked before it is trusted, as elsewhere in
 * `lib/`: a malformed body becomes `failed`, never a half-rendered settings
 * page. The key is sent once, in `saveOpenRouterKey`'s PUT body, and nothing
 * here stores it -- no state, no `localStorage`, no echo from the server.
 */

const REQUEST_TIMEOUT_MS = 30_000
// Saving waits on OpenRouter validating the key, so it gets longer.
const SAVE_TIMEOUT_MS = 45_000
const UNAUTHORIZED = 401
const NO_CONTENT = 204

export const MODEL_ACCESS_ENDPOINT = '/api/openlaw/account/model-access'
export const OPENROUTER_KEY_ENDPOINT = '/api/openlaw/account/openrouter-key'
export const MODEL_CATALOGUE_ENDPOINT = '/api/openlaw/models/openrouter'

export interface ModelAccess {
  free_questions_total: number
  free_questions_remaining: number
  has_key: boolean
  /** The key's last four characters. The key itself never reaches the browser. */
  key_hint: string | null
  model: string | null
}

export interface CatalogueModel {
  id: string
  name: string
  prompt_per_million: number
  completion_per_million: number
  context_length: number
  is_free: boolean
  /** Run through OpenLaw's real pipeline and seen to give cited answers. */
  verified: boolean
}

export type AccessOutcome =
  | { kind: 'ok'; access: ModelAccess }
  | { kind: 'signedOut' }
  | { kind: 'failed' }

export type CatalogueOutcome = { kind: 'ok'; models: CatalogueModel[] } | { kind: 'failed' }

export type SaveOutcome =
  | { kind: 'ok'; access: ModelAccess }
  | { kind: 'refused'; detail: string }
  | { kind: 'failed' }

function isNullableString(value: unknown): value is string | null {
  return value === null || typeof value === 'string'
}

export function isModelAccess(value: unknown): value is ModelAccess {
  if (typeof value !== 'object' || value === null) return false
  const v = value as Record<string, unknown>
  return (
    typeof v.free_questions_total === 'number' &&
    typeof v.free_questions_remaining === 'number' &&
    typeof v.has_key === 'boolean' &&
    isNullableString(v.key_hint) &&
    isNullableString(v.model)
  )
}

export function isCatalogueModel(value: unknown): value is CatalogueModel {
  if (typeof value !== 'object' || value === null) return false
  const v = value as Record<string, unknown>
  return (
    typeof v.id === 'string' &&
    typeof v.name === 'string' &&
    typeof v.prompt_per_million === 'number' &&
    typeof v.completion_per_million === 'number' &&
    typeof v.context_length === 'number' &&
    typeof v.is_free === 'boolean' &&
    typeof v.verified === 'boolean'
  )
}

async function readJson(response: Response): Promise<unknown> {
  try {
    return await response.json()
  } catch {
    return null
  }
}

export async function fetchModelAccess(): Promise<AccessOutcome> {
  try {
    const response = await fetch(MODEL_ACCESS_ENDPOINT, {
      method: 'GET',
      credentials: 'include',
      signal: AbortSignal.timeout(REQUEST_TIMEOUT_MS),
    })
    if (response.status === UNAUTHORIZED) return { kind: 'signedOut' }
    if (!response.ok) return { kind: 'failed' }
    const body = await readJson(response)
    return isModelAccess(body) ? { kind: 'ok', access: body } : { kind: 'failed' }
  } catch {
    return { kind: 'failed' }
  }
}

export async function fetchModelCatalogue(): Promise<CatalogueOutcome> {
  try {
    const response = await fetch(MODEL_CATALOGUE_ENDPOINT, {
      method: 'GET',
      credentials: 'include',
      signal: AbortSignal.timeout(REQUEST_TIMEOUT_MS),
    })
    if (!response.ok) return { kind: 'failed' }
    const body = await readJson(response)
    const models = (body as { models?: unknown } | null)?.models
    if (!Array.isArray(models) || !models.every(isCatalogueModel)) return { kind: 'failed' }
    return { kind: 'ok', models }
  } catch {
    return { kind: 'failed' }
  }
}

export async function saveOpenRouterKey(apiKey: string, model: string): Promise<SaveOutcome> {
  try {
    const response = await fetch(OPENROUTER_KEY_ENDPOINT, {
      method: 'PUT',
      credentials: 'include',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ api_key: apiKey, model }),
      signal: AbortSignal.timeout(SAVE_TIMEOUT_MS),
    })
    const body = await readJson(response)
    if (response.ok) {
      return isModelAccess(body) ? { kind: 'ok', access: body } : { kind: 'failed' }
    }
    const detail = (body as { detail?: unknown } | null)?.detail
    // The backend's refusals are written for the person reading them; show
    // its sentence rather than inventing one.
    return typeof detail === 'string' ? { kind: 'refused', detail } : { kind: 'failed' }
  } catch {
    return { kind: 'failed' }
  }
}

export async function removeOpenRouterKey(): Promise<boolean> {
  try {
    const response = await fetch(OPENROUTER_KEY_ENDPOINT, {
      method: 'DELETE',
      credentials: 'include',
      signal: AbortSignal.timeout(REQUEST_TIMEOUT_MS),
    })
    return response.status === NO_CONTENT
  } catch {
    return false
  }
}
