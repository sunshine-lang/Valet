export interface ChatMessage {
  id: string
  role: 'user' | 'assistant' | 'tool'
  content: string
  tool_calls?: string | null
  tool_call_id?: string | null
  created_at?: string
}

export interface ChatSession {
  id: string
  title: string
  created_at: string
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(`/api${path}`, {
    ...init,
    headers: { 'Content-Type': 'application/json', ...init?.headers },
  })
  if (!response.ok) {
    throw new Error(`请求失败 ${response.status}`)
  }
  if (response.status === 204) return undefined as T
  return response.json() as Promise<T>
}

export const api = {
  listSessions: () => request<ChatSession[]>('/sessions'),
  createSession: () =>
    request<ChatSession>('/sessions', { method: 'POST' }),
  getSession: (id: string) =>
    request<{ id: string; title: string; messages: ChatMessage[] }>(`/sessions/${id}`),
  deleteSession: (id: string) =>
    request<void>(`/sessions/${id}`, { method: 'DELETE' }),
  sendMessage: (id: string, content: string) =>
    request<{ messages: ChatMessage[] }>(`/sessions/${id}/messages`, {
      method: 'POST',
      body: JSON.stringify({ content }),
    }),
}
