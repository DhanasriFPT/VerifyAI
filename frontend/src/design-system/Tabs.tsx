import * as RadixTabs from '@radix-ui/react-tabs';
import type { ReactNode } from 'react';
import { cn } from '../lib/cn';

export interface TabItem {
  value: string;
  label: string;
  count?: number;
  content: ReactNode;
}

/** WAI-ARIA tabs (Radix): arrow keys move between tabs, Tab moves into the panel. */
export function Tabs({
  items,
  label,
  defaultValue,
  value,
  onValueChange,
  className,
}: {
  items: TabItem[];
  label: string;
  defaultValue?: string;
  value?: string;
  onValueChange?: (value: string) => void;
  className?: string;
}) {
  return (
    <RadixTabs.Root
      defaultValue={defaultValue ?? items[0]?.value}
      value={value}
      onValueChange={onValueChange}
      className={className}
    >
      <RadixTabs.List aria-label={label} className="flex gap-1 overflow-x-auto border-b border-border">
        {items.map((t) => (
          <RadixTabs.Trigger
            key={t.value}
            value={t.value}
            className={cn(
              'focus-ring -mb-px inline-flex items-center gap-2 whitespace-nowrap border-b-2 border-transparent px-3 py-2 text-button text-ink-secondary hover:text-ink',
              'data-[state=active]:border-blue data-[state=active]:text-blue',
            )}
          >
            {t.label}
            {t.count !== undefined && (
              <span className="rounded-md bg-canvas px-1.5 py-0.5 text-meta text-ink-secondary">{t.count}</span>
            )}
          </RadixTabs.Trigger>
        ))}
      </RadixTabs.List>
      {items.map((t) => (
        <RadixTabs.Content key={t.value} value={t.value} className="focus-ring pt-4">
          {t.content}
        </RadixTabs.Content>
      ))}
    </RadixTabs.Root>
  );
}
