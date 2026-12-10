import { AUTH_ENABLED } from './authMode'
import { getFallbackHelplineSet } from './fallbackHelplines'
import { getStrings } from './strings'
import type {
  ConversationDocumentCardData,
  DocumentSummaryData,
  RefusalData,
} from './types'

/**
 * The client-side model of a document the reader has attached.
 *
 * **Everything here is about the reader's own paperwork, never about the
 * law.** The two are kept apart by type all the way down: nothing in this
 * module produces a `SourceCard`, and `DocumentCitationCard` has no
 * `source_url` to give one.
 *
 * The limits below mirror `openlaw.config.Settings`' defaults. The server is
 * and remains the enforcer -- a client limit can be bypassed by anyone with a
 * developer console, and `openlaw.api.artifacts` re-checks every one of them.
 * They exist here for two honest reasons: so the interface can STATE the
 * limit before a file is chosen (a refusal a person could have predicted is
 * not a failure), and so an obviously doomed upload costs nothing on a 2G
 * connection. `lib/__tests__/documents.test.ts` pins the values against the
 * Python source.
 */
export const MAX_UPLOAD_BYTES = 10_485_760

/** Mode A's cap: mirrors `openlaw.config.MODE_A_MAX_DOCUMENTS_PER_CONVERSATION`
 * (what `Settings.effective_max_documents_per_conversation` raises Mode A to:
 * the operator analysing their own case file). */
export const MODE_A_MAX_DOCUMENTS_PER_CONVERSATION = 25

/** Mode B's cap: mirrors `Settings.max_documents_per_conversation`. */
export const MODE_B_MAX_DOCUMENTS_PER_CONVERSATION = 3

/**
 * The cap this build states and enforces locally, following the mode exactly
 * as the backend's effective value does (final review H4). A single Mode B
 * number here hid the upload control at three documents in Mode A, where the
 * backend accepts 25.
 */
export const MAX_DOCUMENTS_PER_CONVERSATION = AUTH_ENABLED
  ? MODE_B_MAX_DOCUMENTS_PER_CONVERSATION
  : MODE_A_MAX_DOCUMENTS_PER_CONVERSATION

/** Mirrors `Settings.anonymous_upload_ttl_hours`. */
export const ANONYMOUS_UPLOAD_TTL_HOURS = 24

/** Mirrors `openlaw.documents.ALLOWED_CONTENT_TYPES`, in declaration order.
 * Images are included since the backend reads a scan or photograph by
 * showing its pages to the model: a notice photographed on a phone is how a
 * great deal of Indian legal paperwork actually reaches anybody. */
export const ALLOWED_UPLOAD_TYPES = [
  'application/pdf',
  'text/plain',
  'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
  'image/jpeg',
  'image/png',
] as const

/** `accept` attribute for the file input -- extensions, because Android
 * file pickers honour those far more reliably than MIME types. `.jpg` and
 * `.jpeg` are both listed because pickers match the literal suffix. */
export const ALLOWED_UPLOAD_EXTENSIONS = '.pdf,.txt,.docx,.jpg,.jpeg,.png'

const BYTES_PER_MEGABYTE = 1_048_576

/** The size cap as the whole number of megabytes the copy quotes. */
export const MAX_UPLOAD_MEGABYTES = Math.floor(MAX_UPLOAD_BYTES / BYTES_PER_MEGABYTE)

/** Where an anonymous reader goes to keep their upload. `null` in Mode A,
 * where there are no accounts and so nothing to link to. */
export const SIGN_IN_PATH: string | null = AUTH_ENABLED ? '/signup' : null

/**
 * What the reader may be told about how long an upload lives.
 *
 * - `none`: Mode A, and no document carries an expiry. No notice.
 * - `expires`: Mode B anonymous, or ANY mode once a document carries an
 *   expiry (ground truth wins; final review H3b).
 * - `kept`: Mode B, signed in. Kept until the owner deletes it.
 *
 * Three states, three names: two booleans here is how the wrong pair gets
 * rendered together.
 */
export type Retention = 'none' | 'expires' | 'kept'

/** One attached document, as the interface needs it. */
export interface AttachedDocument {
  id: string
  filename: string
  pageCount: number
  /** The server's own retention sentence, rendered verbatim -- see
   * `DocumentSummaryData`. */
  retentionNotice: string
  expiresAt: string | null
}

/** Project an upload response onto the interface's own shape. */
export function attachedFromSummary(summary: DocumentSummaryData): AttachedDocument {
  return {
    id: summary.id,
    filename: summary.filename,
    pageCount: summary.page_count,
    retentionNotice: summary.retention_notice,
    expiresAt: summary.expires_at,
  }
}

/**
 * Project a RESTORED document onto the same interface shape.
 *
 * Separate from `attachedFromSummary` because the two server shapes are
 * genuinely different types (`DocumentSummary` carries `conversation_id` and
 * `quota_remaining`; a restored card carries neither), and collapsing them
 * into one loose shape is how a field quietly goes missing. The RESULT is
 * identical, which is the point: a document restored after a reload is
 * indistinguishable on screen from one just uploaded, and carries the same
 * delete control.
 */
export function attachedFromConversationCard(
  card: ConversationDocumentCardData,
): AttachedDocument {
  return {
    id: card.id,
    filename: card.filename,
    pageCount: card.page_count,
    retentionNotice: card.retention_notice,
    expiresAt: card.expires_at,
  }
}

/** Return a new list with `document` appended. Never mutates `documents`. */
export function withDocument(
  documents: readonly AttachedDocument[],
  document: AttachedDocument,
): AttachedDocument[] {
  return [...documents, document]
}

/** Return a new list without `documentId`. Never mutates `documents`. */
export function withoutDocument(
  documents: readonly AttachedDocument[],
  documentId: string,
): AttachedDocument[] {
  return documents.filter((document) => document.id !== documentId)
}

/** The upload failures this client can see for itself, before any request. */
export type LocalUploadProblem =
  | 'no_file'
  | 'too_large'
  | 'unsupported_type'
  | 'too_many_documents'

/**
 * Return the reason `file` cannot be uploaded, or `null` when it can.
 *
 * Checked in the order the server checks (`openlaw.api.artifacts`'s module
 * docstring) so the message a person gets locally is the one they would have
 * got from the server.
 */
export function localUploadProblem(
  file: File | null,
  heldDocumentCount: number,
): LocalUploadProblem | null {
  if (file === null) return 'no_file'
  if (!ALLOWED_UPLOAD_TYPES.includes(file.type as (typeof ALLOWED_UPLOAD_TYPES)[number])) {
    return 'unsupported_type'
  }
  if (file.size > MAX_UPLOAD_BYTES) return 'too_large'
  if (heldDocumentCount >= MAX_DOCUMENTS_PER_CONVERSATION) return 'too_many_documents'
  return null
}

function problemDetail(problem: LocalUploadProblem, language: string): string {
  const strings = getStrings(language)
  if (problem === 'too_large') return strings.uploadTooLargeError(MAX_UPLOAD_MEGABYTES)
  if (problem === 'unsupported_type') return strings.uploadUnsupportedTypeError
  if (problem === 'too_many_documents') {
    return strings.uploadTooManyDocumentsError(MAX_DOCUMENTS_PER_CONVERSATION)
  }
  return strings.uploadNoFileError
}

/**
 * Turn a locally detected upload problem into the same help-carrying refusal
 * shape the server sends.
 *
 * Requirement 6 says every refusal state keeps delivering help, and a failure
 * the client caught is still somebody's last screen -- the person who just
 * tried to attach a photograph of an eviction notice has not been helped by a
 * red sentence alone. The numbers come from `lib/fallbackHelplines.ts`, the
 * same static set used when the server is unreachable.
 *
 * `crisis_response` is deliberately `null`: a file that was too big is not an
 * emergency, and claiming otherwise would be the "when in doubt, shout" error
 * in the wrong direction. The helplines are present to be found; nothing
 * pretends to know the reader is in danger.
 */
export function uploadRefusal(problem: LocalUploadProblem, language: string): RefusalData {
  return {
    detail: problemDetail(problem, language),
    escalation_footer: getStrings(language).uploadFailedFooter,
    crisis_response: null,
    helplines: getFallbackHelplineSet(language).helplines,
  }
}
