import Image from 'next/image'
import type { LandingStrings } from './landingStrings'
import type { VideoSource } from './videoSource'

const SECTION = 'mx-auto max-w-6xl px-4 py-20'
const H2 = 'text-3xl font-semibold tracking-tight text-ol-night sm:text-4xl'

interface ProofProps {
  strings: LandingStrings
  video: VideoSource | null
}

/** What the product does, shown with real screenshots: citations, why, how, examples, video. */
export default function LandingProof({ strings, video }: ProofProps) {
  return (
    <>
      <section className={`${SECTION} grid items-center gap-12 md:grid-cols-2`}>
        <div className="flex flex-col gap-5">
          <h2 className={H2}>{strings.citationsTitle}</h2>
          <p className="text-lg leading-relaxed text-ol-stone">{strings.citationsBody}</p>
          <ul className="flex flex-col gap-3">
            {strings.citationsPoints.map((point) => (
              <li key={point} className="flex gap-3 text-ol-night">
                <span aria-hidden="true" className="mt-2 h-2 w-2 shrink-0 rounded-full bg-ol-saffron" />
                {point}
              </li>
            ))}
          </ul>
        </div>
        <Image
          src="/landing/mode-a-answer-arrest.png"
          alt={strings.answerAlt}
          width={1280}
          height={1750}
          sizes="(min-width: 768px) 560px, 100vw"
          className="h-auto max-h-[640px] w-full rounded-xl border border-ol-paper object-cover object-top shadow-xl"
        />
      </section>

      <section className="bg-ol-paper">
        <div className={`${SECTION} grid gap-10 md:grid-cols-[0.9fr_1.1fr] md:items-center`}>
          <Image
            src="/landing/mode-a-sources.png"
            alt={strings.sourcesAlt}
            width={782}
            height={1359}
            sizes="(min-width: 768px) 440px, 100vw"
            className="order-2 h-auto max-h-[560px] w-full rounded-xl object-cover object-top shadow-xl md:order-1"
          />
          <div className="order-1 flex flex-col gap-5 md:order-2">
            <h2 className={H2}>{strings.whyTitle}</h2>
            <p className="text-lg leading-relaxed text-ol-stone">{strings.whyBody}</p>
          </div>
        </div>
      </section>

      <section id="how" className={`${SECTION} scroll-mt-8`}>
        <h2 className={H2}>{strings.howTitle}</h2>
        <ol className="mt-10 grid gap-6 md:grid-cols-3">
          {strings.howSteps.map((step, index) => (
            <li key={step.title} className="flex flex-col gap-3 rounded-2xl border border-ol-paper bg-white p-6">
              <span className="flex h-10 w-10 items-center justify-center rounded-full bg-ol-night font-semibold text-ol-saffron">
                {index + 1}
              </span>
              <h3 className="text-xl font-semibold text-ol-night">{step.title}</h3>
              <p className="leading-relaxed text-ol-stone">{step.body}</p>
            </li>
          ))}
        </ol>
      </section>

      <section className="bg-ol-night text-ol-cream">
        <div className={SECTION}>
          <h2 className="text-3xl font-semibold tracking-tight sm:text-4xl">{strings.examplesTitle}</h2>
          <p className="mt-3 text-lg text-ol-mist">{strings.examplesBody}</p>
          <ul className="mt-10 grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
            {strings.examples.map((example) => (
              <li key={example} className="rounded-xl border border-ol-rule bg-ol-night-raised p-5 text-lg leading-snug">
                <span aria-hidden="true" className="mb-2 block font-serif text-3xl leading-none text-ol-saffron">“</span>
                {example}
              </li>
            ))}
          </ul>
        </div>
      </section>

      {video && (
        <section className={SECTION}>
          <h2 className={H2}>{strings.videoTitle}</h2>
          <div className="mt-8 aspect-video overflow-hidden rounded-2xl bg-ol-night shadow-xl">
            {video.kind === 'youtube' ? (
              <iframe
                src={video.embedUrl}
                title={strings.videoTitle}
                className="h-full w-full"
                loading="lazy"
                referrerPolicy="strict-origin-when-cross-origin"
                allow="encrypted-media; picture-in-picture"
                allowFullScreen
              />
            ) : (
              <video src={video.src} controls preload="metadata" className="h-full w-full">
                <track kind="captions" />
              </video>
            )}
          </div>
        </section>
      )}
    </>
  )
}
