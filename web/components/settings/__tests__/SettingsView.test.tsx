import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

const api = vi.hoisted(() => ({
  fetchModelAccess: vi.fn(),
  fetchModelCatalogue: vi.fn(),
  saveOpenRouterKey: vi.fn(),
  removeOpenRouterKey: vi.fn(),
}))
vi.mock('@/lib/modelAccess', () => api)

import SettingsView from '../SettingsView'

const ACCESS = {
  free_questions_total: 10,
  free_questions_remaining: 7,
  has_key: false,
  key_hint: null,
  model: null,
}
const MODELS = [
  { id: 'meta/muse-ember-1.1:free', name: 'Muse Ember', prompt_per_million: 0, completion_per_million: 0, context_length: 1, is_free: true, verified: true },
  { id: 'mistralai/mistral-nemo', name: 'Mistral Nemo', prompt_per_million: 0.03, completion_per_million: 0.03, context_length: 1, is_free: false, verified: false },
]

beforeEach(() => {
  vi.resetAllMocks()
  api.fetchModelCatalogue.mockResolvedValue({ kind: 'ok', models: MODELS })
})

describe('SettingsView', () => {
  it('shows how many free questions are left', async () => {
    api.fetchModelAccess.mockResolvedValue({ kind: 'ok', access: ACCESS })
    render(<SettingsView language="en" />)

    expect(await screen.findByText('7 of 10 left')).toBeInTheDocument()
    expect(screen.getByRole('progressbar')).toHaveAttribute('aria-valuenow', '7')
  })

  it('asks a signed-out visitor to sign in', async () => {
    api.fetchModelAccess.mockResolvedValue({ kind: 'signedOut' })
    render(<SettingsView language="en" />)

    expect(await screen.findByRole('link', { name: 'Sign in' })).toHaveAttribute('href', '/signup')
  })

  it('lists models with free and tested badges and prices', async () => {
    api.fetchModelAccess.mockResolvedValue({ kind: 'ok', access: ACCESS })
    render(<SettingsView language="en" />)

    expect(await screen.findByText('Tested with OpenLaw')).toBeInTheDocument()
    expect(screen.getByText('Free')).toBeInTheDocument()
    expect(screen.getByText('$0.030 in / $0.030 out per million tokens')).toBeInTheDocument()
    // The tested free model is preselected: the best known-good choice.
    expect(screen.getByRole('radio', { name: /Muse Ember/ })).toBeChecked()
  })

  it('saves a key, clears it from the form, and shows the hint', async () => {
    api.fetchModelAccess.mockResolvedValue({ kind: 'ok', access: ACCESS })
    api.saveOpenRouterKey.mockResolvedValue({
      kind: 'ok',
      access: { ...ACCESS, has_key: true, key_hint: '9f3c', model: 'meta/muse-ember-1.1:free' },
    })
    render(<SettingsView language="en" />)

    const input = await screen.findByLabelText('OpenRouter API key')
    fireEvent.change(input, { target: { value: 'sk-or-v1-secret9f3c' } })
    fireEvent.click(screen.getByRole('button', { name: 'Save key' }))

    expect(await screen.findByText(/A key ending 9f3c is saved/)).toBeInTheDocument()
    expect(api.saveOpenRouterKey).toHaveBeenCalledWith('sk-or-v1-secret9f3c', 'meta/muse-ember-1.1:free')
    expect(screen.queryByDisplayValue('sk-or-v1-secret9f3c')).toBeNull()
  })

  it("shows the server's reason when a key is refused", async () => {
    api.fetchModelAccess.mockResolvedValue({ kind: 'ok', access: ACCESS })
    api.saveOpenRouterKey.mockResolvedValue({ kind: 'refused', detail: 'OpenRouter did not accept that key.' })
    render(<SettingsView language="en" />)

    fireEvent.change(await screen.findByLabelText('OpenRouter API key'), { target: { value: 'sk-or-v1-bad' } })
    fireEvent.click(screen.getByRole('button', { name: 'Save key' }))

    expect(await screen.findByText('OpenRouter did not accept that key.')).toBeInTheDocument()
  })

  it('removing takes two deliberate clicks', async () => {
    api.fetchModelAccess.mockResolvedValue({
      kind: 'ok',
      access: { ...ACCESS, has_key: true, key_hint: '9f3c', model: 'mistralai/mistral-nemo' },
    })
    api.removeOpenRouterKey.mockResolvedValue(true)
    render(<SettingsView language="en" />)

    fireEvent.click(await screen.findByRole('button', { name: 'Remove key' }))
    expect(api.removeOpenRouterKey).not.toHaveBeenCalled()
    expect(screen.getByText(/Remove your saved key\?/)).toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: 'Remove key' }))
    await waitFor(() => expect(api.removeOpenRouterKey).toHaveBeenCalledTimes(1))
    expect(await screen.findByText('Your key has been removed.')).toBeInTheDocument()
  })

  it('still shows the allowance when the model list cannot load', async () => {
    api.fetchModelAccess.mockResolvedValue({ kind: 'ok', access: ACCESS })
    api.fetchModelCatalogue.mockResolvedValue({ kind: 'failed' })
    render(<SettingsView language="en" />)

    expect(await screen.findByText('7 of 10 left')).toBeInTheDocument()
    expect(await screen.findByText(/could not load the list of models/)).toBeInTheDocument()
  })

  it('renders in Hindi', async () => {
    api.fetchModelAccess.mockResolvedValue({ kind: 'ok', access: ACCESS })
    render(<SettingsView language="hi" />)

    expect(await screen.findByText('10 में से 7 बाकी')).toBeInTheDocument()
  })
})
