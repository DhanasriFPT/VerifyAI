import { CheckCircle2, Info, X, XCircle, type LucideIcon } from 'lucide-react';
import { useCallback, useMemo, useRef, useState, type ReactNode } from 'react';
import { createPortal } from 'react-dom';
import { cn } from '../lib/cn';
import { ToastContext, type ToastApi, type ToastItem, type ToastTone } from './toastContext';

const TONES: Record<ToastTone, { icon: LucideIcon; className: string }> = {
  success: { icon: CheckCircle2, className: 'text-status-ok' },
  error: { icon: XCircle, className: 'text-status-error' },
  info: { icon: Info, className: 'text-status-incomplete' },
};

const DURATION_MS = 5000;

/**
 * Short confirmations after an action ("Case created"). Announced politely to screen readers;
 * errors that need a decision stay inline next to the action instead.
 */
export function ToastProvider({ children }: { children: ReactNode }) {
  const [items, setItems] = useState<ToastItem[]>([]);
  const next = useRef(1);

  const dismiss = useCallback((id: number) => setItems((all) => all.filter((t) => t.id !== id)), []);
  const show = useCallback(
    (toast: Omit<ToastItem, 'id'>) => {
      const id = next.current++;
      setItems((all) => [...all.slice(-2), { ...toast, id }]);
      window.setTimeout(() => dismiss(id), DURATION_MS);
    },
    [dismiss],
  );
  const api = useMemo<ToastApi>(
    () => ({
      show,
      success: (title, description) => show({ tone: 'success', title, description }),
      error: (title, description) => show({ tone: 'error', title, description }),
    }),
    [show],
  );

  return (
    <ToastContext.Provider value={api}>
      {children}
      {createPortal(
      <div
        role="region"
        aria-label="Status messages"
        aria-live="polite"
        className="pointer-events-none fixed bottom-4 right-4 z-[60] flex w-[min(24rem,calc(100vw-2rem))] flex-col gap-2"
      >
        {items.map((t) => {
          const { icon: Icon, className } = TONES[t.tone];
          return (
            <div
              key={t.id}
              role="status"
              className="pointer-events-auto flex items-start gap-3 rounded-lg border border-border bg-card p-3 shadow-raised"
            >
              <Icon aria-hidden="true" width={20} height={20} className={cn('mt-0.5 shrink-0', className)} />
              <div className="min-w-0 flex-1">
                <p className="text-button text-ink">{t.title}</p>
                {t.description && <p className="text-meta text-ink-secondary">{t.description}</p>}
              </div>
              <button
                type="button"
                aria-label="Dismiss notification"
                onClick={() => dismiss(t.id)}
                className="focus-ring rounded-md p-1 text-ink-secondary hover:bg-canvas hover:text-ink"
              >
                <X aria-hidden="true" width={16} height={16} />
              </button>
            </div>
          );
        })}
      </div>,
        document.body,
      )}
    </ToastContext.Provider>
  );
}
