'use client'

import { useState } from 'react'
import type { CatalogueModel, ModelAccess } from '@/lib/modelAccess'
import { saveOpenRouterKey } from '@/lib/modelAccess'
import type { SettingsStrings } from '@/lib/settingsStrings'
import ModelPicker from './ModelPicker'

const OPENROUTER_KEYS_URL = 'https://openrouter.ai/keys'

interface KeyFormProps {
  models: CatalogueModel[]
  initialModel: string | null
  onSaved: (access: ModelAccess) => void
  strings: SettingsStrings
}

type Status = { kind: 'idle' } | { kind: 'saving' } | { kind: 'error'; message: string }

/**
 * Paste a key, pick a model, save. The key lives in this component's state
 * only until it is sent, and is cleared on success: nothing writes it to
 * storage, and the server never sends it back.
 */
export default function KeyForm({ models, initialModel, onSaved, strings }: KeyFormProps) {
  const [apiKey, setApiKey] = useState('')
  const [model, setModel] = useState(
    initialModel && models.some((m) => m.id === initialModel) ? initialModel : (models[0]?.id ?? ''),
  )
  const [status, setStatus] = useState<Status>({ kind: 'idle' })
  const saving = status.kind === 'saving'

  async function submit(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!apiKey.trim() || !model || saving) return
    setStatus({ kind: 'saving' })
    const outcome = await saveOpenRouterKey(apiKey.trim(), model)
    if (outcome.kind === 'ok') {
      setApiKey('')
      setStatus({ kind: 'idle' })
      onSaved(outcome.access)
      return
    }
    setStatus({
      kind: 'error',
      message: outcome.kind === 'refused' ? outcome.detail : strings.saveFailed,
    })
  }

  return (
    <form onSubmit={submit} className="flex flex-col gap-5" noValidate>
      <div className="flex flex-col gap-2">
        <label htmlFor="openrouter-key" className="font-semibold text-ink">
          {strings.keyLabel}
        </label>
        <input
          id="openrouter-key"
          type="password"
          autoComplete="off"
          spellCheck={false}
          autoCapitalize="off"
          value={apiKey}
          onChange={(event) => setApiKey(event.target.value)}
          placeholder={strings.keyPlaceholder}
          aria-describedby="openrouter-key-help"
          className="min-h-12 rounded-lg border border-line px-3 font-mono text-base text-ink focus:outline-none focus:ring-2 focus:ring-brand"
        />
        <p id="openrouter-key-help" className="text-sm text-muted">
          {strings.keyPrivacy}{' '}
          <a
            href={OPENROUTER_KEYS_URL}
            target="_blank"
            rel="noopener noreferrer"
            className="font-semibold text-brand underline decoration-2 underline-offset-4"
          >
            {strings.getKeyLink}
          </a>
        </p>
      </div>

      <ModelPicker models={models} selected={model} onSelect={setModel} strings={strings} />
      {models.find((m) => m.id === model)?.is_free && (
        <p className="text-sm text-muted">{strings.freeRateLimitNote}</p>
      )}

      <div aria-live="polite" className="min-h-6 text-sm">
        {status.kind === 'error' && <p className="text-ink">{status.message}</p>}
      </div>

      <button
        type="submit"
        disabled={saving || !apiKey.trim() || !model}
        className="min-h-12 self-start rounded-lg bg-brand px-5 font-semibold text-white disabled:opacity-60"
      >
        {saving ? strings.savingButton : strings.saveButton}
      </button>
    </form>
  )
}
