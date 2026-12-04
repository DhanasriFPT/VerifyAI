import { Archive } from 'lucide-react';
import { Alert, EmptyState, ErrorState, LoadingState } from '../../design-system';
import { formatDateTime } from '../../lib/format';
import { problemMessage } from '../../lib/problems';
import { useArchive, useConversations, type ChatMode } from './api';

export function ConversationList({
  mode,
  onOpen,
  onArchived,
}: {
  mode: ChatMode;
  onOpen: (id: string) => void;
  onArchived: (id: string) => void;
}) {
  const list = useConversations(mode, true);
  const archive = useArchive(mode);
  if (list.isPending) return <LoadingState compact label="Loading conversations" />;
  if (list.isError) return <ErrorState description={problemMessage(list.error)} onRetry={() => void list.refetch()} />;
  if (list.data.length === 0) return <EmptyState title="No conversations yet" description="Your conversations appear here." />;
  return (
    <>
      {archive.isError && <Alert tone="error">{problemMessage(archive.error)}</Alert>}
      <ul aria-label="Conversations" className="flex flex-col gap-2">
        {list.data.map((c) => (
          <li key={c.id} className="flex items-center gap-2 rounded-md border border-border">
            <button type="button" onClick={() => onOpen(c.id)} className="focus-ring min-w-0 flex-1 rounded-md px-3 py-2 text-left hover:bg-canvas">
              <span className="block truncate text-body text-ink">{c.title}</span>
              <span className="block text-meta text-ink-secondary">
                {c.case ? `${c.case.reference} · ` : ''}
                {formatDateTime(c.updated_at)}
              </span>
            </button>
            <button
              type="button"
              aria-label={`Archive conversation: ${c.title}`}
              disabled={archive.isPending}
              onClick={() => archive.mutate(c.id, { onSuccess: () => onArchived(c.id) })}
              className="focus-ring rounded-md p-2 text-ink-secondary hover:bg-canvas hover:text-ink"
            >
              <Archive aria-hidden="true" width={16} height={16} />
            </button>
          </li>
        ))}
      </ul>
    </>
  );
}
