import Image from 'next/image'
import Link from 'next/link'
import type { LandingStrings } from './landingStrings'
import LandingMark from './LandingMark'

interface LandingHeroProps {
  strings: LandingStrings
  signupHref: string
}

export const PRIMARY_CTA =
  'inline-flex min-h-12 items-center justify-center rounded-lg bg-ol-saffron px-6 font-semibold text-ol-night no-underline transition-colors hover:bg-ol-saffron-deep focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ol-saffron focus-visible:ring-offset-2 focus-visible:ring-offset-ol-night'

const NAV_LINK = 'text-ol-mist no-underline hover:text-ol-cream'

/** Top bar and hero, on night: the one dark band that sets the brand. */
export default function LandingHero({ strings, signupHref }: LandingHeroProps) {
  return (
    <div className="bg-ol-night text-ol-cream">
      <header className="mx-auto flex max-w-6xl items-center justify-between gap-4 px-4 py-5">
        <Link href="/" className="flex items-center gap-2 text-lg font-semibold text-ol-cream no-underline">
          <LandingMark />
          OpenLaw
        </Link>
        <nav aria-label="OpenLaw" className="flex items-center gap-5 text-sm">
          <a href="#how" className={`hidden sm:inline ${NAV_LINK}`}>{strings.navHow}</a>
          <a href="#pricing" className={`hidden sm:inline ${NAV_LINK}`}>{strings.navPricing}</a>
          <a href="#faq" className={`hidden sm:inline ${NAV_LINK}`}>{strings.navFaq}</a>
          <a href={strings.switchLanguageHref} className={NAV_LINK} lang={strings.switchLanguage === 'English' ? 'en' : 'hi'}>
            {strings.switchLanguage}
          </a>
          <a href={signupHref} className="font-semibold text-ol-saffron no-underline hover:underline">
            {strings.signIn}
          </a>
        </nav>
      </header>

      <section className="mx-auto grid max-w-6xl items-center gap-12 px-4 pb-20 pt-10 md:grid-cols-[1.15fr_0.85fr] md:pt-16">
        <div className="flex flex-col gap-6">
          <p className="text-sm font-semibold uppercase tracking-widest text-ol-saffron">{strings.heroEyebrow}</p>
          <h1 className="text-4xl font-semibold leading-tight tracking-tight sm:text-5xl lg:text-6xl">
            {strings.heroTitle}
          </h1>
          <p className="max-w-xl text-lg leading-relaxed text-ol-mist">{strings.heroBody}</p>
          <div className="flex flex-wrap items-center gap-4">
            <a href={signupHref} className={PRIMARY_CTA}>{strings.heroCta}</a>
            <a href="#how" className="font-semibold text-ol-cream underline decoration-ol-saffron decoration-2 underline-offset-4">
              {strings.heroSecondary}
            </a>
          </div>
          <dl className="mt-4 grid grid-cols-2 gap-6 border-t border-ol-rule pt-6 sm:grid-cols-4">
            {strings.stats.map((stat) => (
              <div key={stat.label} className="flex flex-col-reverse gap-1">
                <dt className="text-sm text-ol-mist">{stat.label}</dt>
                <dd className="text-2xl font-semibold text-ol-cream">{stat.value}</dd>
              </div>
            ))}
          </dl>
        </div>
        <div className="mx-auto w-full max-w-[300px]">
          <div className="rounded-[2.25rem] border border-ol-rule bg-ol-night-raised p-2 shadow-2xl shadow-black/40">
            <Image
              src="/landing/mode-a-phone.png"
              alt={strings.phoneAlt}
              width={390}
              height={844}
              priority
              className="h-auto w-full rounded-[1.75rem]"
            />
          </div>
        </div>
      </section>
    </div>
  )
}
