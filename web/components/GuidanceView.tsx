import { useId } from 'react'
import { getStrings } from '@/lib/strings'
import type { ContactData, GuidanceData } from '@/lib/types'

interface GuidanceViewProps {
  guidance: GuidanceData
  language: string
}

function ContactLink({ contact }: { contact: ContactData }) {
  return (
    <li className="flex flex-wrap gap-x-3 gap-y-1">
      <span className="font-semibold text-ink">{contact.label}</span>
      {contact.phone && (
        <a className="font-semibold text-brand underline decoration-2 underline-offset-4 hover:text-brand-ink" href={`tel:${contact.phone}`}>
          {contact.phone}
        </a>
      )}
      {contact.url && (
        <a className="font-semibold text-brand underline decoration-2 underline-offset-4 hover:text-brand-ink" href={contact.url} target="_blank" rel="noopener noreferrer">
          {contact.url.replace(/^https?:\/\//, '')}
        </a>
      )}
    </li>
  )
}

/**
 * "What you can do": practical guidance, shown BEFORE "What the law says".
 *
 * This is the one block of model prose on the page that is not validated
 * against a source (`openlaw.answers.guidance`), so it says so in words
 * ("Practical guidance, not legal advice.") and states no law: the server's
 * guard drops any step naming a provision, case, penalty or contact detail,
 * and a step that relies on the law points down to the cited answer instead.
 * Every phone number and link comes from the server's vetted contact table.
 */
export default function GuidanceView({ guidance, language }: GuidanceViewProps) {
  const strings = getStrings(language)
  // One id per block: a thread renders several, and a shared id would label
  // every section with the first turn's heading.
  const headingId = useId()
  return (
    <section aria-labelledby={headingId} className="flex flex-col gap-3 rounded-lg border border-line p-4">
      <h2 id={headingId} className="text-sm font-bold text-muted">
        {strings.guidanceHeading}
      </h2>
      <p className="text-sm text-muted">{strings.guidanceLabel}</p>
      <p className="text-lg leading-relaxed text-ink">{guidance.summary}</p>
      {guidance.steps.length > 0 && (
        <ol aria-label={strings.guidanceStepsLabel} className="flex list-decimal flex-col gap-2 pl-6 text-base leading-relaxed text-ink">
          {guidance.steps.map((step, index) => (
            <li key={index}>
              {step.text}
              {step.claim_refs.length > 0 && <span className="text-muted"> {strings.seeLawBelow}</span>}
            </li>
          ))}
        </ol>
      )}
      {guidance.contacts.length > 0 && (
        <div className="flex flex-col gap-1">
          <h3 className="text-sm font-bold text-muted">{strings.contactsHeading}</h3>
          <ul className="flex flex-col gap-1 text-base">
            {guidance.contacts.map((contact) => (
              <ContactLink key={contact.label} contact={contact} />
            ))}
          </ul>
        </div>
      )}
      {guidance.ask_a_lawyer.length > 0 && (
        <div className="flex flex-col gap-1">
          <h3 className="text-sm font-bold text-muted">{strings.askALawyerHeading}</h3>
          <ul className="flex list-disc flex-col gap-1 pl-6 text-base text-ink">
            {guidance.ask_a_lawyer.map((question) => (
              <li key={question}>{question}</li>
            ))}
          </ul>
        </div>
      )}
    </section>
  )
}
