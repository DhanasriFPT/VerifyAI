import * as Popover from '@radix-ui/react-popover';
import { Bell, BellOff } from 'lucide-react';

/**
 * Notifications area. Case notifications (invitations, clarifications, approvals) are delivered
 * by the workflow milestones; until then this shows an honest empty state.
 */
export function Notifications() {
  const items: Array<{ id: string; text: string }> = [];
  return (
    <Popover.Root>
      <Popover.Trigger
        aria-label={items.length ? `Notifications, ${items.length} unread` : 'Notifications'}
        className="focus-ring relative rounded-md p-2 text-ink-secondary hover:bg-canvas hover:text-ink"
      >
        <Bell aria-hidden="true" width={20} height={20} />
      </Popover.Trigger>
      <Popover.Portal>
        <Popover.Content
          align="end"
          sideOffset={8}
          aria-label="Notifications"
          className="z-50 w-80 max-w-[calc(100vw-2rem)] rounded-lg border border-border bg-card p-4 shadow-raised"
        >
          <h2 className="text-button text-ink">Notifications</h2>
          <div className="flex flex-col items-center gap-2 py-6 text-center">
            <BellOff aria-hidden="true" width={24} height={24} className="text-ink-secondary" />
            <p className="text-body text-ink">You&apos;re all caught up</p>
            <p className="text-meta text-ink-secondary">Updates about your cases will appear here.</p>
          </div>
        </Popover.Content>
      </Popover.Portal>
    </Popover.Root>
  );
}
