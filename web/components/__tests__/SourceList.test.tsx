import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import SourceList from '../SourceList'
import type { SourceCard } from '@/lib/types'

function card(overrides: Partial<SourceCard> = {}): SourceCard {
  return {
    chunk_id: 'c',
    source_url: 'https://www.indiacode.nic.in/handle/123456789/2385',
    kind: 'provision',
    title: null,
    case_id: null,
    court_code: null,
    decision_date: null,
    judges: [],
    headnote: null,
    authority: 'binding',
    ...overrides,
  }
}

const statute: SourceCard = card({
  chunk_id: 'statute-1',
  title: 'Model Tenancy Act',
})

// The real shape of a Supreme Court citation: the judgment payload has no
// `title` key, so `title` is null and the URL is a tarball nobody can read --
// but since Plan 6 Task 7 the response carries the case id and decision date
// the corpus recorded, so the card no longer has to fall back to a bare kind.
const judgment: SourceCard = card({
  chunk_id: 'judgment-1',
  source_url:
    'https://indian-supreme-court-judgments.s3.amazonaws.com/data/tar/1963_INSC_244.tar',
  kind: 'judgment',
  case_id: '1963_INSC_244',
  decision_date: '1963-04-05',
})

describe('SourceList', () => {
  it('names a judgment by the case id the response actually carries', () => {
    render(<SourceList sources={[judgment]} language="en" />)

    const link = screen.getByRole('link', { name: /1963_INSC_244/ })
    expect(link).toHaveAttribute('href', judgment.source_url)
    // The old UI printed the whole S3 path as the link text.
    expect(screen.queryByText(/s3\.amazonaws\.com\/data\/tar/)).not.toBeInTheDocument()
  })

  it('shows the decision date when the corpus recorded one', () => {
    render(<SourceList sources={[judgment]} language="en" />)
    expect(screen.getByText(/1963-04-05/)).toBeInTheDocument()
  })

  it('falls back to the kind, not to a placeholder, when nothing names it', () => {
    render(<SourceList sources={[card({ kind: 'judgment' })]} language="en" />)

    expect(screen.getByRole('link', { name: /court judgment/i })).toBeInTheDocument()
  })

  it('never renders the literal null or None where a field is missing', () => {
    const { container } = render(
      <SourceList sources={[card({ kind: 'judgment' })]} language="en" />,
    )
    expect(container.textContent).not.toMatch(/\b(null|None|undefined)\b/)
  })

  it('labels a statute and a judgment differently in words, not only in colour', () => {
    render(<SourceList sources={[statute, judgment]} language="en" />)
    expect(screen.getByText('Act or regulation')).toBeInTheDocument()
    expect(screen.getByText('Court judgment')).toBeInTheDocument()
  })

  it('keeps a titled statute linked to its government URL', () => {
    render(<SourceList sources={[statute]} language="en" />)
    expect(screen.getByRole('link', { name: /model tenancy act/i })).toHaveAttribute(
      'href',
      statute.source_url,
    )
  })

  it('shows the host so the reader knows where the link goes', () => {
    render(<SourceList sources={[statute]} language="en" />)
    expect(screen.getByText('Opens indiacode.nic.in')).toBeInTheDocument()
  })

  it('does not link a source whose URL is not https (M6)', () => {
    render(
      <SourceList
        sources={[card({ source_url: 'http://example.com/x', title: 'Bad Source' })]}
        language="en"
      />,
    )
    expect(screen.queryByRole('link', { name: /bad source/i })).not.toBeInTheDocument()
    expect(screen.getByText('Bad Source')).toBeInTheDocument()
  })

  it('still names a card whose new fields a server did not send', () => {
    // Deploy skew: an older API omits `kind` and the judgment fields
    // entirely. The card must degrade to the neutral kind word rather than
    // render a blank link or the word "undefined" -- `lib/api.ts` lets a
    // response through on `chunk_id`/`source_url` alone, on purpose, since a
    // blanked page is a worse failure than a vaguer label.
    const legacy = {
      chunk_id: 'legacy',
      source_url: 'https://www.indiacode.nic.in/handle/1',
    } as unknown as SourceCard

    const { container } = render(<SourceList sources={[legacy]} language="en" />)

    expect(screen.getByRole('link', { name: 'Government document' })).toBeInTheDocument()
    expect(container.textContent).not.toMatch(/\b(null|None|undefined)\b/)
  })

  it('renders nothing at all when there are no sources', () => {
    const { container } = render(<SourceList sources={[]} language="en" />)
    expect(container).toBeEmptyDOMElement()
  })

  it('localises the kind labels rather than hardcoding English', () => {
    render(<SourceList sources={[statute, card({ kind: 'judgment' })]} language="hi" />)
    expect(screen.getByText('अधिनियम या नियम')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'अदालत का फैसला' })).toBeInTheDocument()
  })
})

describe('SourceList: authority that does not bind the reader', () => {
  const persuasive: SourceCard = card({
    chunk_id: 'kahc-1',
    source_url: 'https://s3.amazonaws.com/kahc-1',
    kind: 'judgment',
    case_id: 'KAHC-2018-1',
    court_code: '29_3',
    authority: 'persuasive',
  })

  it('puts other States rulings under their own heading', () => {
    render(<SourceList sources={[statute, persuasive]} language="en" />)

    expect(
      screen.getByRole('region', { name: /other States/i }),
    ).toBeInTheDocument()
    expect(
      screen.getByRole('region', { name: /Where this comes from/i }),
    ).toBeInTheDocument()
  })

  it('warns in plain words that they do not apply where the reader lives', () => {
    render(<SourceList sources={[statute, persuasive]} language="en" />)

    expect(screen.getByText(/do not apply where you live/i)).toBeInTheDocument()
    // "Persuasive authority" is a term of art a citizen will not know.
    expect(screen.queryByText(/persuasive authority/i)).not.toBeInTheDocument()
  })

  it('keeps the binding citation out of the non-binding group', () => {
    render(<SourceList sources={[statute, persuasive]} language="en" />)

    const otherStates = screen.getByRole('region', { name: /other States/i })
    expect(otherStates).toHaveTextContent('KAHC-2018-1')
    expect(otherStates).not.toHaveTextContent('Model Tenancy Act')
  })

  it('renders exactly as before when nothing is merely persuasive', () => {
    render(<SourceList sources={[statute, judgment]} language="en" />)

    expect(screen.queryByRole('region', { name: /other States/i })).not.toBeInTheDocument()
    expect(screen.queryByText(/do not apply where you live/i)).not.toBeInTheDocument()
  })

  it('warns in the reader own language', () => {
    render(<SourceList sources={[persuasive]} language="hi" />)

    expect(screen.getByText(/आपके राज्य में लागू नहीं होते/)).toBeInTheDocument()
  })
})

describe('SourceList: the governing group must stay clean', () => {
  const persuasive: SourceCard = card({
    chunk_id: 'kahc-1',
    source_url: 'https://s3.amazonaws.com/kahc-1',
    kind: 'judgment',
    case_id: 'KAHC-2018-1',
    court_code: '29_3',
    authority: 'persuasive',
  })

  it('keeps a non-binding ruling out of the governing group', () => {
    // Without this the split could be deleted outright and every other test
    // here would still pass: they only check that the persuasive group holds
    // the persuasive card, never that the governing group does not.
    render(<SourceList sources={[statute, persuasive]} language="en" />)

    const governing = screen.getByRole('region', { name: /Where this comes from/i })
    expect(governing).not.toHaveTextContent('KAHC-2018-1')
    expect(screen.getAllByRole('link', { name: /KAHC-2018-1/ })).toHaveLength(1)
  })

  it('treats an unrecognised authority as non-binding, never as governing', () => {
    // Fail safe: presenting another State's ruling as the law that applies is
    // the harm; labelling binding law as persuasive is only over-cautious.
    const unknown = { ...persuasive, authority: 'sometimes' as SourceCard['authority'] }
    render(<SourceList sources={[statute, unknown]} language="en" />)

    const governing = screen.getByRole('region', { name: /Where this comes from/i })
    expect(governing).not.toHaveTextContent('KAHC-2018-1')
    expect(screen.getByRole('region', { name: /other States/i })).toHaveTextContent(
      'KAHC-2018-1',
    )
  })
})

describe('a hosted copy rather than the government text', () => {
  const hosted = card({
    chunk_id: 'mca-1',
    title: 'G.S.R.259 (E)',
    source_url: 'https://acts-india.vaquill.ai/REG_MCA_mcanotifications14300gsr259e/act.pdf',
    official_source: false,
  })

  it('still links to it, and says plainly that it is unofficial', () => {
    render(<SourceList sources={[hosted]} language="en" />)

    expect(screen.getByRole('link', { name: 'G.S.R.259 (E)' })).toHaveAttribute('href', hosted.source_url)
    expect(screen.getByText(/Unofficial copy/)).toBeInTheDocument()
  })

  it('says so in Hindi', () => {
    render(<SourceList sources={[hosted]} language="hi" />)

    expect(screen.getByText(/अनौपचारिक प्रति/)).toBeInTheDocument()
  })

  it('says nothing for a government source', () => {
    render(<SourceList sources={[statute]} language="en" />)

    expect(screen.queryByText(/Unofficial copy/)).toBeNull()
  })

  it('says nothing for a citation saved before the field existed', () => {
    const { official_source: _omitted, ...older } = { ...statute, official_source: undefined }
    render(<SourceList sources={[older as SourceCard]} language="en" />)

    expect(screen.queryByText(/Unofficial copy/)).toBeNull()
  })
})

describe('tribunal decisions', () => {
  const drat = card({
    chunk_id: 'drat:abab:0',
    kind: 'judgment',
    case_id: 'drat:abab',
    title: 'PC JEWELLER LTD v. STATE BANK OF INDIA & ORS.',
    source_url: 'https://cis.drt.gov.in/drtlive/view-document/L3VwbG9hZHM=',
    authority: 'persuasive',
    tribunal: 'DEBT RECOVERY APPELLATE TRIBUNAL - DELHI',
  })
  const otherHighCourt = card({ chunk_id: 'ka-1', kind: 'judgment', case_id: 'KA-1', authority: 'persuasive' })

  it('get their own group, never the other-High-Courts one', () => {
    render(<SourceList sources={[statute, drat]} language="en" />)

    expect(screen.getByRole('heading', { name: 'Tribunal decisions' })).toBeInTheDocument()
    expect(screen.queryByRole('heading', { name: "From other States' High Courts" })).toBeNull()
  })

  it('name the tribunal above the parties, and are not called a court judgment', () => {
    render(<SourceList sources={[drat]} language="en" />)

    expect(screen.getByText('Tribunal decision · DEBT RECOVERY APPELLATE TRIBUNAL - DELHI')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: drat.title as string })).toHaveAttribute('href', drat.source_url)
    expect(screen.queryByText('Court judgment')).toBeNull()
  })

  it('sit beside another State’s High Court, each in its own group', () => {
    render(<SourceList sources={[statute, otherHighCourt, drat]} language="en" />)

    expect(screen.getByRole('heading', { name: "From other States' High Courts" })).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: 'Tribunal decisions' })).toBeInTheDocument()
  })

  it('are labelled in Hindi', () => {
    render(<SourceList sources={[drat]} language="hi" />)

    expect(screen.getByRole('heading', { name: 'न्यायाधिकरण के निर्णय' })).toBeInTheDocument()
  })
})

describe('a regulator instrument', () => {
  it('says who issued it, so one tribunal’s rule is never read as another’s', () => {
    const catRule = card({
      chunk_id: 'REG_TRIB_CAT_211procedurerules1987_s015',
      title: '211 Procedure Rules 1987',
      issuer: 'Central Administrative Tribunal',
    })

    render(<SourceList sources={[catRule]} language="en" />)

    expect(screen.getByText('Act or regulation · Central Administrative Tribunal')).toBeInTheDocument()
  })

  it('shows the plain kind when no issuer is known', () => {
    render(<SourceList sources={[statute]} language="en" />)

    expect(screen.getByText('Act or regulation')).toBeInTheDocument()
  })
})
