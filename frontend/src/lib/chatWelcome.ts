// Texts of the empty chat screen (components/ChatWelcome.tsx): a title, one
// sentence, the input placeholder, and conversation starters.
export const WELCOME_TITLE = "Posez une question à l'assistant"
export const WELCOME_TEXT = 'Interrogez vos documents et vos données pour obtenir des réponses sourcées.'
export const CHAT_INPUT_PLACEHOLDER = 'Écrivez votre question…'

export interface Starter {
  label: string
  /** The beginning of a question, completed by the user before sending. */
  prompt: string
}

/** Ways to start a question, by what the user's role can do. Deliberately
 * generic: a starter never names a document, a client or a figure (those
 * may not exist, or not be visible, for this user). */
export function conversationStarters(allowedTools: string[]): Starter[] {
  const tools = new Set(allowedTools)
  const starters: Starter[] = []
  if (tools.has('search_documents')) {
    starters.push({ label: 'Rechercher dans mes documents', prompt: 'Trouve dans mes documents les passages qui parlent de' })
  }
  if (tools.has('get_document')) {
    starters.push({ label: 'Résumer un document', prompt: 'Résume le document' })
  }
  if (tools.has('search_database')) {
    starters.push({ label: 'Analyser une donnée', prompt: "Montre-moi l'évolution de" })
  }
  starters.push({ label: 'Information récente', prompt: 'Quelle est la dernière version officielle de la norme' })
  starters.push({ label: 'Question technique', prompt: 'Explique la différence entre' })
  return starters.slice(0, 4)
}
