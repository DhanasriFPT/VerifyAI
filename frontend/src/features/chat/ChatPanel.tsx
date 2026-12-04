import { History, Plus, Sparkles } from 'lucide-react';
import { useRef, useState } from 'react';
import { Alert, Button, Drawer, ErrorState, LoadingState } from '../../design-system';
import { ApiError } from '../../lib/api';
import { problemMessage } from '../../lib/problems';
import { useConversation, useSend, useSuggestions, type ChatMode } from './api';
import { ChatInput } from './ChatInput';
import { ContextIndicator } from './ContextIndicator';
import { ConversationList } from './ConversationList';
import { MessageList } from './MessageList';

const DISCLAIMER = 'AI-assisted preliminary help. It can be incomplete. People make every decision about a case.';

function sendError(error: unknown): string {
  if (error instanceof ApiError && error.status === 429) return 'Too many questions. Wait a few minutes and try again.';
  return problemMessage(error, 'The assistant could not answer. Please try again.');
}

const isAbort = (error: unknown) => error instanceof Error && error.name === 'AbortError';

/** The assistant's drawer. `pageCaseId` is the case on screen; the server decides about access. */
export function ChatPanel({
  mode,
  pageCaseId,
  open,
  onOpenChange: setOpen,
}: {
  mode: ChatMode;
  pageCaseId: string | null;
  open: boolean;
  onOpenChange: (open: boolean) => void;
}) {
  const [view, setView] = useState<'chat' | 'history'>('chat');
  const [conversationId, setConversationId] = useState<string | null>(null);
  const [removedCase, setRemovedCase] = useState<string | null>(null);
  const abort = useRef<AbortController | null>(null);

  const caseId = pageCaseId !== removedCase ? pageCaseId : null;
  const conversation = useConversation(mode, conversationId, open);
  const current = conversationId ? conversation.data : undefined;
  // Suggestions follow the case of the open conversation, or else the case on screen.
  const suggestions = useSuggestions(mode, conversationId ? (current?.case?.id ?? null) : caseId, open);
  const send = useSend(mode, setConversationId);
  const context = conversationId ? (current?.case ?? null) : (suggestions.data?.case ?? null);

  const startNew = (removed: string | null = null) => {
    abort.current?.abort();
    send.reset();
    setRemovedCase(removed);
    setConversationId(null);
    setView('chat');
  };
  const ask = (content: string) => {
    abort.current = new AbortController();
    send.mutate({ conversationId, caseId: context?.id ?? null, content, signal: abort.current.signal });
  };
  const close = () => setOpen(false);

  const pending = send.isPending ? send.variables.content : null;
  const messages = current?.messages ?? [];
  const otherCase = mode === 'staff' && conversationId && pageCaseId && current && current.case?.id !== pageCaseId;

  return (
      <Drawer
        open={open}
        onOpenChange={setOpen}
        title="VerifyAI Assistant"
        description={DISCLAIMER}
        scrollBody
        footer={
          view === 'chat' ? (
            <ChatInput
              busy={send.isPending}
              maxChars={suggestions.data?.max_chars ?? 1000}
              onSend={ask}
              onStop={() => abort.current?.abort()}
            />
          ) : undefined
        }
      >
        <div className="flex flex-col gap-4">
          <div className="flex flex-wrap gap-2">
            <Button variant="secondary" onClick={() => startNew()}>
              <Plus aria-hidden="true" width={16} height={16} />
              New conversation
            </Button>
            <Button variant="ghost" aria-pressed={view === 'history'} onClick={() => setView(view === 'history' ? 'chat' : 'history')}>
              <History aria-hidden="true" width={16} height={16} />
              History
            </Button>
          </div>

          {view === 'history' ? (
            <ConversationList
              mode={mode}
              onOpen={(id) => {
                send.reset();
                setConversationId(id);
                setView('chat');
              }}
              onArchived={(id) => {
                if (id === conversationId) setConversationId(null);
              }}
            />
          ) : (
            <>
              <ContextIndicator context={context} onRemove={mode === 'staff' ? () => startNew(context?.id ?? null) : undefined} />
              {otherCase && (
                <Alert tone="info">
                  The page shows another case.{' '}
                  <button type="button" className="focus-ring font-semibold underline" onClick={() => startNew()}>
                    Ask about the case on this page
                  </button>
                </Alert>
              )}
              {conversationId && conversation.isPending && <LoadingState compact label="Loading conversation" />}
              {conversationId && conversation.isError && (
                <ErrorState description={problemMessage(conversation.error)} onRetry={() => void conversation.refetch()} />
              )}
              <MessageList mode={mode} messages={messages} pending={pending} onNavigate={close} />
              {send.isError && !isAbort(send.error) && (
                <Alert tone="error">
                  <p>{sendError(send.error)}</p>
                  <Button variant="secondary" className="mt-2" onClick={() => ask(send.variables.content)}>
                    Try again
                  </Button>
                </Alert>
              )}
              {suggestions.isError && <Alert tone="error">{problemMessage(suggestions.error)}</Alert>}
              {suggestions.data && (
                <div role="group" aria-label="Suggested questions" className="flex flex-wrap gap-2">
                  {suggestions.data.prompts.map((p) => (
                    <Button key={p} variant="secondary" className="h-auto py-1.5 text-meta" disabled={send.isPending} onClick={() => ask(p)}>
                      <Sparkles aria-hidden="true" width={14} height={14} />
                      {p}
                    </Button>
                  ))}
                </div>
              )}
            </>
          )}
        </div>
      </Drawer>
  );
}
