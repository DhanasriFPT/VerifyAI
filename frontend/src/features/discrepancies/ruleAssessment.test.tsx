import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { axeViolations } from '../../test/utils';
import type { Discrepancy } from './api';
import { RuleAssessment, SeverityBadge } from './RuleAssessment';

const D: Discrepancy = {
  id: 'x1',
  code: 'EMPLOYMENT_END_DATE_MISMATCH',
  impact: 'REVIEW_REQUIRED',
  subject_type: 'EMPLOYMENT',
  subject_id: 'e1',
  field_name: 'endDate',
  rule_id: 'EMP-END-01',
  title: 'Employment end date differs',
  explanation: 'The document end date differs from the declaration.',
  evidence: [],
  severity: 'MEDIUM',
  recommended_action: 'MANUAL_REVIEW_REQUIRED',
  details: {
    assessment_version: 'cross-doc-assessment-v1',
    compared: 'DECLARED_VS_DOCUMENT',
    left: { label: 'Candidate declaration', value: '31 December 2023', normalized: '2023-12-31' },
    right: { label: 'Experience letter', value: '30 June 2023', normalized: '2023-06-30' },
    result: 'MISMATCH',
    difference: 'The document date is 184 day(s) earlier.',
    sources: [{ document_id: 'd1', document_type: 'EXPERIENCE_LETTER', label: 'Experience letter', field_id: 'f1', page: 1, region: { x: 0.1, y: 0.2, w: 0.3, h: 0.02 } }],
  },
};

describe('RuleAssessment', () => {
  it('shows the specification example: values, difference, source and action', async () => {
    const { container } = render(
      <>
        <SeverityBadge severity={D.severity} />
        <RuleAssessment d={D} />
      </>,
    );
    expect(screen.getByText('Severity: Medium')).toBeVisible();
    expect(screen.getByText('31 December 2023')).toBeVisible();
    expect(screen.getByText(/normalised 2023-06-30/)).toBeVisible();
    expect(screen.getByText('The document date is 184 day(s) earlier.')).toBeVisible();
    expect(screen.getByText('Experience letter, page 1 (region recorded)')).toBeVisible();
    expect(screen.getByText('Manual review required')).toBeVisible();
    expect(container.textContent).not.toMatch(/\b(authentic|genuine|fake|fraud\w*|verified|passed|failed)\b/i);
    expect(await axeViolations(container)).toEqual([]);
  });

  it('renders nothing for runs made before assessments existed', () => {
    const { container } = render(
      <>
        <SeverityBadge severity={null} />
        <RuleAssessment d={{ ...D, severity: undefined, recommended_action: undefined, details: undefined }} />
      </>,
    );
    expect(container).toBeEmptyDOMElement();
  });
});
