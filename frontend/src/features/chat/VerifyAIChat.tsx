import { MessageCircle } from 'lucide-react';
import { lazy, Suspense, useState } from 'react';
import type { ChatMode } from './api';

// Loaded when the assistant is opened for the first time, so other pages stay light.
const ChatPanel = lazy(() => import('./ChatPanel').then((m) => ({ default: m.ChatPanel })));

/**
 * "Ask VerifyAI": a floating button that opens the assistant (full width on a phone). It is mounted
 * once in the page frame, so a conversation stays open while the person moves between pages.
 */
export function VerifyAIChat({ mode, pageCaseId = null }: { mode: ChatMode; pageCaseId?: string | null }) {
  const [open, setOpen] = useState(false);
  const [used, setUsed] = useState(false);
  return (
    <>
      <button
        type="button"
        onClick={() => {
          setUsed(true);
          setOpen(true);
        }}
        className="focus-ring fixed bottom-4 right-4 z-30 inline-flex items-center gap-2 rounded-full bg-ai px-4 py-3 text-button text-white shadow-raised"
      >
        <MessageCircle aria-hidden="true" width={18} height={18} />
        Ask VerifyAI
      </button>
      {used && (
        <Suspense fallback={null}>
          <ChatPanel mode={mode} pageCaseId={pageCaseId} open={open} onOpenChange={setOpen} />
        </Suspense>
      )}
    </>
  );
}
