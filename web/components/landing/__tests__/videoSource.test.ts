import { describe, expect, it } from 'vitest'
import { parseVideoSource } from '../videoSource'

describe('parseVideoSource', () => {
  it.each([
    'https://www.youtube.com/watch?v=dQw4w9WgXcQ',
    'https://youtu.be/dQw4w9WgXcQ',
    'https://www.youtube.com/embed/dQw4w9WgXcQ',
  ])('embeds YouTube privately (%s)', (url) => {
    expect(parseVideoSource(url)).toEqual({
      kind: 'youtube',
      embedUrl: 'https://www.youtube-nocookie.com/embed/dQw4w9WgXcQ',
    })
  })

  it('plays a direct video file', () => {
    expect(parseVideoSource('https://cdn.example/demo.mp4')).toEqual({
      kind: 'file',
      src: 'https://cdn.example/demo.mp4',
    })
  })

  it.each([
    undefined,
    '',
    'not a url',
    'http://cdn.example/demo.mp4',
    'javascript:alert(1)',
    'https://evil.example/page.html',
    'https://www.youtube.com/watch?v=bad"><script>',
  ])('shows nothing for %s', (url) => {
    expect(parseVideoSource(url)).toBeNull()
  })
})
