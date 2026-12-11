import { render, screen, within } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import Landing from '../Landing'

afterEach(() => vi.unstubAllEnvs())

describe('Landing', () => {
  it('offers no way to ask a question or upload anything', () => {
    const { container } = render(<Landing language="en" />)

    expect(screen.queryByRole('textbox')).toBeNull()
    expect(container.querySelector('form, input, textarea')).toBeNull()
  })

  it('sends every call to action to sign-up', () => {
    render(<Landing language="en" />)

    const ctas = [
      screen.getByRole('link', { name: 'Start with 10 free questions' }),
      screen.getByRole('link', { name: 'Get started' }),
      screen.getByRole('link', { name: 'Ask your first question' }),
      screen.getByRole('link', { name: 'Sign in' }),
    ]
    for (const cta of ctas) expect(cta).toHaveAttribute('href', '/signup')
  })

  it('shows example questions, never invented answers', () => {
    render(<Landing language="en" />)

    const examples = screen.getByRole('heading', { name: 'Questions people ask' }).parentElement!
    expect(within(examples).getAllByRole('listitem')).toHaveLength(6)
  })

  it('states its limits plainly', () => {
    render(<Landing language="en" />)

    expect(screen.getByRole('heading', { name: 'What OpenLaw is not' })).toBeInTheDocument()
    expect(screen.getByText(/does not give legal advice\. It helps/)).toBeInTheDocument()
  })

  it('has no video section unless one is configured', () => {
    render(<Landing language="en" />)
    expect(screen.queryByRole('heading', { name: 'See it in action' })).toBeNull()
  })

  it('embeds a configured YouTube video privately', () => {
    vi.stubEnv('OPENLAW_LANDING_VIDEO_URL', 'https://youtu.be/dQw4w9WgXcQ')
    render(<Landing language="en" />)

    expect(screen.getByTitle('See it in action')).toHaveAttribute(
      'src',
      'https://www.youtube-nocookie.com/embed/dQw4w9WgXcQ',
    )
  })

  it('renders in Hindi with Hindi sign-up links', () => {
    render(<Landing language="hi" />)

    expect(screen.getByRole('heading', { level: 1 })).toHaveTextContent('भारतीय कानून')
    expect(screen.getByRole('link', { name: '10 मुफ़्त सवालों से शुरू करें' })).toHaveAttribute(
      'href',
      '/signup?language=hi',
    )
  })
})
