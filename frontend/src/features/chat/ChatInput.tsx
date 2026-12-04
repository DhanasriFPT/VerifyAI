import { Send, Square } from 'lucide-react';
import { useState } from 'react';
import { Button, Textarea } from '../../design-system';

export function ChatInput({
  busy,
  maxChars,
  onSend,
  onStop,
}: {
  busy: boolean;
  maxChars: number;
  onSend: (text: string) => void;
  onStop: () => void;
}) {
  const [text, setText] = useState('');
  const submit = () => {
    const value = text.trim();
    if (busy || value.length < 2) return;
    onSend(value);
    setText('');
  };
  return (
    <form
      className="flex w-full flex-col gap-2"
      onSubmit={(e) => {
        e.preventDefault();
        submit();
      }}
    >
      <Textarea
        label="Your question"
        hint="Enter sends. Shift and Enter adds a line."
        rows={2}
        maxLength={maxChars}
        value={text}
        onChange={(e) => setText(e.target.value)}
        onKeyDown={(e) => {
          if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) {
            e.preventDefault();
            submit();
          }
        }}
      />
      <div className="flex justify-end gap-2">
        {busy && (
          <Button variant="secondary" onClick={onStop}>
            <Square aria-hidden="true" width={14} height={14} />
            Stop
          </Button>
        )}
        <Button type="submit" disabled={busy || text.trim().length < 2}>
          <Send aria-hidden="true" width={16} height={16} />
          Send
        </Button>
      </div>
    </form>
  );
}
