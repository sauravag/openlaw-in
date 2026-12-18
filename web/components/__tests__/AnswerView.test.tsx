import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import AnswerView from '../AnswerView'
import { getStrings } from '@/lib/strings'
import type { AnswerData, SourceCard } from '@/lib/types'

/** `SourceCard` gained `kind` and the judgment fields in Plan 6 Task 7; this
 * keeps every fixture below to the one interesting field per test. */
function card(overrides: Partial<SourceCard> = {}): SourceCard {
  return {
    chunk_id: 'a',
    source_url: 'https://www.indiacode.nic.in/handle/123456789/1',
    kind: 'provision',
    title: 'Model Tenancy Act',
    case_id: null,
    court_code: null,
    decision_date: null,
    judges: [],
    headnote: null,
    authority: 'binding' as const,
    ...overrides,
  }
}

const baseAnswer: AnswerData = {
  answer: 'The deposit must be refunded within one month.',
  sources: [card()],
  language: 'en',
  corpus_version: 'v2026.08',
  footer: 'This is legal information, not legal advice. NALSA: 15100',
  crisis_response: null,
  helplines: [{ number: '15100', label: 'Free legal aid (NALSA)' }],
  is_answerable: true,
  quota_remaining: 29,
}

describe('AnswerView', () => {
  it('shows the answer text', () => {
    render(<AnswerView data={baseAnswer} />)
    expect(screen.getByText(/deposit must be refunded/i)).toBeInTheDocument()
  })

  it('renders every source as a link to the government document', () => {
    render(<AnswerView data={baseAnswer} />)
    expect(
      screen.getByRole('link', { name: /Model Tenancy Act/i }),
    ).toHaveAttribute('href', 'https://www.indiacode.nic.in/handle/123456789/1')
  })

  it('shows the corpus version so the answer is visibly time-bound', () => {
    render(<AnswerView data={baseAnswer} />)
    expect(screen.getByText(/v2026\.08/)).toBeInTheDocument()
  })

  it('always shows the legal-aid escalation footer', () => {
    render(<AnswerView data={baseAnswer} />)
    expect(screen.getAllByText(/15100/).length).toBeGreaterThan(0)
  })

  it('renders the crisis response above the answer', () => {
    const { container } = render(
      <AnswerView
        data={{ ...baseAnswer, crisis_response: 'Call 181 for help now.' }}
      />,
    )
    const text = container.textContent ?? ''
    expect(text.indexOf('Call 181')).toBeLessThan(text.indexOf('deposit must be'))
  })

  it('marks the crisis response as an alert region for screen readers', () => {
    render(
      <AnswerView
        data={{ ...baseAnswer, crisis_response: 'Call 181 for help now.' }}
      />,
    )
    expect(screen.getByRole('alert')).toHaveTextContent('Call 181')
  })

  it('shows a clear message when no answer could be grounded', () => {
    render(<AnswerView data={{ ...baseAnswer, is_answerable: false, sources: [] }} />)
    expect(screen.getByTestId('unanswerable')).toBeInTheDocument()
  })

  it('omits the sources section entirely when there are no sources', () => {
    render(<AnswerView data={{ ...baseAnswer, sources: [] }} />)
    expect(screen.queryByRole('heading', { name: /where this comes from/i })).not.toBeInTheDocument()
    expect(screen.queryByRole('link', { name: /model tenancy act/i })).not.toBeInTheDocument()
  })

  it('renders tap-to-call links from structured helplines inside the crisis box, not from prose (C2)', () => {
    render(
      <AnswerView
        data={{
          ...baseAnswer,
          crisis_response: 'Call 112 for help now.',
          helplines: [
            { number: '112', label: 'Emergency' },
            { number: '181', label: "Women's helpline" },
          ],
        }}
      />,
    )
    const alert = screen.getByRole('alert')
    expect(alert.querySelector('a[href="tel:112"]')).toHaveTextContent('Emergency: 112')
    expect(alert.querySelector('a[href="tel:181"]')).toHaveTextContent("Women's helpline: 181")
  })

  it('does not duplicate the helpline list in the footer when a crisis box is already showing it', () => {
    render(
      <AnswerView
        data={{ ...baseAnswer, crisis_response: 'Call 112 for help now.' }}
      />,
    )
    expect(screen.getAllByRole('link', { name: /15100/ })).toHaveLength(1)
  })

  it('renders the NALSA helpline as a tap-to-call link in the footer on an ordinary (non-crisis) turn', () => {
    render(<AnswerView data={baseAnswer} />)
    expect(screen.getByRole('link', { name: /15100/ })).toHaveAttribute('href', 'tel:15100')
  })

  it('does not render a source as a clickable link when its URL is not https (M6)', () => {
    render(
      <AnswerView
        data={{
          ...baseAnswer,
          sources: [
            card({
              chunk_id: 'b',
              source_url: 'http://example.com/insecure',
              title: 'Bad Source',
            }),
          ],
        }}
      />,
    )
    expect(screen.queryByRole('link', { name: /bad source/i })).not.toBeInTheDocument()
    expect(screen.getByText(/bad source/i)).toBeInTheDocument()
  })

  it('renders its own strings in Hindi when the answer language is hi (H3)', () => {
    render(<AnswerView data={{ ...baseAnswer, language: 'hi' }} />)
    expect(screen.getByText('यह जानकारी कहाँ से है')).toBeInTheDocument()
    expect(screen.getByText(/v2026\.08.*स्नैपशॉट/)).toBeInTheDocument()
  })

  it('localises the Sources region aria-label instead of hardcoding English (LOW, re-review)', () => {
    render(<AnswerView data={{ ...baseAnswer, language: 'hi' }} />)
    expect(screen.getByRole('region', { name: 'यह जानकारी कहाँ से है' })).toBeInTheDocument()
  })

  it('marks the cited law with its own heading so it is distinct from the system framing', () => {
    render(<AnswerView data={baseAnswer} />)
    expect(screen.getByRole('heading', { name: /what the law says/i })).toBeInTheDocument()
    expect(
      screen.getByText(/assembled only from the sources listed below/i),
    ).toBeInTheDocument()
  })

  it('does not claim "what the law says" when nothing could be grounded in a source', () => {
    // An unanswerable turn carries no sources, so there is no law to be
    // quoting -- heading it "What the law says" would dress up a
    // "we found nothing" response as a legal statement.
    render(<AnswerView data={{ ...baseAnswer, is_answerable: false, sources: [] }} />)
    expect(
      screen.queryByRole('heading', { name: /what the law says/i }),
    ).not.toBeInTheDocument()
  })

  it('renders document content in its own region, structurally apart from the law (Task 17)', () => {
    // The single most important visual requirement of Task 17, asserted
    // structurally rather than by wording: the document region and the
    // sources region are different elements, and neither contains the
    // other's content. A future restyle can move anything it likes as long
    // as that separation survives.
    render(
      <AnswerView
        data={{
          ...baseAnswer,
          document_answer: 'Clause 7 of your lease requires two months of notice.',
          document_citations: [
            { excerpt_id: 'doc:1', document_id: 'd1', filename: 'lease.pdf', page_number: 4 },
          ],
        }}
      />,
    )
    const strings = getStrings('en')
    const documentRegion = screen.getByRole('region', {
      name: strings.documentCitationsHeading,
    })
    const sourcesRegion = screen.getByRole('region', { name: strings.sourcesHeading })

    expect(documentRegion).not.toBe(sourcesRegion)
    expect(documentRegion.contains(sourcesRegion)).toBe(false)
    expect(sourcesRegion.contains(documentRegion)).toBe(false)
    // The law's prose is not inside the document region...
    expect(documentRegion).not.toHaveTextContent('deposit must be refunded')
    // ...and the reader's own filename is not inside the sources region.
    expect(sourcesRegion).not.toHaveTextContent('lease.pdf')
    // The document region says in words that it is not law.
    expect(documentRegion).toHaveTextContent(strings.documentNotLawNote)
  })

  it('never gives document content a link, while every law source keeps one', () => {
    const { container } = render(
      <AnswerView
        data={{
          ...baseAnswer,
          document_answer: 'Clause 7 of your lease requires two months of notice.',
          document_citations: [
            { excerpt_id: 'doc:1', document_id: 'd1', filename: 'lease.pdf', page_number: 4 },
          ],
        }}
      />,
    )
    const documentRegion = screen.getByRole('region', {
      name: getStrings('en').documentCitationsHeading,
    })
    expect(documentRegion.querySelectorAll('a')).toHaveLength(0)
    expect(container.querySelector('a[href^="https://www.indiacode"]')).toBeInTheDocument()
  })

  it('puts the crisis box above the document region as well as above the law', () => {
    const { container } = render(
      <AnswerView
        data={{
          ...baseAnswer,
          crisis_response: 'Call 181 for help now.',
          document_answer: 'Clause 7 of your lease requires two months of notice.',
          document_citations: [],
        }}
      />,
    )
    const text = container.textContent ?? ''
    expect(text.indexOf('Call 181')).toBeLessThan(text.indexOf('Clause 7 of your lease'))
  })

  it('omits the document region entirely when no document contributed to the turn', () => {
    render(<AnswerView data={baseAnswer} />)
    expect(
      screen.queryByRole('region', { name: getStrings('en').documentCitationsHeading }),
    ).not.toBeInTheDocument()
  })

  it('lets the page hoist the crisis box out of the answer without losing it twice over', () => {
    // `page.tsx` renders the latest turn crisis ABOVE the whole thread, so
    // the copy inside the answer would be a second, lower one.
    render(
      <AnswerView
        data={{ ...baseAnswer, crisis_response: 'Call 181 for help now.' }}
        showCrisis={false}
      />,
    )
    expect(screen.queryByTestId('crisis')).not.toBeInTheDocument()
  })

  it('shows the unanswerable framing sentence outside the answer paragraph, in the answer language', () => {
    render(
      <AnswerView
        data={{ ...baseAnswer, is_answerable: false, sources: [], language: 'hi' }}
      />,
    )
    expect(
      screen.getByText('आप फिर भी एक निःशुल्क कानूनी सहायता वकील से मदद पा सकते हैं।'),
    ).toBeInTheDocument()
  })
})

describe('AnswerView: a persuasive-only answer is not headed as law', () => {
  const persuasiveSource: SourceCard = {
    chunk_id: 'kahc-1',
    source_url: 'https://s3.amazonaws.com/kahc-1',
    kind: 'judgment',
    title: null,
    case_id: 'KAHC-2018-1',
    court_code: '29_3',
    decision_date: null,
    judges: [],
    headnote: null,
    authority: 'persuasive',
  }

  it('does not head an answer "What the law says" when no source binds', () => {
    render(<AnswerView data={{ ...baseAnswer, sources: [persuasiveSource] }} />)

    expect(screen.queryByText('What the law says')).not.toBeInTheDocument()
    expect(
      screen.getByText(/What courts in other States have held/i),
    ).toBeInTheDocument()
  })

  it('says plainly that no law of the reader own State was found', () => {
    render(<AnswerView data={{ ...baseAnswer, sources: [persuasiveSource] }} />)

    expect(screen.getByText(/does not govern your case/i)).toBeInTheDocument()
  })

  it('keeps the law heading when even one source binds', () => {
    const binding: SourceCard = { ...persuasiveSource, authority: 'binding' }
    render(
      <AnswerView data={{ ...baseAnswer, sources: [persuasiveSource, binding] }} />,
    )

    expect(screen.getByText('What the law says')).toBeInTheDocument()
    expect(
      screen.queryByText(/What courts in other States have held/i),
    ).not.toBeInTheDocument()
  })
})

describe('an answer whose only law is tribunal decisions', () => {
  const drat = card({
    chunk_id: 'drat:abab:0',
    kind: 'judgment',
    case_id: 'drat:abab',
    authority: 'persuasive',
    tribunal: 'DEBT RECOVERY APPELLATE TRIBUNAL - DELHI',
  })

  it('is framed as what tribunals decided, not as other States’ courts', () => {
    render(<AnswerView data={{ ...baseAnswer, sources: [drat] }} />)

    const strings = getStrings('en')
    expect(screen.getByText(strings.tribunalOnlyHeading)).toBeInTheDocument()
    expect(screen.queryByText(strings.persuasiveOnlyHeading)).toBeNull()
  })

  describe('with practical guidance', () => {
    const strings = getStrings('en')
    const guidance = {
      summary: 'Ask for the refund in writing.',
      steps: [{ text: 'Write to your landlord.', claim_refs: [1] }],
      contacts: [],
      ask_a_lawyer: [],
    }

    it('puts "What you can do" before "What the law says"', () => {
      render(<AnswerView data={{ ...baseAnswer, guidance }} />)

      const doing = screen.getByRole('heading', { name: 'What you can do' })
      const law = screen.getByRole('heading', { name: strings.answerHeading })
      expect(doing.compareDocumentPosition(law) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
    })

    it('keeps the crisis alert above the guidance', () => {
      render(
        <AnswerView data={{ ...baseAnswer, guidance, crisis_response: 'If you are in danger, call 112.' }} />,
      )

      const alert = screen.getByRole('alert')
      const doing = screen.getByRole('heading', { name: 'What you can do' })
      expect(alert.compareDocumentPosition(doing) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
    })

    it('renders exactly as before when there is no guidance', () => {
      render(<AnswerView data={{ ...baseAnswer, guidance: null }} />)

      expect(screen.queryByRole('heading', { name: 'What you can do' })).toBeNull()
    })
  })
})

