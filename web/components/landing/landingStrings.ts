/**
 * Copy for the Mode B landing page, in English and Hindi.
 *
 * Every factual claim here is one this project can stand behind, because a
 * legal-research tool caught overstating itself is finished:
 *
 * - "32.7 million passages", "25 High Courts": the published corpus
 *   (32,744,799 points), counted against the live index.
 * - Sources link to the official text "wherever the publisher provides one",
 *   not "always": 12.5% of statute passages (regulator instruments) have no
 *   stable government URL upstream, and the README says so.
 * - Free models exist: two were run through the real pipeline on the
 *   bring-your-own-key path and gave cited, correct answers.
 * - Prices are described, not quoted: OpenRouter's change, and a stale
 *   number on a landing page is a broken promise.
 * - The limits section is not optional. It is what makes the rest credible.
 *
 * Hindi is best-effort pending a native-speaker review, as elsewhere.
 */

export interface LandingStrings {
  navHow: string
  navPricing: string
  navFaq: string
  signIn: string
  getStarted: string
  switchLanguage: string
  switchLanguageHref: string

  heroEyebrow: string
  heroTitle: string
  heroBody: string
  heroCta: string
  heroSecondary: string
  stats: { value: string; label: string }[]
  phoneAlt: string

  citationsTitle: string
  citationsBody: string
  citationsPoints: string[]
  answerAlt: string
  sourcesAlt: string

  whyTitle: string
  whyBody: string

  howTitle: string
  howSteps: { title: string; body: string }[]

  examplesTitle: string
  examplesBody: string
  examples: string[]

  videoTitle: string

  pricingTitle: string
  pricingBody: string
  plans: { name: string; price: string; points: string[] }[]

  limitsTitle: string
  limits: string[]

  faqTitle: string
  faqs: { q: string; a: string }[]

  finalTitle: string
  finalBody: string
  finalCta: string

  footerOpenSource: string
  footerNotAdvice: string
}

const EN: LandingStrings = {
  navHow: 'How it works',
  navPricing: 'Pricing',
  navFaq: 'FAQ',
  signIn: 'Sign in',
  getStarted: 'Get started',
  switchLanguage: 'हिंदी',
  switchLanguageHref: '/?language=hi',

  heroEyebrow: 'Free legal research for India',
  heroTitle: 'Indian law, with citations you can check.',
  heroBody:
    'Ask a legal question in plain English or Hindi. Every claim in the answer points to the Act, section or judgment it comes from — so you can read the law yourself.',
  heroCta: 'Start with 10 free questions',
  heroSecondary: 'See how it works',
  stats: [
    { value: '32.7M', label: 'passages of Indian law' },
    { value: '25', label: 'High Courts' },
    { value: 'SC', label: 'Supreme Court judgments' },
    { value: 'EN · हिं', label: 'English and Hindi' },
  ],
  phoneAlt: 'OpenLaw answering a legal question on a phone, with its sources listed below the answer.',

  citationsTitle: 'Every claim, traced to its source',
  citationsBody:
    'OpenLaw searches the actual text of Indian statutes and judgments, then writes an answer from what it found. Nothing is stated from memory.',
  citationsPoints: [
    'Each claim is tied to the passage it came from — an Act, a section, or a judgment.',
    'A claim whose source cannot be found is removed before you see it.',
    'Sources link to the official text wherever the publisher provides one.',
  ],
  answerAlt: 'An OpenLaw answer about arrest rights, each statement followed by a citation.',
  sourcesAlt: 'The sources panel listing the statutes and judgments an answer relied on.',

  whyTitle: 'Why citations matter now',
  whyBody:
    'Indian courts have begun penalising filings that cite judgments an AI invented. OpenLaw is built so that cannot happen: an answer can only cite a passage it actually retrieved, and anything it cannot trace is dropped.',

  howTitle: 'How it works',
  howSteps: [
    {
      title: 'Ask in your own words',
      body: 'Type a question in English or Hindi — or attach a notice, a PDF, or a photo of a document.',
    },
    {
      title: 'OpenLaw searches the law',
      body: 'It looks through 32.7 million passages from central and state Acts, the Supreme Court and 25 High Courts.',
    },
    {
      title: 'Read the answer, then the source',
      body: 'Every claim comes with its citation. Open it and read the law for yourself.',
    },
  ],

  examplesTitle: 'Questions people ask',
  examplesBody: 'Plain questions get plain answers — with the law behind them.',
  examples: [
    'My landlord will not return my deposit. What can I do?',
    'What are my rights if the police arrest me?',
    'A tenant left my shop and took the keys. Can I enter?',
    'What is the punishment for a bounced cheque?',
    'Can my employer withhold my salary?',
    'How do I file a consumer complaint?',
  ],

  videoTitle: 'See it in action',

  pricingTitle: 'Simple, and cheap after free',
  pricingBody: 'Start free. When you need more, use your own OpenRouter account — OpenLaw never charges you.',
  plans: [
    {
      name: 'Start free',
      price: '10 questions',
      points: ['On us, once.', 'No card needed.', 'Upload notices and photos too.'],
    },
    {
      name: 'Your own key',
      price: 'Free or low cost',
      points: [
        'Connect an OpenRouter account.',
        'Choose a free model, or a low-cost one priced in cents per million words.',
        'Billed by OpenRouter, to you.',
      ],
    },
  ],

  limitsTitle: 'What OpenLaw is not',
  limits: [
    'It is not a lawyer and does not give legal advice. It helps you find and understand the law.',
    'The law it holds is a snapshot, not today’s law. Check anything time-sensitive.',
    'District and trial court judgments are not included.',
    'Free models can be slower, and OpenRouter limits how often they can be used.',
  ],

  faqTitle: 'Questions',
  faqs: [
    {
      q: 'Is it really free?',
      a: 'Your first 10 questions are free, once. After that, you connect your own OpenRouter account, which offers free models and low-cost ones. OpenLaw itself never charges you.',
    },
    {
      q: 'What is OpenRouter, and why do I need a key?',
      a: 'OpenRouter is a service that runs AI models. Using your own key means your questions are billed to your account, not to a charity budget, so OpenLaw can stay free for everyone. Getting a key takes a minute.',
    },
    {
      q: 'Is my document private?',
      a: 'Documents you upload are encrypted when stored, used only to answer your questions, and can be deleted at any time. Your OpenRouter key is encrypted too, and is never shown again after you save it.',
    },
    {
      q: 'Where does the law come from?',
      a: 'Central and state Acts, Supreme Court judgments and the judgments of 25 High Courts — 32.7 million passages, published openly so anyone can check them.',
    },
    {
      q: 'Can I trust the answers?',
      a: 'Every claim is tied to a passage OpenLaw actually found, and you can open it. But it is not a lawyer: use it to understand your position, and get advice for decisions that matter.',
    },
    {
      q: 'Is OpenLaw open source?',
      a: 'Yes. The code and the corpus are published under the Apache-2.0 licence.',
    },
  ],

  finalTitle: 'Find the law that applies to you.',
  finalBody: 'Ten questions, free. No card.',
  finalCta: 'Ask your first question',

  footerOpenSource: 'Open source under Apache-2.0',
  footerNotAdvice: 'OpenLaw is a research tool, not a lawyer, and does not give legal advice.',
}

const HI: LandingStrings = {
  navHow: 'यह कैसे काम करता है',
  navPricing: 'कीमत',
  navFaq: 'सवाल-जवाब',
  signIn: 'साइन इन',
  getStarted: 'शुरू करें',
  switchLanguage: 'English',
  switchLanguageHref: '/',

  heroEyebrow: 'भारत के लिए मुफ़्त कानूनी शोध',
  heroTitle: 'भारतीय कानून, ऐसे स्रोतों के साथ जिन्हें आप जाँच सकें।',
  heroBody:
    'सरल हिंदी या अंग्रेज़ी में कानूनी सवाल पूछें। जवाब का हर दावा उस अधिनियम, धारा या फ़ैसले की ओर इशारा करता है जिससे वह आया है — ताकि आप खुद कानून पढ़ सकें।',
  heroCta: '10 मुफ़्त सवालों से शुरू करें',
  heroSecondary: 'देखें यह कैसे काम करता है',
  stats: [
    { value: '3.27 करोड़', label: 'भारतीय कानून के अंश' },
    { value: '25', label: 'उच्च न्यायालय' },
    { value: 'SC', label: 'सर्वोच्च न्यायालय के फ़ैसले' },
    { value: 'हिं · EN', label: 'हिंदी और अंग्रेज़ी' },
  ],
  phoneAlt: 'फ़ोन पर OpenLaw एक कानूनी सवाल का जवाब देते हुए, जवाब के नीचे उसके स्रोत।',

  citationsTitle: 'हर दावा, उसके स्रोत तक',
  citationsBody:
    'OpenLaw भारतीय अधिनियमों और फ़ैसलों का असली पाठ खोजता है, फिर जो मिला उसी से जवाब लिखता है। कुछ भी याद के भरोसे नहीं कहा जाता।',
  citationsPoints: [
    'हर दावा उस अंश से जुड़ा है जिससे वह आया — कोई अधिनियम, धारा या फ़ैसला।',
    'जिस दावे का स्रोत नहीं मिलता, उसे आपके देखने से पहले हटा दिया जाता है।',
    'जहाँ प्रकाशक देता है, वहाँ स्रोत आधिकारिक पाठ से जुड़े होते हैं।',
  ],
  answerAlt: 'गिरफ़्तारी के अधिकारों पर OpenLaw का जवाब, हर कथन के बाद उसका स्रोत।',
  sourcesAlt: 'स्रोत पैनल, जिसमें वे अधिनियम और फ़ैसले हैं जिन पर जवाब आधारित था।',

  whyTitle: 'स्रोत अब क्यों ज़रूरी हैं',
  whyBody:
    'भारतीय अदालतों ने ऐसी दलीलों पर दंड देना शुरू किया है जिनमें AI द्वारा गढ़े गए फ़ैसले उद्धृत थे। OpenLaw ऐसा बना है कि यह न हो सके: जवाब केवल उसी अंश का हवाला दे सकता है जो सच में मिला, और जिसका स्रोत नहीं मिलता वह हटा दिया जाता है।',

  howTitle: 'यह कैसे काम करता है',
  howSteps: [
    {
      title: 'अपने शब्दों में पूछें',
      body: 'हिंदी या अंग्रेज़ी में सवाल लिखें — या कोई नोटिस, PDF या दस्तावेज़ की फ़ोटो जोड़ें।',
    },
    {
      title: 'OpenLaw कानून खोजता है',
      body: 'यह केंद्र और राज्यों के अधिनियमों, सर्वोच्च न्यायालय और 25 उच्च न्यायालयों के 3.27 करोड़ अंशों में खोजता है।',
    },
    {
      title: 'जवाब पढ़ें, फिर स्रोत',
      body: 'हर दावे के साथ उसका हवाला आता है। उसे खोलें और खुद कानून पढ़ें।',
    },
  ],

  examplesTitle: 'लोग जो सवाल पूछते हैं',
  examplesBody: 'सीधे सवालों के सीधे जवाब — कानून के साथ।',
  examples: [
    'मकान मालिक मेरी जमानत राशि नहीं लौटा रहा। मैं क्या कर सकता हूँ?',
    'अगर पुलिस मुझे गिरफ़्तार करे तो मेरे क्या अधिकार हैं?',
    'किरायेदार दुकान छोड़कर चाबी ले गया। क्या मैं अंदर जा सकता हूँ?',
    'चेक बाउंस होने की सज़ा क्या है?',
    'क्या मेरा नियोक्ता मेरा वेतन रोक सकता है?',
    'उपभोक्ता शिकायत कैसे दर्ज करें?',
  ],

  videoTitle: 'इसे काम करते देखें',

  pricingTitle: 'सरल, और मुफ़्त के बाद सस्ता',
  pricingBody: 'मुफ़्त शुरू करें। ज़्यादा चाहिए तो अपना OpenRouter खाता इस्तेमाल करें — OpenLaw आपसे कभी शुल्क नहीं लेता।',
  plans: [
    {
      name: 'मुफ़्त शुरुआत',
      price: '10 सवाल',
      points: ['एक बार, हमारी तरफ़ से।', 'कार्ड की ज़रूरत नहीं।', 'नोटिस और फ़ोटो भी अपलोड करें।'],
    },
    {
      name: 'आपकी अपनी कुंजी',
      price: 'मुफ़्त या कम कीमत',
      points: [
        'एक OpenRouter खाता जोड़ें।',
        'कोई मुफ़्त मॉडल चुनें, या कम कीमत वाला।',
        'बिल OpenRouter आपको देता है।',
      ],
    },
  ],

  limitsTitle: 'OpenLaw क्या नहीं है',
  limits: [
    'यह वकील नहीं है और कानूनी सलाह नहीं देता। यह कानून ढूँढने और समझने में मदद करता है।',
    'इसमें रखा कानून एक स्नैपशॉट है, आज का कानून नहीं। समय-संवेदनशील बातें जाँच लें।',
    'ज़िला और निचली अदालतों के फ़ैसले शामिल नहीं हैं।',
    'मुफ़्त मॉडल धीमे हो सकते हैं, और OpenRouter उनके उपयोग की सीमा तय करता है।',
  ],

  faqTitle: 'सवाल',
  faqs: [
    {
      q: 'क्या यह सच में मुफ़्त है?',
      a: 'आपके पहले 10 सवाल एक बार मुफ़्त हैं। उसके बाद आप अपना OpenRouter खाता जोड़ते हैं, जिसमें मुफ़्त और कम कीमत वाले मॉडल हैं। OpenLaw खुद आपसे कभी शुल्क नहीं लेता।',
    },
    {
      q: 'OpenRouter क्या है, और मुझे कुंजी क्यों चाहिए?',
      a: 'OpenRouter एक सेवा है जो AI मॉडल चलाती है। अपनी कुंजी से आपके सवालों का बिल आपके खाते में जाता है, किसी दान के बजट में नहीं, ताकि OpenLaw सबके लिए मुफ़्त रह सके। कुंजी लेने में एक मिनट लगता है।',
    },
    {
      q: 'क्या मेरा दस्तावेज़ निजी है?',
      a: 'आपके अपलोड किए दस्तावेज़ एन्क्रिप्ट करके रखे जाते हैं, केवल आपके सवालों के जवाब के लिए उपयोग होते हैं, और कभी भी हटाए जा सकते हैं। आपकी OpenRouter कुंजी भी एन्क्रिप्ट रहती है और सहेजने के बाद फिर कभी नहीं दिखाई जाती।',
    },
    {
      q: 'कानून कहाँ से आता है?',
      a: 'केंद्र और राज्यों के अधिनियम, सर्वोच्च न्यायालय के फ़ैसले और 25 उच्च न्यायालयों के फ़ैसले — 3.27 करोड़ अंश, खुले रूप में प्रकाशित ताकि कोई भी जाँच सके।',
    },
    {
      q: 'क्या मैं जवाबों पर भरोसा कर सकता हूँ?',
      a: 'हर दावा उस अंश से जुड़ा है जो OpenLaw को सच में मिला, और आप उसे खोल सकते हैं। पर यह वकील नहीं है: अपनी स्थिति समझने के लिए इसका उपयोग करें, और महत्वपूर्ण फ़ैसलों के लिए सलाह लें।',
    },
    {
      q: 'क्या OpenLaw ओपन सोर्स है?',
      a: 'हाँ। कोड और कानूनी संग्रह Apache-2.0 लाइसेंस के तहत प्रकाशित हैं।',
    },
  ],

  finalTitle: 'वह कानून खोजें जो आप पर लागू होता है।',
  finalBody: 'दस सवाल, मुफ़्त। कार्ड नहीं।',
  finalCta: 'अपना पहला सवाल पूछें',

  footerOpenSource: 'Apache-2.0 के तहत ओपन सोर्स',
  footerNotAdvice: 'OpenLaw एक शोध उपकरण है, वकील नहीं, और कानूनी सलाह नहीं देता।',
}

export function getLandingStrings(language: string): LandingStrings {
  return language === 'hi' ? HI : EN
}
