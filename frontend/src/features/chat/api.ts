import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { apiFetch } from '../../lib/api';

/** Staff and candidates use separate sessions, so they use separate endpoints. */
export type ChatMode = 'staff' | 'candidate';

export interface CaseContext {
  id: string;
  reference: string;
  candidate_name: string;
}

export interface Citation {
  source_id: string;
  source_type: string;
  display_label: string;
}

export interface Reply {
  answer: string;
  facts: Array<{ text: string; source_id: string; source_type: string }>;
  discrepancies?: Array<{ field: string; entered_value: string; evidence_value: string; explanation: string; requires_human_review: true }>;
  explanations?: Array<{ text: string; source_ids: string[] }>;
  suggested_actions: Array<{ label: string; reason: string; link: string | null; requires_confirmation: true }>;
  citations: Citation[];
  confidence: 'supported' | 'partially_supported' | 'insufficient_evidence';
  warning: string | null;
  generated_by?: 'RULES' | 'AI';
}

export interface ChatMessage {
  id: string;
  sender: 'USER' | 'ASSISTANT';
  type: 'QUESTION' | 'ANSWER' | 'HELP' | 'REFUSAL' | 'NO_EVIDENCE';
  content: string;
  reply: Reply | null;
  created_at: string;
  feedback?: 'UP' | 'DOWN' | null;
}

export type FeedbackReason = 'WRONG' | 'INCOMPLETE' | 'UNCLEAR' | 'OTHER';

export interface Conversation {
  id: string;
  title: string;
  case: CaseContext | null;
  created_at: string;
  updated_at: string;
}

export interface ConversationDetail extends Conversation {
  messages: ChatMessage[];
}

interface MessageResult {
  conversation: Conversation;
  question: ChatMessage;
  answer: ChatMessage;
}

export interface Suggestions {
  prompts: string[];
  case: CaseContext | null;
  disclaimer: string;
  max_chars: number;
}

function chatFetch<T>(mode: ChatMode, path: string, init: { method?: string; body?: unknown; signal?: AbortSignal } = {}) {
  return mode === 'candidate'
    ? apiFetch<T>(`/candidate/chat${path}`, { ...init, csrfCookie: 'verifyai_candidate_csrf' })
    : apiFetch<T>(`/chat${path}`, init);
}

const keys = {
  list: (mode: ChatMode) => ['chat', mode, 'conversations'] as const,
  one: (mode: ChatMode, id: string) => ['chat', mode, 'conversation', id] as const,
};

export function useSuggestions(mode: ChatMode, caseId: string | null, enabled: boolean) {
  return useQuery({
    queryKey: ['chat', mode, 'suggestions', caseId],
    queryFn: ({ signal }) => chatFetch<Suggestions>(mode, `/suggestions${caseId ? `?case_id=${caseId}` : ''}`, { signal }),
    enabled,
  });
}

export function useConversations(mode: ChatMode, enabled: boolean) {
  return useQuery({
    queryKey: keys.list(mode),
    queryFn: ({ signal }) => chatFetch<Conversation[]>(mode, '/conversations', { signal }),
    enabled,
  });
}

export function useConversation(mode: ChatMode, id: string | null, enabled: boolean) {
  return useQuery({
    queryKey: keys.one(mode, id ?? ''),
    queryFn: ({ signal }) => chatFetch<ConversationDetail>(mode, `/conversations/${id}`, { signal }),
    enabled: enabled && !!id,
    // A conversation that was just started or answered is already complete here.
    staleTime: 30_000,
  });
}

/** Sends a question; starts a conversation first when there is none. */
export function useSend(mode: ChatMode, onStarted: (id: string) => void) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (v: { conversationId: string | null; caseId: string | null; content: string; signal: AbortSignal }) => {
      let id = v.conversationId;
      if (!id) {
        const body = mode === 'candidate' ? {} : { case_id: v.caseId };
        const created = await chatFetch<ConversationDetail>(mode, '/conversations', { method: 'POST', body, signal: v.signal });
        id = created.id;
        qc.setQueryData(keys.one(mode, id), created);
        onStarted(id);
      }
      return chatFetch<MessageResult>(mode, `/conversations/${id}/messages`, { method: 'POST', body: { content: v.content }, signal: v.signal });
    },
    onSuccess: async ({ conversation, question, answer }) => {
      onStarted(conversation.id); // another case gets its own conversation
      // A reload that started earlier must not overwrite the new answer.
      await qc.cancelQueries({ queryKey: keys.one(mode, conversation.id) });
      qc.setQueryData<ConversationDetail>(keys.one(mode, conversation.id), (old) => ({
        ...conversation,
        messages: [...(old?.messages ?? []).filter((m) => m.id !== question.id && m.id !== answer.id), question, answer],
      }));
    },
    // After Stop or an error the server may still have stored an answer: read it again.
    onError: () => void qc.invalidateQueries({ queryKey: ['chat', mode, 'conversation'] }),
    onSettled: () => void qc.invalidateQueries({ queryKey: keys.list(mode) }),
  });
}

export function useFeedback(mode: ChatMode) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ messageId, ...body }: { messageId: string; rating: 'UP' | 'DOWN'; reason: FeedbackReason | null; comment: string | null }) =>
      chatFetch<undefined>(mode, `/messages/${messageId}/feedback`, { method: 'POST', body }),
    onSuccess: (_, v) =>
      qc.setQueriesData<ConversationDetail>({ queryKey: ['chat', mode, 'conversation'] }, (old) =>
        old ? { ...old, messages: old.messages.map((m) => (m.id === v.messageId ? { ...m, feedback: v.rating } : m)) } : old,
      ),
  });
}

export function useArchive(mode: ChatMode) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: string) => chatFetch<undefined>(mode, `/conversations/${id}`, { method: 'PATCH', body: { status: 'ARCHIVED' } }),
    onSuccess: (_, id) => {
      qc.removeQueries({ queryKey: keys.one(mode, id) });
      void qc.invalidateQueries({ queryKey: keys.list(mode) });
    },
  });
}
