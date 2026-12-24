// ORBIT Agents API (backend app/routers/agents.py and agents_admin.py).
// Every personal call is about the signed-in user's own agent: no user id is
// ever sent. What the agent may do is decided by the backend on each call.
import { api } from './client'
import { browserTimeZone } from '../lib/emailAccounts'
import type { ChatResponse, ConversationDetail, ConversationSummary } from '../types'

export type AgentPreferences = {
  language?: 'fr' | 'en'
  tone?: 'neutral' | 'formal' | 'friendly'
  answer_length?: 'short' | 'standard' | 'detailed'
}

export type AgentProfile = {
  id: string
  display_name: string
  job_title: string
  work_context: string
  preferences: AgentPreferences
  learning_mode: string
  status: 'active' | 'suspended'
  status_reason: string | null
  created_at: string
  updated_at: string
  owner_name: string
  departments: string[]
  model: string
}

export type SkillRequirements = { tools: string[]; departments_any: string[]; min_confidentiality: string | null }
export type AgentSkill = {
  id: string
  name: string
  description: string
  version: string
  category: string
  sensitivity: string
  requires: SkillRequirements
}
export type UnavailableSkill = AgentSkill & { reason: 'permissions' | 'policy' | 'catalogue' | 'agent_suspended' | string }
export type AgentSkills = { agent_status: string; skills: AgentSkill[]; unavailable: UnavailableSkill[] }

export type MemoryCategory =
  | 'professional_context'
  | 'preferences'
  | 'work_knowledge'
  | 'validated_workflows'
  | 'instructions'
  | 'project_context'
export type AgentMemory = {
  id: string
  category: MemoryCategory
  status: 'proposed' | 'active' | 'rejected'
  origin: 'agent' | 'user'
  reason: string | null
  content: string
  version: number
  created_at: string
  updated_at: string
  decided_at: string | null
  /** On a proposal: active memories that look like the same information. */
  similar?: { id: string; content: string }[]
}
export type MemoryVersion = { version: number; content: string; author: 'agent' | 'user'; created_at: string }

export type MissionStep = { title: string; skill_id: string; description: string }
export type MissionStatus = 'draft' | 'queued' | 'running' | 'completed' | 'failed' | 'cancelled'
export type AgentMission = {
  id: string
  title: string
  request: string
  plan: MissionStep[]
  skills: string[]
  status: MissionStatus
  playbook_id: string | null
  result: string | null
  sources: {
    title: string | null
    document_id: string | null
    page: number | null
    relative_path: string | null
    /** The excerpt number the report cites ([ref]); absent on older missions. */
    ref?: number | null
    /** What the report did with it; absent on older missions (never shown as verified). */
    status?: 'verified' | 'cited_unverified' | 'consulted' | null
  }[]
  error: string | null
  attempts: number
  cancel_requested: boolean
  created_at: string
  approved_at: string | null
  finished_at: string | null
  events: { kind: string; detail: Record<string, unknown>; created_at: string }[] | null
}

export type AgentPlaybook = {
  id: string
  name: string
  description: string
  steps: MissionStep[]
  skills: string[]
  references: { title: string; relative_path?: string | null }[]
  origin: 'agent' | 'user'
  status: 'proposed' | 'validated' | 'archived'
  version: number
  created_at: string
  updated_at: string
}

export type AgentActivity = {
  pending_memories: number
  pending_playbooks: number
  draft_missions: number
  items: { kind: string; label: string; status: string | null; target: string; target_id: string; created_at: string }[]
}

export const getMyAgent = () => api.get<AgentProfile>('/agents/me')
export const updateMyAgent = (changes: Partial<Pick<AgentProfile, 'display_name' | 'job_title' | 'work_context' | 'preferences'>>) =>
  api.put<AgentProfile>('/agents/me', changes)
export const getMySkills = () => api.get<AgentSkills>('/agents/me/skills')

export const listMemories = (status?: AgentMemory['status']) =>
  api.get<AgentMemory[]>(`/agents/me/memories${status ? `?status=${status}` : ''}`)
export const createMemory = (category: MemoryCategory, content: string) =>
  api.post<AgentMemory>('/agents/me/memories', { category, content })
export const approveMemory = (id: string, edit?: { content?: string; category?: MemoryCategory; replaces?: string[] }) =>
  api.post<AgentMemory>(`/agents/me/memories/${encodeURIComponent(id)}/approve`, edit ?? {})
export const rejectMemory = (id: string) => api.post<AgentMemory>(`/agents/me/memories/${encodeURIComponent(id)}/reject`)
export const editMemory = (id: string, edit: { content?: string; category?: MemoryCategory }) =>
  api.patch<AgentMemory>(`/agents/me/memories/${encodeURIComponent(id)}`, edit)
export const deleteMemory = (id: string) => api.delete<void>(`/agents/me/memories/${encodeURIComponent(id)}`)
export const memoryVersions = (id: string) => api.get<MemoryVersion[]>(`/agents/me/memories/${encodeURIComponent(id)}/versions`)

export const listMissions = () => api.get<AgentMission[]>('/agents/me/missions')
export const getMission = (id: string) => api.get<AgentMission>(`/agents/me/missions/${encodeURIComponent(id)}`)
export const approveMission = (id: string) => api.post<AgentMission>(`/agents/me/missions/${encodeURIComponent(id)}/approve`)
export const cancelMission = (id: string) => api.post<AgentMission>(`/agents/me/missions/${encodeURIComponent(id)}/cancel`)
export const saveMissionAsPlaybook = (id: string, name?: string) =>
  api.post<AgentPlaybook>(`/agents/me/missions/${encodeURIComponent(id)}/playbook`, name ? { name } : {})

/** A plan proposed by the agent (a draft): it runs only once approved. The
 * key makes a double click create one mission, not two. */
export function planMission(request: string, idempotencyKey: string, playbookId?: string) {
  return api.post<AgentMission>(
    '/agents/me/missions',
    { request, playbook_id: playbookId ?? null },
    { 'Idempotency-Key': idempotencyKey },
  )
}

export const listPlaybooks = () => api.get<AgentPlaybook[]>('/agents/me/playbooks')
export const validatePlaybook = (id: string, name?: string) =>
  api.post<AgentPlaybook>(`/agents/me/playbooks/${encodeURIComponent(id)}/validate`, name ? { name } : {})
export const archivePlaybook = (id: string) => api.post<AgentPlaybook>(`/agents/me/playbooks/${encodeURIComponent(id)}/archive`)
export const deletePlaybook = (id: string) => api.delete<void>(`/agents/me/playbooks/${encodeURIComponent(id)}`)

export const getActivity = () => api.get<AgentActivity>('/agents/me/activity')

/** The signed-in user's conversations started from Mon Agent (the same
 * owner-only conversation routes as the assistant - no second history). */
export const listAgentConversations = () => api.get<ConversationSummary[]>('/conversations?agent=true')
export const getAgentConversation = (id: string) => api.get<ConversationDetail>(`/conversations/${encodeURIComponent(id)}`)

/** A message to the employee's own agent, through the existing chat engine. */
export function sendAgentMessage(message: string, conversationId?: string) {
  return api.post<ChatResponse>('/chat', {
    message,
    conversation_id: conversationId ?? null,
    agent: true,
    scope_mode: 'recursive',
    timezone: browserTimeZone() ?? null,
  })
}

// --- Director control center ---------------------------------------------------------------------

export type SkillPolicy = { scope: 'global' | 'role' | 'user'; principal: string; skill_id: string; enabled: boolean; reason: string | null; updated_at: string }
export type AdminAgent = { user_id: string; full_name: string; role: string; agent_status: 'active' | 'suspended' | 'not_created'; status_reason: string | null }
export type AgentStats = { profiles: Record<string, number>; missions: Record<string, number>; memories: Record<string, number>; playbooks: Record<string, number> }

export const adminAgentCatalogue = () => api.get<{ skills: AgentSkill[]; policies: SkillPolicy[] }>('/admin/agents/catalogue')
export const adminSetSkillPolicy = (policy: { scope: SkillPolicy['scope']; principal?: string; skill_id: string; enabled: boolean; reason?: string }) =>
  api.put<SkillPolicy>('/admin/agents/policies', policy)
export const adminListAgents = () => api.get<AdminAgent[]>('/admin/agents')
export const adminSetAgentStatus = (userId: string, status: 'active' | 'suspended', reason?: string) =>
  api.post<AdminAgent>(`/admin/agents/${encodeURIComponent(userId)}/status`, { status, reason: reason || null })
export const adminAgentStats = () => api.get<AgentStats>('/admin/agents/stats')

export type AgentAuditEvent = {
  created_at: string
  username: string | null
  role: string | null
  action: string
  decision: string
  reason: string | null
  resource_type: string | null
  target: string | null
  detail: Record<string, unknown>
}
/** Governance events only (restrictions, suspensions, refusals) - never personal content. */
export const adminAgentAudit = () => api.get<AgentAuditEvent[]>('/admin/agents/audit')
