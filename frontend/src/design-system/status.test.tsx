import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { axeViolations } from '../test/utils';
import { PreliminaryDisclaimer } from './Alert';
import { Badge } from './Badge';
import {
  OUTCOME_PRECEDENCE,
  PRELIMINARY_STATUS_PRESENTATION,
  toPreliminaryStatus,
  type PreliminaryStatus,
} from './outcomes';
import { OutcomeBadge, PreliminaryStatusBadge } from './StatusBadge';

const STATUSES = Object.keys(PRELIMINARY_STATUS_PRESENTATION) as PreliminaryStatus[];

describe('Preliminary status components', () => {
  it('support exactly the three outcomes plus NOT_STARTED', () => {
    expect([...STATUSES].sort()).toEqual(['INCOMPLETE', 'NOT_STARTED', 'NO_MISMATCH_DETECTED', 'REVIEW_REQUIRED']);
    expect(OUTCOME_PRECEDENCE).toEqual(['INCOMPLETE', 'REVIEW_REQUIRED', 'NO_MISMATCH_DETECTED']);
  });

  it.each([
    ['NO_MISMATCH_DETECTED', 'No mismatch detected', 'text-status-ok'],
    ['REVIEW_REQUIRED', 'Review required', 'text-status-review'],
    ['INCOMPLETE', 'Incomplete', 'text-status-incomplete'],
    ['NOT_STARTED', 'Not started', 'text-ink-secondary'],
  ] as const)('%s renders green/amber/blue/grey with icon and text', (status, label, colourClass) => {
    render(<PreliminaryStatusBadge status={status} />);
    const badge = screen.getByText(label);
    expect(badge).toHaveClass(colourClass);
    expect(badge.querySelector('svg[aria-hidden="true"]')).not.toBeNull();
  });

  it('maps a null API outcome to Not started', () => {
    expect(toPreliminaryStatus(null)).toBe('NOT_STARTED');
    render(<OutcomeBadge outcome={null} />);
    expect(screen.getByText('Not started')).toBeVisible();
  });

  it('never uses pass/fail, verified or accusatory wording', () => {
    for (const p of Object.values(PRELIMINARY_STATUS_PRESENTATION)) {
      expect(`${p.label} ${p.description}`).not.toMatch(/\b(verified|passed|failed|fraud|fake|reject)/i);
    }
  });
});

describe('Badge and disclaimer', () => {
  it('renders badge variants', () => {
    render(
      <>
        <Badge>Neutral</Badge>
        <Badge variant="ai">AI</Badge>
      </>,
    );
    expect(screen.getByText('AI')).toHaveClass('text-ai');
  });

  it('states the product boundary without axe violations', async () => {
    const { container } = render(<PreliminaryDisclaimer />);
    expect(screen.getByText(/does not make hiring decisions/i)).toBeInTheDocument();
    expect(await axeViolations(container)).toEqual([]);
  });
});
