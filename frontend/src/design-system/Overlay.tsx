import * as Dialog from '@radix-ui/react-dialog';
import { X } from 'lucide-react';
import { useRef, type ReactNode } from 'react';
import { cn } from '../lib/cn';

/**
 * Modal and Drawer are built on Radix Dialog: focus is trapped inside, Escape closes, the rest of
 * the page is inert, and focus returns to the trigger on close.
 */
interface OverlayProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  title: string;
  description?: string;
  children: ReactNode;
  footer?: ReactNode;
}

function Header({ title, description }: { title: string; description?: string }) {
  return (
    <div className="flex items-start justify-between gap-4">
      <div>
        <Dialog.Title className="text-card-title text-ink">{title}</Dialog.Title>
        {description ? (
          <Dialog.Description className="mt-1 text-body text-ink-secondary">{description}</Dialog.Description>
        ) : (
          <Dialog.Description className="sr-only">{title}</Dialog.Description>
        )}
      </div>
      <Dialog.Close
        aria-label="Close"
        className="focus-ring -mr-1 -mt-1 rounded-md p-1 text-ink-secondary hover:bg-canvas hover:text-ink"
      >
        <X aria-hidden="true" width={20} height={20} />
      </Dialog.Close>
    </div>
  );
}

const overlayClass = 'fixed inset-0 z-40 bg-navy/50';

/**
 * Overlays here are controlled (opened from any button, not a Dialog.Trigger), so Radix has no
 * trigger to return focus to. Remember what had focus on open and restore it on close (WCAG 2.4.3).
 */
function useReturnFocus() {
  const returnTo = useRef<HTMLElement | null>(null);
  return {
    onOpenAutoFocus: () => {
      returnTo.current = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    },
    onCloseAutoFocus: (event: Event) => {
      event.preventDefault();
      returnTo.current?.focus();
    },
  };
}

export function Modal({
  open,
  onOpenChange,
  title,
  description,
  children,
  footer,
  size = 'md',
}: OverlayProps & { size?: 'sm' | 'md' | 'lg' }) {
  const width = { sm: 'max-w-sm', md: 'max-w-lg', lg: 'max-w-3xl' }[size];
  const focus = useReturnFocus();
  return (
    <Dialog.Root open={open} onOpenChange={onOpenChange}>
      <Dialog.Portal>
        <Dialog.Overlay className={overlayClass} />
        <Dialog.Content
          {...focus}
          className={cn(
            'fixed left-1/2 top-1/2 z-50 flex max-h-[90vh] w-[calc(100%-2rem)] -translate-x-1/2 -translate-y-1/2 flex-col gap-4 overflow-y-auto rounded-lg border border-border bg-card p-6 shadow-raised',
            width,
          )}
        >
          <Header title={title} description={description} />
          <div className="text-body text-ink">{children}</div>
          {footer && <div className="flex flex-wrap justify-end gap-2 border-t border-border pt-4">{footer}</div>}
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}

export function Drawer({
  open,
  onOpenChange,
  title,
  description,
  children,
  footer,
  side = 'right',
  size = 'md',
  scrollBody = false,
}: OverlayProps & {
  side?: 'left' | 'right';
  size?: 'md' | 'lg' | 'xl';
  /** Only the content scrolls; the title and footer stay in view. */
  scrollBody?: boolean;
}) {
  const focus = useReturnFocus();
  const width = { md: 'max-w-md', lg: 'max-w-2xl', xl: 'max-w-4xl' }[size];
  return (
    <Dialog.Root open={open} onOpenChange={onOpenChange}>
      <Dialog.Portal>
        <Dialog.Overlay className={overlayClass} />
        <Dialog.Content
          {...focus}
          className={cn(
            'fixed inset-y-0 z-50 flex w-full flex-col gap-4 overflow-y-auto border-border bg-card p-6 shadow-raised',
            width,
            side === 'right' ? 'right-0 border-l' : 'left-0 border-r',
          )}
        >
          <Header title={title} description={description} />
          <div
            className={cn('flex-1 text-body text-ink', scrollBody && 'focus-ring min-h-0 overflow-y-auto')}
            {...(scrollBody ? { tabIndex: 0, role: 'region', 'aria-label': `${title} content` } : {})}
          >
            {children}
          </div>
          {footer && <div className="flex flex-wrap justify-end gap-2 border-t border-border pt-4">{footer}</div>}
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
