import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it, vi } from 'vitest';
import { axeViolations } from '../test/utils';
import { AIInsightCard } from './AIInsightCard';
import { confidenceLabel } from './confidence';
import { EvidenceCard } from './EvidenceCard';

describe('EvidenceCard', () => {
  it('shows value, source, page, confidence as text and labels evidence as candidate-provided', () => {
    render(
      <EvidenceCard
        fieldLabel="Designation"
        value="QA Engineer"
        documentName="experience-letter-SYNTHETIC.pdf"
        documentType="Experience letter"
        page={1}
        evidenceText="worked with us as QA Engineer"
        confidence={0.93}
        reviewStatus="PENDING"
      />,
    );
    expect(screen.getByText('QA Engineer')).toBeVisible();
    expect(screen.getByText('Page 1')).toBeVisible();
    expect(screen.getByText('Extraction confidence: High (93%)')).toBeVisible();
    expect(screen.getByText('Candidate-provided evidence')).toBeVisible();
    expect(screen.getByText('Awaiting human review')).toBeVisible();
  });

  it('shows unavailable values explicitly instead of inferring them', () => {
    render(
      <EvidenceCard fieldLabel="Employee ID" value={null} documentName="d.pdf" documentType="Payslip" reviewStatus="UNAVAILABLE" />,
    );
    expect(screen.getByText('Not available in document')).toBeVisible();
  });

  it('renders document text as plain text, never as HTML', () => {
    const { container } = render(
      <EvidenceCard
        fieldLabel="Name"
        value={'<img src=x onerror=alert(1)>'}
        evidenceText={'<script>alert(1)</script>'}
        documentName="d.pdf"
        documentType="Other"
        reviewStatus="PENDING"
      />,
    );
    expect(container.querySelector('img, script')).toBeNull();
    expect(screen.getByText('<img src=x onerror=alert(1)>')).toBeVisible();
  });

  it('labels confidence bands', () => {
    expect([confidenceLabel(0.95), confidenceLabel(0.75), confidenceLabel(0.4)]).toEqual(['High', 'Medium', 'Low']);
  });
});

describe('AIInsightCard', () => {
  it('is labelled AI-generated, preliminary, and lists evidence references', async () => {
    const onRef = vi.fn();
    const { container } = render(
      <AIInsightCard
        title="Designation difference"
        references={[{ id: 'f1', label: 'Experience letter, p.1' }]}
        modelVersion="mock-deterministic-v1"
        promptVersion="explain-v1"
        onReferenceClick={onRef}
      >
        The declared designation differs from the experience letter. Human review is required.
      </AIInsightCard>,
    );
    expect(screen.getByRole('region', { name: 'AI-generated: Designation difference' })).toBeInTheDocument();
    expect(screen.getByText('AI-generated')).toBeVisible();
    expect(screen.getByText(/requires human review and is not authoritative verification/)).toBeVisible();
    expect(screen.getByText(/Model mock-deterministic-v1 · Prompt explain-v1/)).toBeVisible();
    await userEvent.click(screen.getByRole('button', { name: 'Experience letter, p.1' }));
    expect(onRef).toHaveBeenCalledWith({ id: 'f1', label: 'Experience letter, p.1' });
    expect(await axeViolations(container)).toEqual([]);
  });

  it('flags a statement without evidence references', () => {
    render(
      <AIInsightCard title="Summary" references={[]}>
        Text
      </AIInsightCard>,
    );
    expect(screen.getByText(/No evidence references attached/)).toBeVisible();
  });
});
