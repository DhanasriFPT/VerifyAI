import { Copy, ThumbsDown, ThumbsUp } from 'lucide-react';
import { useState } from 'react';
import { Alert, Button, RadioGroup, Textarea } from '../../design-system';
import { problemMessage } from '../../lib/problems';
import { answerText } from './answerText';
import { useFeedback, type ChatMessage, type ChatMode, type FeedbackReason, type Reply } from './api';

const REASONS: Array<{ value: FeedbackReason; label: string }> = [
  { value: 'WRONG', label: 'It is wrong' },
  { value: 'INCOMPLETE', label: 'Something is missing' },
  { value: 'UNCLEAR', label: 'It is hard to understand' },
  { value: 'OTHER', label: 'Something else' },
];

const iconButton = 'focus-ring rounded-md p-2 text-ink-secondary hover:bg-canvas hover:text-ink disabled:cursor-not-allowed disabled:opacity-60';

export function MessageActions({ mode, message, reply }: { mode: ChatMode; message: ChatMessage; reply: Reply }) {
  const [copied, setCopied] = useState('');
  const feedback = useFeedback(mode);
  const [asking, setAsking] = useState(false);
  const [reason, setReason] = useState<FeedbackReason | ''>('');
  const [comment, setComment] = useState('');
  const given = message.feedback;

  const copy = async () => {
    try {
      await navigator.clipboard.writeText(answerText(reply));
      setCopied('Copied.');
    } catch {
      setCopied('Could not be copied.');
    }
  };
  const send = (rating: 'UP' | 'DOWN') =>
    feedback.mutate(
      { messageId: message.id, rating, reason: rating === 'DOWN' && reason ? reason : null, comment: rating === 'DOWN' ? comment.trim() || null : null },
      { onSuccess: () => setAsking(false) },
    );

  return (
    <div className="mt-2 border-t border-border pt-1">
      <div className="flex items-center gap-1">
        <button type="button" aria-label="Copy answer" onClick={() => void copy()} className={iconButton}>
          <Copy aria-hidden="true" width={16} height={16} />
        </button>
        <button type="button" aria-label="Helpful" aria-pressed={given === 'UP'} disabled={!!given || feedback.isPending} onClick={() => send('UP')} className={iconButton}>
          <ThumbsUp aria-hidden="true" width={16} height={16} />
        </button>
        <button
          type="button"
          aria-label="Not helpful"
          aria-pressed={given === 'DOWN'}
          aria-expanded={asking}
          disabled={!!given || feedback.isPending}
          onClick={() => setAsking((a) => !a)}
          className={iconButton}
        >
          <ThumbsDown aria-hidden="true" width={16} height={16} />
        </button>
        <span role="status" className="text-meta text-ink-secondary">
          {copied}
        </span>
        {given && <span className="text-meta text-ink-secondary">Thank you for your feedback.</span>}
      </div>
      {asking && !given && (
        <form
          aria-label="Feedback"
          className="mt-2 flex flex-col gap-3"
          onSubmit={(e) => {
            e.preventDefault();
            send('DOWN');
          }}
        >
          <RadioGroup
            legend="What is the problem? (optional)"
            name={`reason-${message.id}`}
            options={REASONS}
            value={reason}
            onChange={(v) => setReason(v as FeedbackReason)}
          />
          <Textarea
            label="Comment (optional)"
            hint="Do not write personal data or passwords."
            rows={2}
            maxLength={500}
            value={comment}
            onChange={(e) => setComment(e.target.value)}
          />
          <div>
            <Button type="submit" variant="secondary" loading={feedback.isPending}>
              Send feedback
            </Button>
          </div>
        </form>
      )}
      {feedback.isError && <Alert tone="error">{problemMessage(feedback.error)}</Alert>}
    </div>
  );
}
