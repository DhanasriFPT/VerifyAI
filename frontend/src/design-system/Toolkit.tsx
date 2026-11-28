/**
 * Small shared building blocks used across pages: StatCard, SearchInput, FilterBar,
 * ProgressTracker, Skeleton and ConfirmDialog. Built only from existing tokens, Radix (via Modal)
 * and Lucide icons.
 */
import { Check, ChevronRight, Search, X, type LucideIcon } from 'lucide-react';
import { useEffect, useState, type ReactNode } from 'react';
import { Link } from 'react-router-dom';
import { cn } from '../lib/cn';
import { Button } from './Button';
import { Modal } from './Overlay';

// --- StatCard --------------------------------------------------------------------------------

type Accent = 'neutral' | 'ok' | 'review' | 'incomplete' | 'ai';

const ACCENTS: Record<Accent, string> = {
  neutral: 'bg-canvas text-navy',
  ok: 'bg-status-ok-bg text-status-ok',
  review: 'bg-status-review-bg text-status-review',
  incomplete: 'bg-status-incomplete-bg text-status-incomplete',
  ai: 'bg-ai-bg text-ai',
};

/**
 * A metric that is also a shortcut: when `to` is given the whole card opens the filtered list.
 * The value is never invented - pass null/undefined while loading or when unavailable.
 */
export function StatCard({
  label,
  value,
  hint,
  icon: Icon,
  accent = 'neutral',
  to,
  loading = false,
}: {
  label: string;
  value: number | null | undefined;
  hint?: string;
  icon: LucideIcon;
  accent?: Accent;
  to?: string;
  loading?: boolean;
}) {
  const body = (
    <>
      <div className="flex items-start justify-between gap-2">
        <span className="text-meta text-ink-secondary">{label}</span>
        <span aria-hidden="true" className={cn('rounded-md p-1.5', ACCENTS[accent])}>
          <Icon width={18} height={18} />
        </span>
      </div>
      <span className="mt-1 block text-[28px] font-bold leading-9 text-ink" aria-busy={loading || undefined}>
        {loading ? <span className="inline-block h-8 w-14 animate-pulse rounded-md bg-canvas" /> : (value ?? '-')}
      </span>
      {hint && <span className="mt-0.5 block text-meta text-ink-secondary">{hint}</span>}
      {to && (
        <span className="mt-2 inline-flex items-center gap-1 text-meta font-semibold text-blue">
          View cases
          <ChevronRight aria-hidden="true" width={14} height={14} />
        </span>
      )}
    </>
  );
  const shell = 'flex h-full flex-col rounded-lg border border-border bg-card p-4 shadow-card';
  return to ? (
    <Link
      to={to}
      aria-label={`${label}: ${loading ? 'loading' : (value ?? 'not available')}. View cases`}
      className={cn(shell, 'focus-ring transition-shadow hover:border-blue/40 hover:shadow-raised')}
    >
      {body}
    </Link>
  ) : (
    <div className={shell}>{body}</div>
  );
}

// --- SearchInput -----------------------------------------------------------------------------

/** Search box that submits on Enter or the button; the clear button resets the search. */
export function SearchInput({
  label,
  placeholder,
  value,
  onSearch,
  className,
}: {
  label: string;
  placeholder?: string;
  value: string;
  onSearch: (value: string) => void;
  className?: string;
}) {
  const [draft, setDraft] = useState(value);
  useEffect(() => setDraft(value), [value]);
  const id = `search-${label.replace(/\W+/g, '-').toLowerCase()}`;
  return (
    <form
      role="search"
      className={cn('flex min-w-0 gap-2', className)}
      onSubmit={(e) => {
        e.preventDefault();
        onSearch(draft.trim());
      }}
    >
      <label htmlFor={id} className="sr-only">
        {label}
      </label>
      <div className="relative min-w-0 flex-1">
        <Search aria-hidden="true" width={16} height={16} className="pointer-events-none absolute left-3 top-3 text-ink-secondary" />
        <input
          id={id}
          type="search"
          value={draft}
          onChange={(e) => setDraft(e.target.value)}
          placeholder={placeholder}
          className="focus-ring h-10 w-full rounded-md border border-border-input bg-card pl-9 pr-9 text-body text-ink placeholder:text-ink-secondary"
        />
        {draft && (
          <button
            type="button"
            aria-label="Clear search"
            onClick={() => {
              setDraft('');
              onSearch('');
            }}
            className="focus-ring absolute right-2 top-2 rounded-md p-1 text-ink-secondary hover:bg-canvas hover:text-ink"
          >
            <X aria-hidden="true" width={16} height={16} />
          </button>
        )}
      </div>
      <Button type="submit" variant="secondary">
        Search
      </Button>
    </form>
  );
}

// --- FilterBar -------------------------------------------------------------------------------

export interface FilterOption<T extends string> {
  value: T;
  label: string;
  count?: number;
}

/** Single-choice filter as a row of toggle buttons (aria-pressed). */
export function FilterBar<T extends string>({
  label,
  options,
  value,
  onChange,
}: {
  label: string;
  options: FilterOption<T>[];
  value: T;
  onChange: (value: T) => void;
}) {
  return (
    <div role="group" aria-label={label} className="flex flex-wrap gap-2">
      {options.map((o) => {
        const pressed = o.value === value;
        return (
          <button
            key={o.value}
            type="button"
            aria-pressed={pressed}
            onClick={() => onChange(o.value)}
            className={cn(
              'focus-ring inline-flex h-9 items-center gap-2 rounded-md border px-3 text-button',
              pressed ? 'border-blue bg-blue text-white' : 'border-border-input bg-card text-ink hover:bg-[#F1F5F9]',
            )}
          >
            {o.label}
            {o.count !== undefined && (
              <span className={cn('rounded-full px-1.5 text-meta', pressed ? 'bg-white/20 text-white' : 'bg-canvas text-ink-secondary')}>
                {o.count}
              </span>
            )}
          </button>
        );
      })}
    </div>
  );
}

// --- ProgressTracker -------------------------------------------------------------------------

export interface ProgressStep {
  label: string;
  hint?: string;
  /** Short secondary line under the label, e.g. the date the step completed. */
  meta?: string;
}

/**
 * Steps with done / current / not-started states, shown with icons and text (never colour
 * alone). `current` = index of the current step; `current >= steps.length` means all done;
 * `notStarted` shows nothing done and the first step as "Next".
 */
export function ProgressTracker({
  steps,
  current,
  label,
  notStarted = false,
}: {
  steps: readonly ProgressStep[];
  current: number;
  label: string;
  notStarted?: boolean;
}) {
  const doneCount = notStarted ? 0 : Math.min(current, steps.length);
  const now = steps[Math.min(current, steps.length - 1)];
  return (
    <>
      {/* Phones: one compact line and bar. */}
      <div className="sm:hidden">
        <p className="flex items-center justify-between text-meta">
          <span className="font-semibold text-ink">
            {current >= steps.length ? 'All steps complete' : `Step ${current + 1} of ${steps.length} · ${now?.label ?? ''}`}
          </span>
          <span className="text-ink-secondary">{doneCount} done</span>
        </p>
        <div aria-hidden="true" className="mt-2 flex gap-1">
          {steps.map((s, i) => (
            <span key={s.label} className={cn('h-1.5 flex-1 rounded-full', i < doneCount ? 'bg-teal' : i === current ? 'bg-blue' : 'bg-border')} />
          ))}
        </div>
      </div>
      <ol aria-label={label} className="hidden sm:grid" style={{ gridTemplateColumns: `repeat(${steps.length}, minmax(0, 1fr))` }}>
        {steps.map((s, i) => {
          const done = !notStarted && i < current;
          const active = i === current;
          const state = done ? 'Done' : active ? (notStarted ? 'Next' : 'Current step') : 'Not started';
          return (
            <li key={s.label} aria-current={active ? 'step' : undefined} title={s.hint} className="relative flex flex-col items-center gap-1.5 text-center">
              {i < steps.length - 1 && (
                <span aria-hidden="true" className={cn('absolute left-1/2 top-3.5 h-0.5 w-full', done ? 'bg-teal' : 'bg-border')} />
              )}
              <span
                aria-hidden="true"
                className={cn(
                  'relative z-10 flex h-7 w-7 shrink-0 items-center justify-center rounded-full border-2 text-meta font-semibold',
                  done && 'border-teal bg-teal text-white',
                  active && 'border-blue bg-card text-blue ring-4 ring-blue/15',
                  !done && !active && 'border-border bg-card text-ink-secondary',
                )}
              >
                {done ? <Check width={14} height={14} strokeWidth={3} /> : i + 1}
              </span>
              <span className={cn('block px-1 text-meta', active ? 'font-semibold text-ink' : done ? 'text-ink' : 'text-ink-secondary')}>
                {s.label}
                <span className="sr-only"> ({state})</span>
                {s.meta && <span className="block text-[11px] font-normal text-ink-secondary">{s.meta}</span>}
              </span>
            </li>
          );
        })}
      </ol>
    </>
  );
}

/** Compact "3/7" bar for tables. */
export function MiniProgress({ done, total, label }: { done: number; total: number; label: string }) {
  return (
    <span className="flex items-center gap-2" title={label}>
      <span aria-hidden="true" className="flex w-16 gap-0.5">
        {Array.from({ length: total }, (_, i) => (
          <span key={i} className={cn('h-1.5 flex-1 rounded-full', i < done ? 'bg-teal' : 'bg-border')} />
        ))}
      </span>
      <span className="text-meta text-ink-secondary">
        {done}/{total}
        <span className="sr-only"> steps complete</span>
      </span>
    </span>
  );
}

// --- Skeleton --------------------------------------------------------------------------------

/** Placeholder blocks while content loads (announced once via the label). */
export function Skeleton({ lines = 3, label = 'Loading', className }: { lines?: number; label?: string; className?: string }) {
  return (
    <div role="status" aria-live="polite" className={cn('flex flex-col gap-2', className)}>
      <span className="sr-only">{label}</span>
      {Array.from({ length: lines }, (_, i) => (
        <div key={i} aria-hidden="true" className={cn('h-4 animate-pulse rounded bg-canvas', i === lines - 1 ? 'w-2/3' : 'w-full')} />
      ))}
    </div>
  );
}

// --- ConfirmDialog ---------------------------------------------------------------------------

/** Asks before a consequential action; the confirm button shows progress while it runs. */
export function ConfirmDialog({
  open,
  onOpenChange,
  title,
  children,
  confirmLabel,
  cancelLabel = 'Cancel',
  onConfirm,
  busy = false,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  title: string;
  children: ReactNode;
  confirmLabel: string;
  cancelLabel?: string;
  onConfirm: () => void;
  busy?: boolean;
}) {
  return (
    <Modal
      open={open}
      onOpenChange={onOpenChange}
      title={title}
      footer={
        <>
          <Button variant="secondary" onClick={() => onOpenChange(false)}>
            {cancelLabel}
          </Button>
          <Button loading={busy} onClick={onConfirm}>
            {confirmLabel}
          </Button>
        </>
      }
    >
      <div className="text-body text-ink">{children}</div>
    </Modal>
  );
}
