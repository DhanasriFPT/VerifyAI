import { FileText } from 'lucide-react';
import { Fragment, useEffect, useRef } from 'react';
import { Link } from 'react-router-dom';
import { AIBadge, Alert, Badge, Spinner } from '../../design-system';
import { linkClass } from '../../lib/linkStyles';
import type { ChatMessage, ChatMode, Reply } from './api';
import { MessageActions } from './MessageActions';

const heading = 'text-meta font-semibold text-ink-secondary';

/** Plain text only: nothing the assistant returns is ever rendered as HTML. */
function ReplyBody({ reply, onNavigate }: { reply: Reply; onNavigate: () => void }) {
  return (
    <div className="flex flex-col gap-3">
      <p className="whitespace-pre-line text-body text-ink">{reply.answer}</p>
      {reply.facts.length > 0 && (
        <div>
          <p className={heading}>{reply.facts.every((f) => f.source_type === 'KNOWLEDGE') ? 'Approved guides' : 'Recorded data'}</p>
          <ul className="mt-1 list-disc pl-5">
            {reply.facts.map((f, i) => (
              <li key={i} className="text-body text-ink">
                {f.text}
              </li>
            ))}
          </ul>
        </div>
      )}
      {reply.discrepancies && reply.discrepancies.length > 0 && (
        <ul aria-label="Differences" className="flex flex-col gap-2">
          {reply.discrepancies.map((d, i) => (
            <li key={i} className="rounded-md border border-border p-2">
              <p className="text-body font-semibold text-ink">{d.field}</p>
              <dl className="mt-1 grid grid-cols-[auto_1fr] gap-x-3 text-meta text-ink">
                <dt className="text-ink-secondary">Entered</dt>
                <dd className="break-words">{d.entered_value}</dd>
                <dt className="text-ink-secondary">Documents</dt>
                <dd className="break-words">{d.evidence_value}</dd>
              </dl>
              <p className="mt-1 text-meta text-ink">{d.explanation}</p>
              <Badge className="mt-1">Requires manual review</Badge>
            </li>
          ))}
        </ul>
      )}
      {reply.explanations && reply.explanations.length > 0 && (
        <div className="rounded-md border border-ai-border bg-ai-bg p-2">
          <AIBadge label="AI explanation" />
          {reply.explanations.map((e, i) => (
            <p key={i} className="mt-1 text-body text-ink">
              {e.text}
            </p>
          ))}
        </div>
      )}
      {reply.suggested_actions.length > 0 && (
        <div>
          <p className={heading}>Suggested action (you decide)</p>
          <ul className="mt-1 flex flex-col gap-1">
            {reply.suggested_actions.map((a, i) => (
              <li key={i} className="text-body text-ink">
                {a.link ? (
                  <Link to={a.link} className={linkClass} onClick={onNavigate}>
                    {a.label}
                  </Link>
                ) : (
                  <span className="font-semibold">{a.label}</span>
                )}
                <span className="block text-meta text-ink-secondary">{a.reason}</span>
              </li>
            ))}
          </ul>
        </div>
      )}
      {reply.warning && <Alert tone="warning">{reply.warning}</Alert>}
      {reply.citations.length > 0 && (
        <div>
          <p className={heading}>Sources</p>
          <ul className="mt-1 flex flex-wrap gap-2">
            {reply.citations.map((c, i) => (
              <li
                key={i}
                className="inline-flex items-center gap-1 rounded-md border border-border bg-canvas px-2 py-0.5 text-meta text-ink-secondary"
              >
                <FileText aria-hidden="true" width={12} height={12} />
                {c.display_label}
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}

function Bubble({ mode, message, onNavigate }: { mode: ChatMode; message: ChatMessage; onNavigate: () => void }) {
  if (message.sender === 'USER')
    return (
      <div className="ml-8 self-end break-words rounded-lg bg-blue px-3 py-2 text-body text-white">
        <span className="sr-only">You: </span>
        {message.content}
      </div>
    );
  return (
    <div className="mr-4 break-words rounded-lg border border-border bg-card px-3 py-2">
      <span className="sr-only">VerifyAI Assistant: </span>
      {message.reply ? (
        <>
          <ReplyBody reply={message.reply} onNavigate={onNavigate} />
          <MessageActions mode={mode} message={message} reply={message.reply} />
        </>
      ) : (
        <p className="text-body text-ink">{message.content}</p>
      )}
    </div>
  );
}

export function MessageList({
  mode,
  messages,
  pending,
  onNavigate,
}: {
  mode: ChatMode;
  messages: ChatMessage[];
  pending: string | null;
  onNavigate: () => void;
}) {
  const end = useRef<HTMLDivElement>(null);
  useEffect(() => {
    end.current?.scrollIntoView?.({ block: 'end' });
  }, [messages.length, pending]);
  return (
    <div role="log" aria-label="Messages" aria-live="polite" className="flex flex-col gap-3">
      {messages.map((m) => (
        <Fragment key={m.id}>
          <Bubble mode={mode} message={m} onNavigate={onNavigate} />
        </Fragment>
      ))}
      {pending && (
        <>
          <div className="ml-8 self-end break-words rounded-lg bg-blue px-3 py-2 text-body text-white">{pending}</div>
          <div className="flex items-center gap-2 text-meta text-ink-secondary">
            <Spinner size={16} label="" /> Looking up the answer
          </div>
        </>
      )}
      <div ref={end} />
    </div>
  );
}
