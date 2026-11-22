import { Check } from 'lucide-react';
import { cn } from '../../../lib/cn';
import type { CaseStatus } from '../caseStatus';

/** The case journey as HR sees it. Each case status maps to the step it is currently on. */
const STEPS = [
  { label: 'Invited', hint: 'Link shared with the candidate' },
  { label: 'Consent', hint: 'Candidate reviews and gives consent' },
  { label: 'Details', hint: 'Personal, employment and education details' },
  { label: 'Documents', hint: 'Supporting documents uploaded' },
  { label: 'AI processing', hint: 'Documents read and compared' },
  { label: 'Analyst review', hint: 'A person reviews every finding' },
  { label: 'Report', hint: 'Preliminary report approved' },
] as const;

const STEP_OF: Record<CaseStatus, number> = {
  DRAFT: 0,
  INVITED: 0,
  CONSENT_PENDING: 1,
  INFORMATION_PENDING: 2,
  DOCUMENTS_PENDING: 3,
  AI_PROCESSING: 4,
  EXTRACTION_REVIEW: 5,
  PRELIMINARY_REVIEW: 5,
  CLARIFICATION_REQUIRED: 5,
  ANALYST_REVIEW: 5,
  READY_FOR_AUTHORITATIVE_VERIFICATION: 7,
  PRELIMINARY_REVIEW_COMPLETED: 7,
  CANCELLED: -1,
};

/**
 * Horizontal stepper (a compact bar on phones). Done steps carry a check icon, the current step
 * is outlined and marked aria-current, so state never depends on colour alone.
 */
export function CaseProgress({ status }: { status: CaseStatus }) {
  if (status === 'CANCELLED') {
    return (
      <p className='text-body text-ink-secondary'>
        This case was cancelled. No further steps will run.
      </p>
    );
  }
  // A draft case has not been shared yet: nothing is done, 'Invited' is next.
  const current = STEP_OF[status];
  const draft = status === 'DRAFT';
  const doneCount = draft ? 0 : Math.min(current, STEPS.length);
  const now = STEPS[Math.min(current, STEPS.length - 1)];
  return (
    <>
      {/* Phones: one compact line and bar. */}
      <div className='sm:hidden'>
        <p className='flex items-center justify-between text-meta'>
          <span className='font-semibold text-ink'>
            {current >= STEPS.length
              ? 'All steps complete'
              : `Step ${current + 1} of ${STEPS.length} · ${now?.label ?? ''}`}
          </span>
          <span className='text-ink-secondary'>{doneCount} done</span>
        </p>
        <div aria-hidden='true' className='mt-2 flex gap-1'>
          {STEPS.map((s, i) => (
            <span
              key={s.label}
              className={cn(
                'h-1.5 flex-1 rounded-full',
                i < doneCount
                  ? 'bg-teal'
                  : i === current
                    ? 'bg-blue'
                    : 'bg-border',
              )}
            />
          ))}
        </div>
      </div>
      <ol aria-label='Case progress' className='hidden sm:grid sm:grid-cols-7'>
        {STEPS.map((s, i) => {
          const done = !draft && i < current;
          const active = i === current;
          const state = done
            ? 'Done'
            : active
              ? draft
                ? 'Next'
                : 'Current step'
              : 'Not started';
          return (
            <li
              key={s.label}
              aria-current={active ? 'step' : undefined}
              title={s.hint}
              className='relative flex items-center gap-2 sm:flex-col sm:gap-1.5 sm:text-center'
            >
              {/* connector to the next step (desktop) */}
              {i < STEPS.length - 1 && (
                <span
                  aria-hidden='true'
                  className={cn(
                    'absolute left-1/2 top-3.5 hidden h-0.5 w-full sm:block',
                    done ? 'bg-teal' : 'bg-border',
                  )}
                />
              )}
              <span
                aria-hidden='true'
                className={cn(
                  'relative z-10 flex h-7 w-7 shrink-0 items-center justify-center rounded-full border-2 text-meta font-semibold',
                  done && 'border-teal bg-teal text-white',
                  active && 'border-blue bg-card text-blue ring-4 ring-blue/15',
                  !done &&
                    !active &&
                    'border-border bg-card text-ink-secondary',
                )}
              >
                {done ? (
                  <Check width={14} height={14} strokeWidth={3} />
                ) : (
                  i + 1
                )}
              </span>
              <span className='min-w-0'>
                <span
                  className={cn(
                    'block text-meta',
                    active
                      ? 'font-semibold text-ink'
                      : done
                        ? 'text-ink'
                        : 'text-ink-secondary',
                  )}
                >
                  {s.label}
                </span>
                <span className='sr-only'> ({state})</span>
              </span>
            </li>
          );
        })}
      </ol>
    </>
  );
}
