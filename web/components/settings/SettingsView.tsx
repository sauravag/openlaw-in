'use client'

import { useEffect, useState } from 'react'
import type { CatalogueModel, ModelAccess } from '@/lib/modelAccess'
import { fetchModelAccess, fetchModelCatalogue, removeOpenRouterKey } from '@/lib/modelAccess'
import { getSettingsStrings } from '@/lib/settingsStrings'
import AllowanceCard from './AllowanceCard'
import KeyForm from './KeyForm'

type Page =
  | { kind: 'loading' }
  | { kind: 'signedOut' }
  | { kind: 'failed' }
  | { kind: 'ready'; access: ModelAccess }

type Catalogue = { kind: 'loading' } | { kind: 'failed' } | { kind: 'ok'; models: CatalogueModel[] }

const LINK_CLASSES = 'font-semibold text-brand underline decoration-2 underline-offset-4'
const SECONDARY_BUTTON =
  'min-h-12 rounded-lg border-2 border-brand px-4 font-semibold text-brand hover:bg-brand-soft'

/**
 * The Mode B settings page: free questions left, and the person's own
 * OpenRouter key. The allowance and the model list load independently, so a
 * slow or unreachable OpenRouter never hides how many free questions are left.
 */
export default function SettingsView({ language }: { language: 'en' | 'hi' }) {
  const strings = getSettingsStrings(language)
  const query = language === 'hi' ? '?language=hi' : ''
  const [page, setPage] = useState<Page>({ kind: 'loading' })
  const [catalogue, setCatalogue] = useState<Catalogue>({ kind: 'loading' })
  const [editing, setEditing] = useState(false)
  const [confirmingRemove, setConfirmingRemove] = useState(false)
  const [notice, setNotice] = useState<string | null>(null)

  useEffect(() => {
    let live = true
    fetchModelAccess().then((outcome) => {
      if (!live) return
      setPage(outcome.kind === 'ok' ? { kind: 'ready', access: outcome.access } : outcome)
    })
    fetchModelCatalogue().then((outcome) => {
      if (live) setCatalogue(outcome)
    })
    return () => {
      live = false
    }
  }, [])

  async function remove() {
    setConfirmingRemove(false)
    const ok = await removeOpenRouterKey()
    if (!ok) {
      setNotice(strings.removeFailed)
      return
    }
    setNotice(strings.removed)
    setPage((current) =>
      current.kind === 'ready'
        ? { kind: 'ready', access: { ...current.access, has_key: false, key_hint: null, model: null } }
        : current,
    )
  }

  function saved(access: ModelAccess) {
    setPage({ kind: 'ready', access })
    setEditing(false)
    setNotice(strings.saved)
  }

  return (
    <main className="mx-auto flex w-full max-w-2xl flex-col gap-6 px-4 py-8 sm:py-12">
      <a href={`/${query}`} className={`self-start text-sm ${LINK_CLASSES}`}>
        ← {strings.backToChat}
      </a>
      <h1 className="text-2xl font-semibold text-ink">{strings.pageTitle}</h1>

      {page.kind === 'loading' && <p className="text-muted">{strings.loading}</p>}
      {page.kind === 'failed' && <p className="text-ink">{strings.loadFailed}</p>}
      {page.kind === 'signedOut' && (
        <section className="flex flex-col gap-3 rounded-xl border border-line p-5">
          <h2 className="text-lg font-semibold text-ink">{strings.signedOutTitle}</h2>
          <p className="text-muted">{strings.signedOutBody}</p>
          <a href={`/signup${query}`} className={`self-start ${LINK_CLASSES}`}>
            {strings.signInCta}
          </a>
        </section>
      )}

      {page.kind === 'ready' && (
        <>
          <div aria-live="polite">
            {notice && <p className="rounded-lg bg-brand-soft p-3 text-ink">{notice}</p>}
          </div>
          <AllowanceCard access={page.access} strings={strings} />

          <section aria-labelledby="key-title" className="flex flex-col gap-4 rounded-xl border border-line p-5">
            <h2 id="key-title" className="text-lg font-semibold text-ink">
              {strings.keyTitle}
            </h2>
            <p className="text-sm text-muted">{strings.keyExplainer}</p>

            {page.access.has_key && !editing ? (
              <div className="flex flex-col gap-3">
                <p className="text-ink">
                  {strings.keyOnFile(page.access.key_hint ?? '', page.access.model ?? '')}
                </p>
                <div className="flex flex-wrap gap-3">
                  <button type="button" onClick={() => setEditing(true)} className={SECONDARY_BUTTON}>
                    {strings.changeKeyButton}
                  </button>
                  {confirmingRemove ? (
                    <>
                      <p className="basis-full text-sm text-ink">{strings.removeConfirm}</p>
                      <button type="button" onClick={remove} className={SECONDARY_BUTTON}>
                        {strings.removeButton}
                      </button>
                    </>
                  ) : (
                    <button type="button" onClick={() => setConfirmingRemove(true)} className={SECONDARY_BUTTON}>
                      {strings.removeButton}
                    </button>
                  )}
                </div>
              </div>
            ) : (
              <>
                {!page.access.has_key && <p className="text-ink">{strings.keyNone}</p>}
                {catalogue.kind === 'loading' && <p className="text-muted">{strings.loading}</p>}
                {catalogue.kind === 'failed' && <p className="text-ink">{strings.modelsLoadFailed}</p>}
                {catalogue.kind === 'ok' && (
                  <KeyForm
                    models={catalogue.models}
                    initialModel={page.access.model}
                    onSaved={saved}
                    strings={strings}
                  />
                )}
              </>
            )}
          </section>
        </>
      )}
    </main>
  )
}
