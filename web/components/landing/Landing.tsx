import { getLandingStrings } from './landingStrings'
import LandingHero from './LandingHero'
import LandingPlans from './LandingPlans'
import LandingProof from './LandingProof'
import { parseVideoSource } from './videoSource'

interface LandingProps {
  language: 'en' | 'hi'
}

/**
 * The Mode B front page for a signed-out visitor. Server-rendered, no client
 * JavaScript of its own: it must be fast on a cheap phone and readable by
 * search engines. Nothing here can ask a question; every call to action goes
 * to sign-up.
 */
export default function Landing({ language }: LandingProps) {
  const strings = getLandingStrings(language)
  const signupHref = language === 'hi' ? '/signup?language=hi' : '/signup'
  const video = parseVideoSource(process.env.OPENLAW_LANDING_VIDEO_URL)
  return (
    <div lang={language} className="min-h-screen bg-ol-cream">
      <LandingHero strings={strings} signupHref={signupHref} />
      <main>
        <LandingProof strings={strings} video={video} />
        <LandingPlans strings={strings} signupHref={signupHref} />
      </main>
    </div>
  )
}
