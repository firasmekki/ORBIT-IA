import { useAuth } from '../context/AuthContext'
import { WELCOME_TEXT, WELCOME_TITLE, conversationStarters } from '../lib/chatWelcome'
import { IconSparkle } from './Icons'

// What an empty conversation shows: the action, and a few ways to start a
// question. A starter only fills the composer - the user completes it and
// sends it; none names a document or a figure that may not exist for their
// role. The role, the workspace and the access rules still apply -
// enforced by the backend on every request.
export function ChatWelcome({ onPick }: { onPick: (text: string) => void }) {
  const { user } = useAuth()
  const starters = conversationStarters(user?.allowed_tools ?? [])
  return (
    <div className="chat-empty">
      <div className="chat-empty-mark" aria-hidden="true">
        <IconSparkle size={22} />
      </div>
      <h3>{WELCOME_TITLE}</h3>
      <p>{WELCOME_TEXT}</p>
      <div className="starter-grid" role="list">
        {starters.map((starter) => (
          <button key={starter.label} type="button" role="listitem" className="starter" onClick={() => onPick(starter.prompt)}>
            <span className="starter-label">{starter.label}</span>
            <span className="starter-prompt">{starter.prompt}…</span>
          </button>
        ))}
      </div>
    </div>
  )
}
