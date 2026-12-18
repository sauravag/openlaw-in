import type { Language } from "./languages";

/**
 * Every string the frontend itself contributes to the page (as opposed to
 * text the API returns, which is already localised server-side -- see
 * `openlaw.answers.escalation`'s Hindi dict and `openlaw.api.refusal
 * .refusal_detail`). Task 6 review, H3: selecting Hindi previously changed
 * only the answer body: every label, button, placeholder and error message
 * around it stayed English. This is the one place all of that text lives,
 * keyed by language, so nothing added later can accidentally reintroduce an
 * English-only string next to Hindi content.
 *
 * Only `en`/`hi` -- the two languages this product offers
 * (`lib/languages.ts`) -- so there is no "missing translation" fallback
 * logic to get wrong.
 *
 * **Adding a string means adding it to BOTH dictionaries.** `UIStrings` is
 * the enforcement: a key added to `EN` alone will not compile. The Hindi
 * here is best-effort pending a native-speaker review pass, the same caveat
 * `lib/fallbackHelplines.ts` carries.
 */
export interface UIStrings {
  tagline: string;
  intro: string;
  languageLabel: string;
  questionLabel: string;
  questionPlaceholder: string;
  askButton: string;
  askingButton: string;
  thinkingStatus: string;
  genericError: string;
  timeoutError: string;
  sourcesHeading: string;
  /** Heads the citations that do NOT govern the reader. */
  persuasiveSourcesHeading: string;
  /** Replaces `answerHeading` when NO source governs the reader. */
  persuasiveOnlyHeading: string;
  /** Replaces `answerFramingNote` in the same case. */
  persuasiveOnlyFramingNote: string;
  /**
   * Says, in plain words, that the section above does not apply where the
   * reader lives. "Persuasive authority" is a term of art a citizen has no
   * reason to know, so the copy never uses it.
   */
  persuasiveSourcesNote: string;
  tribunalSourcesHeading: string;
  tribunalSourcesNote: string;
  tribunalOnlyHeading: string;
  tribunalOnlyFramingNote: string;
  sourceTribunalDecision: (tribunal: string) => string;
  corpusNote: (corpusVersion: string) => string;
  unanswerableSuffix: string;
  quotaRemainingLabel: string;
  resetsOnLabel: string;
  signupCta: string;
  settingsCta: string;
  settingsLink: string;
  noScriptNotice: string;
  previousAnswerNotice: string;
  helplineHeading: string;
  helplineNote: string;
  /** Heading above the crisis block, so the alert is not a wall of prose. */
  crisisHeading: string;
  welcomeHeading: string;
  /** Short, honest claims about what this is. Rendered as a list. */
  welcomePoints: readonly string[];
  coverageNote: string;
  examplesHeading: string;
  /** Tappable starter questions. Must not read as legal advice. */
  exampleQuestions: readonly string[];
  answerHeading: string;
  /** Names the boundary between the law and this system's own framing. */
  answerFramingNote: string;
  sourceKindStatute: string;
  sourceKindJudgment: string;
  sourceKindDocument: string;
  /**
   * Names an untitled judgment by the case id the response carries. Judgment
   * payloads have no `title`, so without this the card could only show the
   * kind. It prints the corpus's own id verbatim -- it never composes a case
   * name or a court, which the response does not support.
   */
  sourceCaseLabel: (caseId: string) => string;
  /** Secondary line under a citation, naming the date it was decided. */
  sourceDecidedOn: (date: string) => string;
  /** Secondary line under a citation, naming the host it opens. */
  sourceOpensAt: (host: string) => string;
  sourceUnofficialCopy: string;
  notLegalAdvice: string;

  // --- Conversations and documents (Plan 6 Task 17) ---------------------
  /** Heading above the thread of questions and answers. */
  threadHeading: string;
  /** Small label above the person's own question inside a turn. */
  yourQuestionLabel: string;
  /** Names the documents that were read for one particular turn. */
  attachedToThisTurnLabel: string;
  /** Says a replayed turn came back from storage, and what is missing from it. */
  restoredTurnNote: string;
  /** "What you can do" -- practical guidance above the cited law. */
  guidanceHeading: string;
  guidanceLabel: string;
  guidanceStepsLabel: string;
  seeLawBelow: string;
  contactsHeading: string;
  askALawyerHeading: string;
  /** The destructive control that removes a conversation and its documents. */
  deleteConversationLabel: string;
  /** Heading of the attached-documents section. */
  documentsHeading: string;
  /**
   * The honest paragraph: read only to answer, stored encrypted, deletable,
   * and (for an anonymous visitor) temporary. Never buried, never overstated.
   */
  documentsIntro: string;
  /** Accessible label of the file input itself. */
  attachFileLabel: string;
  /** Visible text of the upload form's submit button (the no-JavaScript path). */
  attachButton: string;
  /** States the limits BEFORE a file is chosen, so a refusal is never a surprise. */
  uploadLimitsNote: (maxMegabytes: number, maxDocuments: number) => string;
  /** Shown instead of the file input once the conversation holds its maximum. */
  uploadFullNote: (maxDocuments: number) => string;
  /**
   * The anonymous-retention sentence, with the one action that changes it.
   * `hours` comes from `documents.ANONYMOUS_UPLOAD_TTL_HOURS`, mirroring
   * `Settings.anonymous_upload_ttl_hours`.
   */
  anonymousUploadNotice: (hours: number) => string;
  /** The expiry sentence where no account exists to change it (a Mode A
   * build beside a backend that expires uploads; final review H3b). */
  expiringUploadNotice: (hours: number) => string;
  signInCta: string;
  /** Shown to a signed-in reader instead of the expiry notice: nothing is deleted on a timer. */
  keptUploadNotice: string;
  /** Progress line while a file is in flight. */
  uploadingStatus: (filename: string) => string;
  /** Accessible name of a document's delete button -- names the file. */
  deleteDocumentLabel: (filename: string) => string;
  /** Visible text of that same button, where the filename is already beside it. */
  deleteDocumentButton: string;
  documentPageCount: (count: number) => string;
  attachedToNextTurnLabel: string;
  /** Heads the region that holds the reader's OWN document content. */
  documentCitationsHeading: string;
  /** The sentence that makes the distinction impossible to miss. */
  documentNotLawNote: string;
  documentPageLabel: (page: number) => string;
  /** Upload refusals the client itself detects, before any byte is sent. */
  uploadTooLargeError: (maxMegabytes: number) => string;
  uploadUnsupportedTypeError: string;
  uploadTooManyDocumentsError: (maxDocuments: number) => string;
  uploadNoFileError: string;
  /** Escalation footer attached to a locally detected upload refusal. */
  uploadFailedFooter: string;
  /**
   * Sign-in and account refusal copy. The keys named in `refusal.py` are
   * pinned verbatim to it by `tests/api/test_auth_refusal_copy.py`; the rest
   * are raised by the Next.js routes alone. `lib/auth/authRefusal.ts` reads
   * these, so no sentence lives in two TS files.
   */
  authLinkSent: string;
  authLinkExpired: string;
  authFailed: string;
  authRateLimited: string;
  authUnavailable: string;
  authMigrationFailed: string;
  accountDeleted: string;
  accountDeleteFailed: string;
  signInRequired: string;
  accountDeleteSignInRequired: string;
  accountEmailConflict: string;
  conversationsSignInRequired: string;
  authInvalidEmail: string;
  authRequestTooLarge: string;
  accountDeleteConfirmationRequired: string;
  accountDeleteTooLarge: string;
  accountDeleteConflict: string;
  /** Sign-in page and form (`SignInForm`, `app/signup/page.tsx`). */
  signInHeading: string;
  signInIntro: string;
  signInEmailLabel: string;
  signInEmailPlaceholder: string;
  signInSubmit: string;
  signInContinueWithoutAccount: string;
  /** Account bar. */
  accountBarLabel: string;
  signedInAs: (email: string) => string;
  signOutButton: string;
  deleteAccountLink: string;
  /** Delete-account page (`app/account/delete/page.tsx`). */
  deleteAccountHeading: string;
  deleteAccountWillErase: string;
  deleteAccountLogKept: string;
  deleteAccountIdentityMayRemain: string;
  deleteAccountInstruction: (word: string) => string;
  deleteAccountSubmit: string;
  deleteAccountCancel: string;
  /** Final review H1a: a kept conversation the lapsed session cannot show. */
  sessionEndedNotice: string;
  /** Final review H2: retrying a failed migration from the page. */
  migrationRetryButton: string;
  migrationRetrying: string;
  migrationSucceeded: string;
  /** Final review H3c: the frontend build and the backend disagree on accounts. */
  misconfiguredBanner: (hours: number) => string;
  // --- Chat layout ----------------------------------------------------------
  /** Polite live-region text when a reply lands; numbered so a second reply
   * is a changed string a screen reader announces again. */
  replyArrivedAnnouncement: (turnNumber: number) => string;
  /** The same announcement when the reply carries a crisis block, so a
   * screen reader user hears that urgent help is in it. */
  replyWithHelpAnnouncement: (turnNumber: number) => string;
  /** Names the always-visible strip of helpline numbers on phones. */
  helplineStripLabel: string;
  /** Mobile header control that opens the helplines and examples sheet. */
  helpButton: string;
  /** Closes that sheet. */
  closeHelpButton: string;
  /** The composer's paperclip. */
  attachDocumentButton: string;
  /** Mobile empty-state control that opens the sheet holding the examples. */
  showExamplesButton: string;
}

/** The `UIStrings` keys whose value is a plain sentence (not a formatter function). */
export type StringKey = {
  [K in keyof UIStrings]: UIStrings[K] extends string ? K : never;
}[keyof UIStrings];

const EN: UIStrings = {
  guidanceHeading: "What you can do",
  guidanceLabel: "Practical guidance, not legal advice.",
  guidanceStepsLabel: "Steps you can take",
  seeLawBelow: "(see What the law says below)",
  contactsHeading: "Who can help",
  askALawyerHeading: "Questions to ask a lawyer",
  tagline: "Free answers about Indian law, with the government source attached.",
  intro:
    "Ask a question about Indian law and get an answer grounded in a government source you can check yourself. This is legal information, not legal advice. No account needed.",
  languageLabel: "Language / भाषा",
  questionLabel: "Your question",
  questionPlaceholder: "e.g. How much notice must my landlord give before eviction?",
  askButton: "Ask",
  askingButton: "Asking…",
  thinkingStatus: "Looking through the law. This can take up to half a minute.",
  genericError: "Something went wrong. Please try again.",
  timeoutError: "The request took too long. Please check your connection and try again.",
  sourcesHeading: "Where this comes from",
  persuasiveSourcesHeading: "From other States' High Courts",
  tribunalSourcesHeading: "Tribunal decisions",
  tribunalSourcesNote:
    "Decisions of specialised tribunals. They do not bind any court, but " +
    "they show how a tribunal has decided similar disputes.",
  tribunalOnlyHeading: "What tribunals have decided",
  tribunalOnlyFramingNote:
    "We could not find a law or court ruling that settles this. Below is how " +
    "specialised tribunals have decided similar disputes. It does not bind " +
    "any court, but it can help you understand and argue your case.",
  sourceTribunalDecision: (tribunal) => `Tribunal decision · ${tribunal}`,
  persuasiveOnlyHeading: "What courts in other States have held",
  persuasiveOnlyFramingNote:
    "We could not find the law that applies where you live. Below is how " +
    "courts in other States have decided similar questions. It does not " +
    "govern your case, but it can help you argue it.",
  persuasiveSourcesNote:
    "These rulings do not apply where you live. They show how courts " +
    "elsewhere in India have decided similar questions, which can still " +
    "help you argue your case.",
  corpusNote: (corpusVersion) =>
    `Based on the ${corpusVersion} snapshot of Indian law. Always check the official source before relying on this.`,
  unanswerableSuffix: "You can still get help from a free legal aid lawyer.",
  quotaRemainingLabel: "Free questions left",
  resetsOnLabel: "Resets on",
  signupCta: "Create a free account for more questions",
  settingsCta: "Open Settings",
  settingsLink: "Settings",
  noScriptNotice:
    "This works best with JavaScript enabled. Without it, your question is kept if the page reloads, but you will need to press Ask again.",
  previousAnswerNotice: "Could not get a new answer. Your previous answer is still shown above.",
  helplineHeading: "Need help right now?",
  helplineNote: "Free to call, day or night, from any phone in India.",
  crisisHeading: "Help is available right now",
  welcomeHeading: "What this is",
  welcomePoints: [
    "Free to use, with no account and no sign-in.",
    "Every answer is built only from law we can cite, and every source is a link you can open yourself.",
    "It is not a lawyer and cannot give legal advice. For that, free legal aid is available on 15100.",
  ],
  coverageNote:
    "It reads Indian statutes and regulations, plus judgments of the Supreme Court and a growing number of High Courts. It does not cover every High Court yet, nor district courts or consumer forums, and it can be out of date, so check the source before you rely on it.",
  examplesHeading: "Not sure how to put it? Try one of these",
  exampleQuestions: [
    "How much notice must my landlord give me before eviction?",
    "My employer has not paid my wages for three months. What are my rights?",
    "What must the police do when they arrest someone?",
  ],
  answerHeading: "What the law says",
  answerFramingNote:
    "This is assembled only from the sources listed below. Anything the law does not say, this will not say.",
  sourceKindStatute: "Act or regulation",
  sourceKindJudgment: "Court judgment",
  sourceKindDocument: "Government document",
  sourceCaseLabel: (caseId) => `Case ${caseId}`,
  sourceDecidedOn: (date) => `Decided ${date}`,
  sourceOpensAt: (host) => `Opens ${host}`,
  sourceUnofficialCopy: "Unofficial copy hosted by Vaquill, not the government's own text. Check the official gazette before relying on it.",
  notLegalAdvice: "This is legal information, not legal advice.",

  threadHeading: "Your conversation",
  yourQuestionLabel: "You asked",
  attachedToThisTurnLabel: "Read for this question",
  restoredTurnNote:
    "Restored after the page reloaded. The sources were not saved with it \u2014 ask again to see them.",
  deleteConversationLabel: "Delete this conversation and the documents in it",
  documentsHeading: "Your documents",
  documentsIntro:
    "A document you attach is read only to help answer your question. It is stored encrypted, it is not shown to anyone else, and you can delete it here at any time.",
  attachFileLabel: "Choose a document (PDF, Word, text, or a photo)",
  attachButton: "Attach document",
  uploadLimitsNote: (maxMegabytes, maxDocuments) =>
    `Up to ${maxDocuments} documents, each no larger than ${maxMegabytes} MB. PDF, Word (.docx), plain text, or a photo or scan of a document.`,
  uploadFullNote: (maxDocuments) =>
    `You have attached the most documents we can read at once (${maxDocuments}). Delete one to attach another.`,
  anonymousUploadNotice: (hours) =>
    `This document will be deleted after ${hours} hours. Sign in to keep it.`,
  expiringUploadNotice: (hours) => `Documents attached here will be deleted after ${hours} hours.`,
  signInCta: "Sign in",
  keptUploadNotice:
    "This document is kept until you delete it. You can delete it at any time.",
  uploadingStatus: (filename) => `Sending ${filename}\u2026`,
  deleteDocumentLabel: (filename) => `Delete ${filename}`,
  deleteDocumentButton: "Delete",
  documentPageCount: (count) => (count === 1 ? "1 page" : `${count} pages`),
  attachedToNextTurnLabel: "These will be read for your next question.",
  documentCitationsHeading: "From your document",
  documentNotLawNote: "This is your own document, not law.",
  documentPageLabel: (page) => `Page ${page}`,
  uploadTooLargeError: (maxMegabytes) =>
    `That file is larger than ${maxMegabytes} MB, so it was not sent. Try a smaller file, or only the pages that matter.`,
  uploadUnsupportedTypeError:
    "We can only read PDF, Word (.docx), plain text, and photos or scans (JPG, PNG).",
  uploadTooManyDocumentsError: (maxDocuments) =>
    `You can attach at most ${maxDocuments} documents to one conversation. Delete one before adding another.`,
  uploadNoFileError: "No file was chosen, so nothing was sent.",
  uploadFailedFooter:
    "Your document was not stored. This is legal information, not legal advice \u2014 free legal aid is available on 15100.",
  authLinkSent: "If that address can receive email, a sign-in link is on its way. Check your inbox.",
  authLinkExpired: "This sign-in link has expired. Please ask for a new link and try again. You can still ask your question without an account.",
  authFailed: "We could not sign you in just now. Please try again in a little while. You can still ask your question without an account.",
  authRateLimited: "Too many sign-in attempts. Please try again in 10 minutes. You can still ask your question without an account.",
  authUnavailable: "Signing in is not available on this service right now. You can still ask your question without an account.",
  authMigrationFailed: "Your earlier conversations are not in your account yet. Try again. If it keeps failing they will be deleted after 24 hours.",
  accountDeleted: "Your account has been deleted. Your conversations, uploaded documents and excerpts have been erased, including any linked to this browser without an account. A record of who accessed each document (the access log) is kept, without any document content.",
  accountDeleteFailed: "Your account was not deleted: something went wrong on our side, and you are still signed in. Please try again in a little while.",
  signInRequired: "We could not confirm your sign-in, so your earlier conversations were not moved to your account. Please sign in again.",
  accountDeleteSignInRequired: "We could not confirm your sign-in, so nothing was deleted. Please sign in again.",
  accountEmailConflict: "This email is already linked to another account, so your earlier conversations were not moved. They will be deleted within 24 hours of when you started them.",
  conversationsSignInRequired: "Sign in to see your conversations. You can still ask your question without an account.",
  authInvalidEmail: "That does not look like an email address. Please check it and try again.",
  authRequestTooLarge: "That request was too large. Please enter just your email address.",
  accountDeleteConfirmationRequired: "Your account was not deleted. To confirm, type the word shown (DELETE) exactly.",
  accountDeleteTooLarge: "That request was too large, so nothing was deleted. Please send only the confirmation word.",
  accountDeleteConflict: "We could not delete this account because its sign-in details conflict with another account. Nothing was deleted, and trying again will not help. Please contact the site operator.",
  signInHeading: "Sign in",
  signInIntro: "Enter your email address and we will send you a sign-in link. No password is needed. You can still ask your question without an account.",
  signInEmailLabel: "Email address",
  signInEmailPlaceholder: "you@example.com",
  signInSubmit: "Send me a sign-in link",
  signInContinueWithoutAccount: "Ask a question without an account",
  accountBarLabel: "Your account",
  signedInAs: (email) => `Signed in as ${email}`,
  signOutButton: "Sign out",
  deleteAccountLink: "Delete my account",
  deleteAccountHeading: "Delete my account",
  deleteAccountWillErase: "If you continue, your conversations, uploaded documents and excerpts will be erased, including any linked to this browser without an account.",
  deleteAccountLogKept: "A record of who accessed each document (the access log) is kept, without any document content.",
  deleteAccountIdentityMayRemain: "Your sign-in identity (your email address at our sign-in provider) may remain. If it does, you can contact the site operator and ask for it to be deleted.",
  deleteAccountInstruction: (word) => `To confirm, type the word ${word} below.`,
  deleteAccountSubmit: "Delete my account permanently",
  deleteAccountCancel: "No, keep my account",
  sessionEndedNotice: "Your session has ended, so this conversation is not shown. Sign in to see it again.",
  migrationRetryButton: "Try again",
  migrationRetrying: "Trying again\u2026",
  migrationSucceeded: "Done. Your earlier conversations are now in your account.",
  misconfiguredBanner: (hours) =>
    `This site is misconfigured: its two halves disagree about whether accounts are switched on. Documents you upload may be deleted after ${hours} hours. If you run this site, rebuild the web service with the same OPENLAW_AUTH_ENABLED value as the API.`,
  replyArrivedAnnouncement: (turnNumber) =>
    `Reply ${turnNumber} has arrived. It is shown above the question box.`,
  replyWithHelpAnnouncement: (turnNumber) =>
    `Reply ${turnNumber} has arrived. It includes urgent help numbers.`,
  helplineStripLabel: "Helpline numbers, free to call",
  helpButton: "Help",
  closeHelpButton: "Close",
  attachDocumentButton: "Attach a document",
  showExamplesButton: "See example questions",
};

const HI: UIStrings = {
  guidanceHeading: "आप क्या कर सकते हैं",
  guidanceLabel: "व्यावहारिक मार्गदर्शन, क़ानूनी सलाह नहीं।",
  guidanceStepsLabel: "आप ये कदम उठा सकते हैं",
  seeLawBelow: "(नीचे 'कानून क्या कहता है' देखें)",
  contactsHeading: "कौन मदद कर सकता है",
  askALawyerHeading: "वकील से पूछने के लिए सवाल",
  tagline: "भारतीय कानून पर मुफ़्त उत्तर, साथ में सरकारी स्रोत।",
  intro:
    "भारतीय कानून से जुड़ा सवाल पूछें और सरकारी स्रोत पर आधारित उत्तर पाएं, जिसे आप खुद जाँच सकते हैं। यह कानूनी जानकारी है, कानूनी सलाह नहीं। किसी खाते की ज़रूरत नहीं।",
  languageLabel: "भाषा / Language",
  questionLabel: "आपका सवाल",
  questionPlaceholder: "जैसे: बेदखली से पहले मकान मालिक को कितना नोटिस देना ज़रूरी है?",
  askButton: "पूछें",
  askingButton: "पूछा जा रहा है…",
  thinkingStatus: "कानून में खोजा जा रहा है। इसमें आधा मिनट तक लग सकता है।",
  genericError: "कुछ गड़बड़ हो गई। कृपया दोबारा प्रयास करें।",
  timeoutError: "अनुरोध में बहुत समय लग गया। कृपया अपना कनेक्शन जाँचें और दोबारा प्रयास करें।",
  sourcesHeading: "यह जानकारी कहाँ से है",
  persuasiveSourcesHeading: "अन्य राज्यों के उच्च न्यायालयों से",
  tribunalSourcesHeading: "न्यायाधिकरण के निर्णय",
  tribunalSourcesNote:
    "विशेष न्यायाधिकरणों के निर्णय। ये किसी न्यायालय पर बाध्यकारी नहीं हैं, लेकिन " +
    "दिखाते हैं कि किसी न्यायाधिकरण ने ऐसे ही विवादों में क्या निर्णय दिया है।",
  tribunalOnlyHeading: "न्यायाधिकरणों ने क्या निर्णय दिया है",
  tribunalOnlyFramingNote:
    "हमें ऐसा क़ानून या न्यायालय का फ़ैसला नहीं मिला जो इस प्रश्न का उत्तर दे। नीचे " +
    "बताया गया है कि विशेष न्यायाधिकरणों ने ऐसे ही विवादों में क्या निर्णय दिया है। " +
    "यह किसी न्यायालय पर बाध्यकारी नहीं है, लेकिन आपका पक्ष समझने और रखने में मदद कर सकता है।",
  sourceTribunalDecision: (tribunal) => `न्यायाधिकरण का निर्णय · ${tribunal}`,
  persuasiveOnlyHeading: "अन्य राज्यों के न्यायालयों ने क्या कहा है",
  persuasiveOnlyFramingNote:
    "हमें वह क़ानून नहीं मिला जो आपके राज्य में लागू होता है। नीचे बताया गया " +
    "है कि अन्य राज्यों के न्यायालयों ने ऐसे ही सवालों पर क्या कहा है। यह " +
    "आपके मामले पर लागू नहीं होता, लेकिन आपका पक्ष रखने में मदद कर सकता है।",
  persuasiveSourcesNote:
    "ये फ़ैसले आपके राज्य में लागू नहीं होते। ये दिखाते हैं कि भारत के " +
    "अन्य न्यायालयों ने ऐसे ही सवालों पर क्या कहा है, जो आपका पक्ष रखने " +
    "में मदद कर सकता है।",
  corpusNote: (corpusVersion) =>
    `यह भारतीय कानून के ${corpusVersion} स्नैपशॉट पर आधारित है। इस पर भरोसा करने से पहले हमेशा आधिकारिक स्रोत जाँचें।`,
  unanswerableSuffix: "आप फिर भी एक निःशुल्क कानूनी सहायता वकील से मदद पा सकते हैं।",
  quotaRemainingLabel: "शेष निःशुल्क सवाल",
  resetsOnLabel: "अगली बार कब मिलेगा",
  signupCta: "अधिक सवालों के लिए मुफ़्त खाता बनाएं",
  settingsCta: "सेटिंग्स खोलें",
  settingsLink: "सेटिंग्स",
  noScriptNotice:
    "यह JavaScript सक्षम होने पर सबसे अच्छा काम करता है। इसके बिना, पेज फिर से लोड होने पर भी आपका सवाल सुरक्षित रहेगा, लेकिन आपको फिर से 'पूछें' दबाना होगा।",
  previousAnswerNotice: "नया उत्तर नहीं मिल सका। आपका पिछला उत्तर अभी भी ऊपर दिखाया गया है।",
  helplineHeading: "अभी मदद चाहिए?",
  helplineNote: "भारत में किसी भी फ़ोन से, दिन हो या रात, कॉल निःशुल्क है।",
  crisisHeading: "मदद अभी उपलब्ध है",
  welcomeHeading: "यह क्या है",
  welcomePoints: [
    "इस्तेमाल पूरी तरह मुफ़्त — न खाता चाहिए, न लॉगिन।",
    "हर उत्तर सिर्फ़ उसी कानून से बनता है जिसका हवाला दिया जा सके, और हर स्रोत एक लिंक है जिसे आप खुद खोल सकते हैं।",
    "यह वकील नहीं है और कानूनी सलाह नहीं दे सकता। उसके लिए 15100 पर निःशुल्क कानूनी सहायता उपलब्ध है।",
  ],
  coverageNote:
    "इसमें भारतीय अधिनियम और नियम शामिल हैं, साथ ही उच्चतम न्यायालय और लगातार बढ़ती संख्या में उच्च न्यायालयों के फैसले। अभी हर उच्च न्यायालय इसमें नहीं है, न ही ज़िला अदालतें और उपभोक्ता फोरम, और जानकारी पुरानी भी हो सकती है — इसलिए भरोसा करने से पहले स्रोत ज़रूर देखें।",
  examplesHeading: "समझ नहीं आ रहा कैसे लिखें? इनमें से कोई चुनें",
  exampleQuestions: [
    "बेदखली से पहले मकान मालिक को मुझे कितना नोटिस देना होता है?",
    "मालिक ने तीन महीने से मेरी मज़दूरी नहीं दी। मेरे क्या अधिकार हैं?",
    "गिरफ़्तारी करते समय पुलिस को क्या-क्या करना ज़रूरी है?",
  ],
  answerHeading: "कानून क्या कहता है",
  answerFramingNote:
    "यह सिर्फ़ नीचे दिए गए स्रोतों से बना है। जो कानून में नहीं लिखा, वह यहाँ भी नहीं लिखा जाएगा।",
  sourceKindStatute: "अधिनियम या नियम",
  sourceKindJudgment: "अदालत का फैसला",
  sourceKindDocument: "सरकारी दस्तावेज़",
  sourceCaseLabel: (caseId) => `मामला ${caseId}`,
  sourceDecidedOn: (date) => `निर्णय की तारीख़ ${date}`,
  sourceOpensAt: (host) => `${host} खुलेगा`,
  sourceUnofficialCopy: "Vaquill द्वारा रखी गई अनौपचारिक प्रति, सरकार का अपना पाठ नहीं। भरोसा करने से पहले आधिकारिक राजपत्र देखें।",
  notLegalAdvice: "यह कानूनी जानकारी है, कानूनी सलाह नहीं।",

  threadHeading: "आपकी बातचीत",
  yourQuestionLabel: "आपने पूछा",
  attachedToThisTurnLabel: "इस सवाल के लिए पढ़ा गया",
  restoredTurnNote:
    "पेज दोबारा लोड होने के बाद वापस लाया गया। इसके साथ स्रोत सुरक्षित नहीं रहते \u2014 उन्हें देखने के लिए सवाल फिर पूछें।",
  deleteConversationLabel: "यह बातचीत और इसमें रखे दस्तावेज़ मिटाएँ",
  documentsHeading: "आपके दस्तावेज़",
  documentsIntro:
    "आप जो दस्तावेज़ जोड़ते हैं, उसे सिर्फ़ आपके सवाल का जवाब देने में मदद के लिए पढ़ा जाता है। वह एन्क्रिप्टेड रूप में रखा जाता है, किसी और को नहीं दिखाया जाता, और आप उसे यहाँ से कभी भी मिटा सकते हैं।",
  attachFileLabel: "दस्तावेज़ चुनें (PDF, Word, टेक्स्ट, या फ़ोटो)",
  attachButton: "दस्तावेज़ जोड़ें",
  uploadLimitsNote: (maxMegabytes, maxDocuments) =>
    `कुल ${maxDocuments} दस्तावेज़ तक, हर एक ${maxMegabytes} MB से बड़ा नहीं। PDF, Word (.docx), सादा टेक्स्ट, या दस्तावेज़ की फ़ोटो या स्कैन।`,
  uploadFullNote: (maxDocuments) =>
    `आपने एक साथ पढ़े जा सकने वाले सबसे ज़्यादा दस्तावेज़ (${maxDocuments}) जोड़ दिए हैं। नया जोड़ने के लिए एक मिटाएँ।`,
  anonymousUploadNotice: (hours) =>
    `यह दस्तावेज़ ${hours} घंटों के बाद मिटा दिया जाएगा। इसे रखना है तो साइन इन करें।`,
  expiringUploadNotice: (hours) => `यहाँ जोड़े गए दस्तावेज़ ${hours} घंटे बाद मिटा दिए जाएँगे।`,
  signInCta: "साइन इन करें",
  keptUploadNotice:
    "यह दस्तावेज़ तब तक रखा जाएगा जब तक आप इसे खुद नहीं हटाते। आप इसे कभी भी हटा सकते हैं।",
  uploadingStatus: (filename) => `${filename} भेजा जा रहा है\u2026`,
  deleteDocumentLabel: (filename) => `${filename} मिटाएँ`,
  deleteDocumentButton: "मिटाएँ",
  documentPageCount: (count) => `${count} पृष्ठ`,
  attachedToNextTurnLabel: "आपके अगले सवाल के लिए इन्हें पढ़ा जाएगा।",
  documentCitationsHeading: "आपके दस्तावेज़ से",
  documentNotLawNote: "यह आपका अपना दस्तावेज़ है, कानून नहीं।",
  documentPageLabel: (page) => `पृष्ठ ${page}`,
  uploadTooLargeError: (maxMegabytes) =>
    `यह फ़ाइल ${maxMegabytes} MB से बड़ी है, इसलिए भेजी नहीं गई। कोई छोटी फ़ाइल आज़माएँ, या सिर्फ़ ज़रूरी पन्ने भेजें।`,
  uploadUnsupportedTypeError:
    "हम PDF, Word (.docx), सादा टेक्स्ट, और फ़ोटो या स्कैन (JPG, PNG) पढ़ सकते हैं।",
  uploadTooManyDocumentsError: (maxDocuments) =>
    `एक बातचीत में ज़्यादा से ज़्यादा ${maxDocuments} दस्तावेज़ जोड़े जा सकते हैं। नया जोड़ने से पहले एक मिटाएँ।`,
  uploadNoFileError: "कोई फ़ाइल नहीं चुनी गई, इसलिए कुछ नहीं भेजा गया।",
  uploadFailedFooter:
    "आपका दस्तावेज़ सुरक्षित नहीं रखा गया। यह कानूनी जानकारी है, कानूनी सलाह नहीं \u2014 मुफ़्त कानूनी सहायता 15100 पर उपलब्ध है।",
  authLinkSent: "अगर इस पते पर ईमेल पहुँच सकता है, तो साइन इन लिंक भेजा जा रहा है। अपना इनबॉक्स देखें।",
  authLinkExpired: "इस साइन इन लिंक की अवधि समाप्त हो गई है। कृपया नया लिंक मँगवाकर दोबारा कोशिश करें। आप बिना खाते के अपना सवाल अब भी पूछ सकते हैं।",
  authFailed: "हम अभी आपको साइन इन नहीं करा सके। कृपया थोड़ी देर बाद फिर कोशिश करें। आप बिना खाते के अपना सवाल अब भी पूछ सकते हैं।",
  authRateLimited: "साइन इन की बहुत ज़्यादा कोशिशें हुईं। कृपया 10 मिनट बाद दोबारा कोशिश करें। आप बिना खाते के अपना सवाल अब भी पूछ सकते हैं।",
  authUnavailable: "इस सेवा पर अभी साइन इन उपलब्ध नहीं है। आप बिना खाते के अपना सवाल अब भी पूछ सकते हैं।",
  authMigrationFailed: "आपकी पहले की बातचीत अभी आपके खाते में नहीं आई है। फिर से कोशिश करें। अगर यह बार-बार विफल हो, तो वह 24 घंटे बाद मिटा दी जाएगी।",
  accountDeleted: "आपका खाता हटा दिया गया है। आपकी बातचीत, अपलोड किए गए दस्तावेज़ और उनके अंश मिटा दिए गए हैं, उनके साथ भी जो बिना खाते के इस ब्राउज़र से जुड़े थे। हर दस्तावेज़ को किसने देखा, इसका रिकॉर्ड (एक्सेस लॉग) बिना किसी दस्तावेज़ सामग्री के रखा गया है।",
  accountDeleteFailed: "आपका खाता नहीं हटाया गया: हमारी ओर से कुछ गड़बड़ हुई, और आप अब भी साइन इन हैं। कृपया थोड़ी देर बाद फिर कोशिश करें।",
  signInRequired: "हम आपके साइन इन की पुष्टि नहीं कर सके, इसलिए आपकी पहले की बातचीत आपके खाते में नहीं ले जाई गई। कृपया फिर से साइन इन करें।",
  accountDeleteSignInRequired: "हम आपके साइन इन की पुष्टि नहीं कर सके, इसलिए कुछ भी नहीं हटाया गया। कृपया फिर से साइन इन करें।",
  accountEmailConflict: "यह ईमेल पहले से किसी दूसरे खाते से जुड़ा है, इसलिए आपकी पहले की बातचीत नहीं ले जाई गई। वह शुरू होने के 24 घंटे के भीतर मिटा दी जाएगी।",
  conversationsSignInRequired: "अपनी बातचीत देखने के लिए साइन इन करें। आप बिना खाते के अपना सवाल अब भी पूछ सकते हैं।",
  authInvalidEmail: "यह ईमेल पता सही नहीं लग रहा। कृपया जांच कर दोबारा कोशिश करें।",
  authRequestTooLarge: "यह अनुरोध बहुत बड़ा था। कृपया केवल अपना ईमेल पता दर्ज करें।",
  accountDeleteConfirmationRequired: "आपका खाता नहीं हटाया गया। पुष्टि के लिए दिखाया गया शब्द (हटाएं) ठीक वैसे ही लिखें।",
  accountDeleteTooLarge: "यह अनुरोध बहुत बड़ा था, इसलिए कुछ भी नहीं हटाया गया। कृपया केवल पुष्टि का शब्द भेजें।",
  accountDeleteConflict: "हम यह खाता नहीं हटा सके क्योंकि इसके साइन इन विवरण किसी दूसरे खाते से टकराते हैं। कुछ भी नहीं हटाया गया, और दोबारा कोशिश करने से मदद नहीं मिलेगी। कृपया साइट संचालक से संपर्क करें।",
  signInHeading: "साइन इन करें",
  signInIntro: "अपना ईमेल पता दर्ज करें और हम आपको साइन इन लिंक भेजेंगे। पासवर्ड की ज़रूरत नहीं है। आप बिना खाते के अपना सवाल अब भी पूछ सकते हैं।",
  signInEmailLabel: "ईमेल पता",
  signInEmailPlaceholder: "aap@example.com",
  signInSubmit: "मुझे साइन इन लिंक भेजें",
  signInContinueWithoutAccount: "बिना खाते के सवाल पूछें",
  accountBarLabel: "आपका खाता",
  signedInAs: (email) => `${email} से साइन इन हैं`,
  signOutButton: "साइन आउट करें",
  deleteAccountLink: "मेरा खाता हटाएं",
  deleteAccountHeading: "मेरा खाता हटाएं",
  deleteAccountWillErase: "अगर आप आगे बढ़ते हैं, तो आपकी बातचीत, अपलोड किए गए दस्तावेज़ और उनके अंश मिटा दिए जाएंगे, उनके साथ भी जो बिना खाते के इस ब्राउज़र से जुड़े थे।",
  deleteAccountLogKept: "हर दस्तावेज़ को किसने देखा, इसका रिकॉर्ड (एक्सेस लॉग) बिना किसी दस्तावेज़ सामग्री के रखा जाएगा।",
  deleteAccountIdentityMayRemain: "आपकी साइन इन पहचान (साइन इन प्रदाता के पास आपका ईमेल पता) बनी रह सकती है। ऐसा हो तो आप साइट संचालक से संपर्क करके उसे मिटाने को कह सकते हैं।",
  deleteAccountInstruction: (word) => `पुष्टि के लिए नीचे शब्द ${word} लिखें।`,
  deleteAccountSubmit: "मेरा खाता हमेशा के लिए हटाएं",
  deleteAccountCancel: "नहीं, मेरा खाता रहने दें",
  sessionEndedNotice: "आपका सत्र समाप्त हो गया है, इसलिए यह बातचीत नहीं दिख रही। इसे फिर से देखने के लिए साइन इन करें।",
  migrationRetryButton: "फिर से कोशिश करें",
  migrationRetrying: "फिर से कोशिश हो रही है\u2026",
  migrationSucceeded: "हो गया। आपकी पहले की बातचीत अब आपके खाते में है।",
  misconfiguredBanner: (hours) =>
    `इस साइट की सेटिंग गलत है: इसके दो हिस्से इस बात पर सहमत नहीं हैं कि खाते चालू हैं या नहीं। आपके अपलोड किए गए दस्तावेज़ ${hours} घंटे बाद मिटाए जा सकते हैं। अगर आप यह साइट चलाते हैं, तो वेब सेवा को API वाले OPENLAW_AUTH_ENABLED मान के साथ फिर से बनाएँ।`,
  replyArrivedAnnouncement: (turnNumber) =>
    `उत्तर ${turnNumber} आ गया है। यह सवाल वाले बॉक्स के ऊपर दिखाया गया है।`,
  replyWithHelpAnnouncement: (turnNumber) =>
    `उत्तर ${turnNumber} आ गया है। इसमें तुरंत मदद के नंबर हैं।`,
  helplineStripLabel: "हेल्पलाइन नंबर, कॉल निःशुल्क",
  helpButton: "मदद",
  closeHelpButton: "बंद करें",
  attachDocumentButton: "दस्तावेज़ जोड़ें",
  showExamplesButton: "उदाहरण सवाल देखें",
};

export function getStrings(language: Language["code"] | string): UIStrings {
  return language === "hi" ? HI : EN;
}
