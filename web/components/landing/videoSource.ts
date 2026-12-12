/**
 * Turns the operator's `OPENLAW_LANDING_VIDEO_URL` into something safe to
 * embed, or nothing. Only https. A YouTube link becomes a privacy-enhanced
 * (youtube-nocookie) embed; a direct .mp4/.webm plays in a <video>. Anything
 * else is ignored and the section is not shown: a typo must not put an
 * arbitrary page in an iframe on the front page.
 */
export type VideoSource = { kind: 'youtube'; embedUrl: string } | { kind: 'file'; src: string }

const YOUTUBE_ID = /^[A-Za-z0-9_-]{11}$/

function youtubeId(url: URL): string | null {
  const host = url.hostname.replace(/^www\./, '')
  if (host === 'youtu.be') return url.pathname.slice(1)
  if (host !== 'youtube.com' && host !== 'm.youtube.com') return null
  if (url.pathname === '/watch') return url.searchParams.get('v')
  const match = url.pathname.match(/^\/(?:embed|shorts)\/([^/]+)/)
  return match ? match[1] : null
}

export function parseVideoSource(raw: string | undefined): VideoSource | null {
  if (!raw) return null
  let url: URL
  try {
    url = new URL(raw.trim())
  } catch {
    return null
  }
  if (url.protocol !== 'https:') return null
  const id = youtubeId(url)
  if (id !== null) {
    return YOUTUBE_ID.test(id) ? { kind: 'youtube', embedUrl: `https://www.youtube-nocookie.com/embed/${id}` } : null
  }
  return /\.(mp4|webm)$/i.test(url.pathname) ? { kind: 'file', src: url.toString() } : null
}
