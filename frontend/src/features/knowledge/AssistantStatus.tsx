import { useQuery } from '@tanstack/react-query';
import { Card, DetailList, ErrorState, LoadingState } from '../../design-system';
import { apiFetch } from '../../lib/api';
import { problemMessage } from '../../lib/problems';

type State = 'ok' | 'off' | 'unavailable' | 'empty' | 'not_used';

interface Health {
  application: State;
  database: State;
  ai_provider: State;
  ai_model: string | null;
  embedding_provider: State;
  vector_retrieval: State;
  knowledge_index: State;
  approved_guides: number;
  max_messages: number;
  window_seconds: number;
  message_max_chars: number;
}

interface Metrics {
  days: number;
  conversations: number;
  questions: number;
  answered: number;
  refused: number;
  insufficient_evidence: number;
  failed: number;
  average_latency_ms: number | null;
  guide_questions: number;
  guide_answers: number;
  access_denied: number;
  provider_errors: number;
  feedback_up: number;
  feedback_down: number;
}

const LABEL: Record<State, string> = {
  ok: 'Working',
  off: 'Switched off',
  unavailable: 'Not available',
  empty: 'No approved guides',
  not_used: 'Not used',
};

/** Health and usage numbers only: no names, questions or cases. */
export function AssistantStatus() {
  const health = useQuery({ queryKey: ['chat', 'health'], queryFn: ({ signal }) => apiFetch<Health>('/chat/health', { signal }) });
  const metrics = useQuery({ queryKey: ['chat', 'metrics'], queryFn: ({ signal }) => apiFetch<Metrics>('/chat/metrics', { signal }) });
  const error = health.error ?? metrics.error;
  if (error)
    return (
      <ErrorState
        description={problemMessage(error)}
        onRetry={() => {
          void health.refetch();
          void metrics.refetch();
        }}
      />
    );
  if (!health.data || !metrics.data) return <LoadingState compact label="Loading assistant status" />;
  const h = health.data;
  const m = metrics.data;
  return (
    <div className="grid gap-4 lg:grid-cols-2">
      <Card title="Assistant status">
        <DetailList
          items={[
            ['Assistant', LABEL[h.application]],
            ['Database', LABEL[h.database]],
            ['AI model', h.ai_model ? `${LABEL[h.ai_provider]} (${h.ai_model})` : LABEL[h.ai_provider]],
            ['Guides', h.knowledge_index === 'ok' ? `${h.approved_guides} approved` : LABEL[h.knowledge_index]],
            ['Embeddings', LABEL[h.embedding_provider]],
            ['Vector search', LABEL[h.vector_retrieval]],
            ['Limit per person', `${h.max_messages} questions in ${Math.round(h.window_seconds / 60)} min`],
            ['Longest question', `${h.message_max_chars} characters`],
          ]}
        />
      </Card>
      <Card title={`Last ${m.days} days`}>
        <DetailList
          items={[
            ['Conversations', String(m.conversations)],
            ['Questions', String(m.questions)],
            ['Answered', String(m.answered)],
            ['Not enough evidence', String(m.insufficient_evidence)],
            ['Refused', String(m.refused)],
            ['Failed', String(m.failed)],
            ['Guide questions answered', `${m.guide_answers} of ${m.guide_questions}`],
            ['Average answer time', m.average_latency_ms === null ? 'No data' : `${m.average_latency_ms} ms`],
            ['Access denied', String(m.access_denied)],
            ['AI model errors', String(m.provider_errors)],
            ['Feedback', `${m.feedback_up} helpful, ${m.feedback_down} not helpful`],
          ]}
        />
      </Card>
    </div>
  );
}
