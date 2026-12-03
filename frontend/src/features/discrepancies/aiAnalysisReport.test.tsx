import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { axeViolations } from '../../test/utils';
import { AI_REVIEW_NOTICE, AiAnalysisReport } from './AiAnalysisReport';
import type { ReportAiAnalysis } from './api';

const area = (summary: string) => ({ status: 'COMPLETED', summary, checks: [] });
const ANALYSIS: ReportAiAnalysis = {
  available: true,
  analysis_no: 2,
  analysed_at: '2026-12-02T10:00:00Z',
  current: true,
  summary: 'Ready.',
  human_review: { status: 'AWAITING_DECISIONS', findings: 2, awaiting: 1, follow_up: 0, resolved: 1 },
  sections: {
    title: 'AI-Assisted Preliminary BGV Report',
    notice: AI_REVIEW_NOTICE,
    documents_reviewed: [{ document: 'Degree certificate', readable: false, warnings: 1 }],
    checks_performed: [{ agent: 'Education Agent', status: 'ERROR', summary: 'This agent could not finish. It can be retried.' }],
    identity_consistency: area('Submitted identity information is consistent.'),
    education_consistency: area('Not enough.'),
    employment_consistency: area('Employment evidence is consistent.'),
    discrepancies: [
      {
        finding: 'GRADUATION_YEAR', classification: 'DISCREPANCY', explanation: 'The years differ.', confidence: 0.9,
        values: { subject: 'B.Tech', sources: [{ source: 'Candidate declared', value: '2021' }, { source: 'Degree certificate', value: '2020' }] },
      },
    ],
    missing_evidence: [],
    review_priority: { priority: 'MEDIUM_REVIEW_PRIORITY', reasons: ['1 important difference was found.'], note: 'It does not rate the candidate.' },
    ai_explanation: 'A person reviews every finding and decides.',
  },
};

describe('AiAnalysisReport', () => {
  it('shows the notice, every section and both sources of a difference', async () => {
    const { container } = render(<AiAnalysisReport analysis={ANALYSIS} />);
    expect(screen.getByText(AI_REVIEW_NOTICE)).toBeInTheDocument();
    for (const name of ['Review priority', 'AI explanation', 'Documents reviewed', 'Checks performed', 'Identity consistency',
      'Education consistency', 'Employment consistency', 'Discrepancies', 'Missing evidence', 'Human review status'])
      expect(screen.getByRole('heading', { name })).toBeInTheDocument();
    expect(screen.getByText('Candidate declared: 2021 · Degree certificate: 2020')).toBeInTheDocument();
    expect(screen.getByText('Could not finish')).toBeInTheDocument();
    expect(screen.getByText('Medium')).toBeInTheDocument();
    expect(screen.getByText(/does not rate the candidate/)).toBeInTheDocument();
    expect(screen.getByText(/Waiting for decisions: 2 finding/)).toBeInTheDocument();
    expect(container).not.toHaveTextContent(/verified|risk|reject/i);
    expect(await axeViolations(container)).toEqual([]);
  });

  it('says when the analysis is out of date or has no result', () => {
    render(<AiAnalysisReport analysis={{ ...ANALYSIS, current: false, available: false, sections: null, summary: 'The Discrepancy Agent has no result.' }} />);
    expect(screen.getByText(/Run the AI analysis again/)).toBeInTheDocument();
    expect(screen.getByText('The Discrepancy Agent has no result.')).toBeInTheDocument();
  });
});
