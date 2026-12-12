import { PRIMARY_CTA } from './LandingHero'
import type { LandingStrings } from './landingStrings'
import LandingMark from './LandingMark'

const SECTION = 'mx-auto max-w-6xl px-4 py-20'
const H2 = 'text-3xl font-semibold tracking-tight text-ol-night sm:text-4xl'

interface PlansProps {
  strings: LandingStrings
  signupHref: string
}

/** Pricing, honest limits, FAQ, closing call to action and footer. */
export default function LandingPlans({ strings, signupHref }: PlansProps) {
  return (
    <>
      <section id="pricing" className={`${SECTION} scroll-mt-8`}>
        <h2 className={H2}>{strings.pricingTitle}</h2>
        <p className="mt-3 max-w-2xl text-lg text-ol-stone">{strings.pricingBody}</p>
        <div className="mt-10 grid gap-6 md:grid-cols-2">
          {strings.plans.map((plan, index) => (
            <div
              key={plan.name}
              className={`flex flex-col gap-4 rounded-2xl p-8 ${
                index === 0 ? 'bg-ol-night text-ol-cream' : 'border border-ol-paper bg-white text-ol-night'
              }`}
            >
              <h3 className={`text-sm font-semibold uppercase tracking-widest ${index === 0 ? 'text-ol-saffron' : 'text-ol-stone'}`}>
                {plan.name}
              </h3>
              <p className="text-3xl font-semibold">{plan.price}</p>
              <ul className="flex flex-col gap-2">
                {plan.points.map((point) => (
                  <li key={point} className={index === 0 ? 'text-ol-mist' : 'text-ol-stone'}>
                    {point}
                  </li>
                ))}
              </ul>
              {index === 0 && (
                <a href={signupHref} className={`${PRIMARY_CTA} mt-2 self-start`}>
                  {strings.getStarted}
                </a>
              )}
            </div>
          ))}
        </div>
      </section>

      <section className="bg-ol-paper">
        <div className={SECTION}>
          <h2 className={H2}>{strings.limitsTitle}</h2>
          <ul className="mt-8 grid gap-4 md:grid-cols-2">
            {strings.limits.map((limit) => (
              <li key={limit} className="rounded-xl bg-ol-cream p-5 leading-relaxed text-ol-night">
                {limit}
              </li>
            ))}
          </ul>
        </div>
      </section>

      <section id="faq" className={`${SECTION} scroll-mt-8`}>
        <h2 className={H2}>{strings.faqTitle}</h2>
        <div className="mt-8 divide-y divide-ol-paper border-y border-ol-paper">
          {strings.faqs.map((faq) => (
            <details key={faq.q} className="group py-5">
              <summary className="flex cursor-pointer list-none items-center justify-between gap-4 text-lg font-semibold text-ol-night">
                {faq.q}
                <span aria-hidden="true" className="text-2xl text-ol-stone transition-transform group-open:rotate-45">+</span>
              </summary>
              <p className="mt-3 max-w-3xl leading-relaxed text-ol-stone">{faq.a}</p>
            </details>
          ))}
        </div>
      </section>

      <section className="bg-ol-night text-ol-cream">
        <div className={`${SECTION} flex flex-col items-start gap-6 md:flex-row md:items-center md:justify-between`}>
          <div>
            <h2 className="text-3xl font-semibold tracking-tight sm:text-4xl">{strings.finalTitle}</h2>
            <p className="mt-2 text-lg text-ol-mist">{strings.finalBody}</p>
          </div>
          <a href={signupHref} className={PRIMARY_CTA}>{strings.finalCta}</a>
        </div>
        <footer className="border-t border-ol-rule">
          <div className="mx-auto flex max-w-6xl flex-col gap-3 px-4 py-8 text-sm text-ol-mist sm:flex-row sm:items-center sm:justify-between">
            <span className="flex items-center gap-2 text-ol-cream">
              <LandingMark size={20} /> OpenLaw
            </span>
            <span>{strings.footerNotAdvice}</span>
            <span>{strings.footerOpenSource}</span>
          </div>
        </footer>
      </section>
    </>
  )
}
