import type { Language } from './languages'

/**
 * The Mode B settings page: free questions left, and the person's own
 * OpenRouter key. Hindi is best-effort pending a native-speaker review, the
 * same caveat the rest of the interface carries.
 */
export interface SettingsStrings {
  pageTitle: string
  backToChat: string
  loading: string
  loadFailed: string
  signedOutTitle: string
  signedOutBody: string
  signInCta: string

  allowanceTitle: string
  allowanceUsage: (remaining: number, total: number) => string
  allowanceSpent: string
  allowanceExplainer: string

  keyTitle: string
  keyExplainer: string
  keyOnFile: (hint: string, model: string) => string
  keyNone: string
  getKeyLink: string
  keyLabel: string
  keyPlaceholder: string
  keyPrivacy: string
  modelLabel: string
  modelHelp: string
  modelsLoadFailed: string
  freeBadge: string
  verifiedBadge: string
  pricePerMillion: (prompt: string, completion: string) => string
  freeRateLimitNote: string
  saveButton: string
  savingButton: string
  saved: string
  saveFailed: string
  removeButton: string
  removeConfirm: string
  removed: string
  removeFailed: string
  changeKeyButton: string
}

const EN: SettingsStrings = {
  pageTitle: 'Settings',
  backToChat: 'Back to OpenLaw',
  loading: 'Loading your settings…',
  loadFailed: 'We could not load your settings. Please refresh the page.',
  signedOutTitle: 'Sign in to see your settings',
  signedOutBody: 'Your free questions and your OpenRouter key belong to your account.',
  signInCta: 'Sign in',

  allowanceTitle: 'Free questions',
  allowanceUsage: (remaining, total) => `${remaining} of ${total} left`,
  allowanceSpent: 'You have used all your free questions.',
  allowanceExplainer:
    'These are on us, once. After that you can keep asking on your own OpenRouter account, which has free models.',

  keyTitle: 'Your OpenRouter key',
  keyExplainer:
    'Once your free questions are used, OpenLaw answers on your OpenRouter account and model. Questions are billed by OpenRouter, to you; OpenLaw never charges you.',
  keyOnFile: (hint, model) => `A key ending ${hint} is saved, using ${model}.`,
  keyNone: 'No key saved yet.',
  getKeyLink: 'Get a key from OpenRouter',
  keyLabel: 'OpenRouter API key',
  keyPlaceholder: 'sk-or-v1-…',
  keyPrivacy:
    'Your key is checked with OpenRouter, then stored encrypted. It is never shown again, here or anywhere else.',
  modelLabel: 'Model',
  modelHelp:
    'Only models that can give OpenLaw the structured answers it needs are listed. “Tested” models were run through OpenLaw and gave cited answers.',
  modelsLoadFailed: 'We could not load the list of models. Please try again in a minute.',
  freeBadge: 'Free',
  verifiedBadge: 'Tested with OpenLaw',
  pricePerMillion: (prompt, completion) => `$${prompt} in / $${completion} out per million tokens`,
  freeRateLimitNote:
    'Free models are rate-limited by OpenRouter. If one is busy, wait a minute or pick another.',
  saveButton: 'Save key',
  savingButton: 'Checking your key with OpenRouter…',
  saved: 'Saved. Your next question past the free ones will use this key.',
  saveFailed: 'Something went wrong saving your key. Please try again.',
  removeButton: 'Remove key',
  removeConfirm: 'Remove your saved key? Once your free questions are used, you will need to add one again to keep asking.',
  removed: 'Your key has been removed.',
  removeFailed: 'We could not remove your key. Please try again.',
  changeKeyButton: 'Use a different key or model',
}

const HI: SettingsStrings = {
  pageTitle: 'सेटिंग्स',
  backToChat: 'OpenLaw पर वापस जाएं',
  loading: 'आपकी सेटिंग्स लोड हो रही हैं…',
  loadFailed: 'हम आपकी सेटिंग्स लोड नहीं कर सके। कृपया पेज रीफ़्रेश करें।',
  signedOutTitle: 'अपनी सेटिंग्स देखने के लिए साइन इन करें',
  signedOutBody: 'आपके मुफ़्त सवाल और आपकी OpenRouter कुंजी आपके खाते से जुड़े हैं।',
  signInCta: 'साइन इन करें',

  allowanceTitle: 'मुफ़्त सवाल',
  allowanceUsage: (remaining, total) => `${total} में से ${remaining} बाकी`,
  allowanceSpent: 'आपके सभी मुफ़्त सवाल पूरे हो गए हैं।',
  allowanceExplainer:
    'ये एक बार हमारी तरफ़ से हैं। उसके बाद आप अपने OpenRouter खाते पर सवाल पूछते रह सकते हैं, जिसमें मुफ़्त मॉडल भी हैं।',

  keyTitle: 'आपकी OpenRouter कुंजी',
  keyExplainer:
    'मुफ़्त सवाल पूरे होने के बाद, OpenLaw आपके OpenRouter खाते और मॉडल पर जवाब देता है। सवालों का बिल OpenRouter आपको देता है; OpenLaw आपसे कभी कोई शुल्क नहीं लेता।',
  keyOnFile: (hint, model) => `${hint} पर खत्म होने वाली कुंजी सहेजी गई है, मॉडल: ${model}।`,
  keyNone: 'अभी तक कोई कुंजी सहेजी नहीं गई है।',
  getKeyLink: 'OpenRouter से कुंजी लें',
  keyLabel: 'OpenRouter API कुंजी',
  keyPlaceholder: 'sk-or-v1-…',
  keyPrivacy:
    'आपकी कुंजी OpenRouter से जाँची जाती है, फिर एन्क्रिप्ट करके सहेजी जाती है। इसे फिर कभी, कहीं नहीं दिखाया जाता।',
  modelLabel: 'मॉडल',
  modelHelp:
    'केवल वे मॉडल दिखाए गए हैं जो OpenLaw को ज़रूरी संरचित उत्तर दे सकते हैं। “जाँचे गए” मॉडल OpenLaw पर चलाए गए और उन्होंने स्रोत सहित उत्तर दिए।',
  modelsLoadFailed: 'हम मॉडलों की सूची लोड नहीं कर सके। कृपया एक मिनट बाद फिर कोशिश करें।',
  freeBadge: 'मुफ़्त',
  verifiedBadge: 'OpenLaw पर जाँचा गया',
  pricePerMillion: (prompt, completion) => `$${prompt} इनपुट / $${completion} आउटपुट प्रति दस लाख टोकन`,
  freeRateLimitNote:
    'मुफ़्त मॉडलों पर OpenRouter सीमा लगाता है। अगर कोई व्यस्त हो, तो एक मिनट रुकें या दूसरा चुनें।',
  saveButton: 'कुंजी सहेजें',
  savingButton: 'OpenRouter से आपकी कुंजी जाँची जा रही है…',
  saved: 'सहेज लिया गया। मुफ़्त सवालों के बाद आपका अगला सवाल इसी कुंजी का उपयोग करेगा।',
  saveFailed: 'आपकी कुंजी सहेजते समय कुछ गड़बड़ हो गई। कृपया फिर कोशिश करें।',
  removeButton: 'कुंजी हटाएं',
  removeConfirm:
    'अपनी सहेजी हुई कुंजी हटाएं? मुफ़्त सवाल पूरे होने के बाद, सवाल पूछते रहने के लिए आपको फिर से कुंजी जोड़नी होगी।',
  removed: 'आपकी कुंजी हटा दी गई है।',
  removeFailed: 'हम आपकी कुंजी नहीं हटा सके। कृपया फिर कोशिश करें।',
  changeKeyButton: 'दूसरी कुंजी या मॉडल इस्तेमाल करें',
}

export function getSettingsStrings(language: Language['code'] | string): SettingsStrings {
  return language === 'hi' ? HI : EN
}
