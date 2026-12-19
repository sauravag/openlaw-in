import { render, screen, within } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import GuidanceView from '../GuidanceView'
import { getStrings } from '@/lib/strings'
import type { GuidanceData } from '@/lib/types'

const guidance: GuidanceData = {
  summary: 'You do not have to go with them on a verbal request.',
  steps: [
    { text: 'Ask the officers for a written notice.', claim_refs: [2] },
    { text: 'Note their names and the time.', claim_refs: [] },
  ],
  contacts: [
    { label: 'Free legal aid (NALSA)', phone: '15100', url: null },
    { label: 'Cyber crime helpline', phone: '1930', url: 'https://cybercrime.gov.in' },
  ],
  ask_a_lawyer: ['Can they question him at home?'],
}

describe('GuidanceView', () => {
  const strings = getStrings('en')

  it('is headed "What you can do" and labelled as guidance, not legal advice', () => {
    render(<GuidanceView guidance={guidance} language="en" />)

    expect(screen.getByRole('heading', { name: 'What you can do' })).toBeInTheDocument()
    expect(screen.getByText('Practical guidance, not legal advice.')).toBeInTheDocument()
    expect(screen.getByText(guidance.summary)).toBeInTheDocument()
  })

  it('lists the steps in order', () => {
    render(<GuidanceView guidance={guidance} language="en" />)

    const items = within(screen.getByRole('list', { name: strings.guidanceStepsLabel })).getAllByRole('listitem')
    expect(items).toHaveLength(2)
    expect(items[0]).toHaveTextContent('Ask the officers for a written notice.')
  })

  it('points a step that relies on law to the law below, and only that step', () => {
    render(<GuidanceView guidance={guidance} language="en" />)

    const items = within(screen.getByRole('list', { name: strings.guidanceStepsLabel })).getAllByRole('listitem')
    expect(items[0]).toHaveTextContent(strings.seeLawBelow)
    expect(items[1]).not.toHaveTextContent(strings.seeLawBelow)
  })

  it('renders contacts as tap-to-call and web links', () => {
    render(<GuidanceView guidance={guidance} language="en" />)

    expect(screen.getByRole('link', { name: /15100/ })).toHaveAttribute('href', 'tel:15100')
    const portal = screen.getByRole('link', { name: /cybercrime\.gov\.in/ })
    expect(portal).toHaveAttribute('href', 'https://cybercrime.gov.in')
    expect(portal).toHaveAttribute('rel', expect.stringContaining('noopener'))
  })

  it('shows questions to ask a lawyer', () => {
    render(<GuidanceView guidance={guidance} language="en" />)

    expect(screen.getByRole('heading', { name: strings.askALawyerHeading })).toBeInTheDocument()
    expect(screen.getByText('Can they question him at home?')).toBeInTheDocument()
  })

  it('omits empty sections', () => {
    render(<GuidanceView guidance={{ ...guidance, steps: [], contacts: [], ask_a_lawyer: [] }} language="en" />)

    expect(screen.queryByRole('list')).toBeNull()
    expect(screen.queryByRole('heading', { name: strings.askALawyerHeading })).toBeNull()
  })

  it('renders its own copy in Hindi', () => {
    render(<GuidanceView guidance={guidance} language="hi" />)

    expect(screen.getByRole('heading', { name: 'आप क्या कर सकते हैं' })).toBeInTheDocument()
    expect(screen.getByText('व्यावहारिक मार्गदर्शन, क़ानूनी सलाह नहीं।')).toBeInTheDocument()
  })

  it('gives each guidance block its own heading id, so each section is labelled by its own heading', () => {
    render(
      <>
        <GuidanceView guidance={guidance} language="en" />
        <GuidanceView guidance={{ ...guidance, summary: 'Second turn.' }} language="en" />
      </>,
    )

    const sections = screen.getAllByRole('region', { name: 'What you can do' })
    const ids = sections.map((section) => section.getAttribute('aria-labelledby'))
    expect(new Set(ids).size).toBe(2)
  })
})

