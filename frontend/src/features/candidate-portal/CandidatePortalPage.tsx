import { useQueryClient } from '@tanstack/react-query';
import { CheckCircle2, LogOut } from 'lucide-react';
import { useState } from 'react';
import { Alert, Button, Card, DetailList, ErrorState, LoadingState, Modal } from '../../design-system';
import { formatDateTime } from '../../lib/format';
import { problemMessage } from '../../lib/problems';
import { VerifyAIChat } from '../chat/VerifyAIChat';
import { candidateApi, OVERVIEW_KEY, useCandidateAction, useOverview, type Overview } from './api';
import { ClarificationStep } from './ClarificationStep';
import { ConsentStep } from './ConsentStep';
import { DocumentsStep, SubmitStep } from './DocumentsStep';
import { EducationStep, EmploymentStep, PersonalInfoStep } from './InformationSteps';
import { PortalFrame } from './PortalFrame';
import { NoCredentialsNotice, Stepper, type StepDef } from './shared';

type StepId = 'consent' | 'personal' | 'employment' | 'education' | 'documents' | 'submit';
const COLLECTING = new Set(['CONSENT_PENDING', 'INFORMATION_PENDING', 'DOCUMENTS_PENDING', 'CLARIFICATION_REQUIRED']);

function firstOpenStep(o: Overview): StepId {
  if (o.stage === 'CONSENT') return 'consent';
  if (o.stage === 'DOCUMENTS') return 'documents';
  if (!o.profile_complete) return 'personal';
  if (o.requires_employment && o.employment_count === 0) return 'employment';
  return 'education';
}

function WithdrawConsent({ overview }: { overview: Overview }) {
  const [open, setOpen] = useState(false);
  const withdraw = useCandidateAction(() => candidateApi.withdrawConsent());
  const consent = overview.consent;
  if (!consent || consent.state !== 'GIVEN') return null;
  return (
    <Card title="Your consent" className="mt-6">
      <DetailList
        items={[
          ['Given', formatDateTime(consent.given_at)],
          ['Notice version', consent.notice_version],
        ]}
      />
      <p className="mt-3 text-body text-ink-secondary">
        You can withdraw your consent at any time. No further information will be collected and no further automated
        processing will take place.
      </p>
      <Button variant="secondary" className="mt-3" onClick={() => setOpen(true)}>
        Withdraw consent
      </Button>
      <Modal
        open={open}
        onOpenChange={setOpen}
        title="Withdraw your consent?"
        description={`${overview.organization_name} will be told, and will contact you about next steps.`}
        footer={
          <>
            <Button variant="secondary" onClick={() => setOpen(false)}>
              Keep my consent
            </Button>
            <Button variant="danger" loading={withdraw.isPending} onClick={() => withdraw.mutate(undefined, { onSuccess: () => setOpen(false) })}>
              Withdraw consent
            </Button>
          </>
        }
      >
        {withdraw.isError && <Alert tone="error">{problemMessage(withdraw.error)}</Alert>}
        <p className="text-body text-ink">Information you have already provided is kept only as required by law and policy.</p>
      </Modal>
    </Card>
  );
}

function CollectingView({ overview }: { overview: Overview }) {
  const [step, setStep] = useState<StepId>(() => firstOpenStep(overview));
  const complete = useCandidateAction(() => candidateApi.completeInformation());
  const inDocuments = overview.stage === 'DOCUMENTS';
  const current: StepId = overview.stage === 'CONSENT' ? 'consent' : step === 'consent' ? firstOpenStep(overview) : step;
  const collecting = overview.stage !== 'CONSENT';
  const informationDone = !!overview.information_completed_at;

  const steps: Array<StepDef<StepId>> = [
    { id: 'consent', label: 'Consent', done: collecting, available: false },
    { id: 'personal', label: 'Personal information', done: overview.profile_complete, available: collecting },
    { id: 'employment', label: 'Employment', done: informationDone || (overview.profile_complete && overview.employment_count > 0), available: collecting },
    { id: 'education', label: 'Education', done: informationDone || overview.education_count > 0, available: collecting },
    { id: 'documents', label: 'Documents', done: false, available: inDocuments },
    { id: 'submit', label: 'Review and submit', done: false, available: inDocuments },
  ];

  const toDocuments = () => {
    if (inDocuments) setStep('documents');
    else complete.mutate(undefined, { onSuccess: () => setStep('documents') });
  };

  return (
    <>
      <Stepper steps={steps} current={current} onSelect={setStep} />
      {collecting && <NoCredentialsNotice organization={overview.organization_name} />}
      <div className="mt-6">
        {current === 'consent' && <ConsentStep />}
        {current === 'personal' && <PersonalInfoStep onNext={() => setStep('employment')} />}
        {current === 'employment' && <EmploymentStep required={overview.requires_employment} onNext={() => setStep('education')} />}
        {current === 'education' && (
          <EducationStep
            required={overview.requires_education}
            nextLabel="Continue to documents"
            nextLoading={complete.isPending}
            nextError={complete.isError ? problemMessage(complete.error, 'Some required information is missing.') : null}
            onNext={toDocuments}
          />
        )}
        {current === 'documents' && <DocumentsStep overview={overview} onNext={() => setStep('submit')} />}
        {current === 'submit' && <SubmitStep overview={overview} />}
      </div>
      <WithdrawConsent overview={overview} />
    </>
  );
}

function StageView({ overview }: { overview: Overview }) {
  switch (overview.stage) {
    case 'CLOSED':
      return (
        <Card title="This verification is closed">
          <p className="text-body text-ink">
            {overview.organization_name} has closed this verification. Contact them if you have questions.
          </p>
        </Card>
      );
    case 'SUBMITTED':
      return (
        <>
          <Card title="Thank you - your information has been submitted">
            <div className="flex items-start gap-3">
              <CheckCircle2 aria-hidden="true" width={24} height={24} className="mt-0.5 shrink-0 text-status-ok" />
              <p className="text-body text-ink">
                Submitted {formatDateTime(overview.submitted_at)}. {overview.organization_name} will carry out a
                preliminary review and contact you if anything needs clarifying. This is not a hiring decision.
              </p>
            </div>
          </Card>
          <WithdrawConsent overview={overview} />
        </>
      );
    case 'CLARIFICATION':
      return (
        <>
          <ClarificationStep overview={overview} />
          <WithdrawConsent overview={overview} />
        </>
      );
    case 'CONSENT_WITHDRAWN':
      return (
        <>
          <Alert tone="warning" title="You have withdrawn your consent">
            No further information is being collected and no further automated processing takes place.{' '}
            {overview.organization_name} will contact you about next steps.
          </Alert>
          {COLLECTING.has(overview.status) && (
            <div className="mt-6">
              <ConsentStep again />
            </div>
          )}
        </>
      );
    default:
      return <CollectingView overview={overview} />;
  }
}

export function CandidatePortalPage() {
  const overview = useOverview();
  const qc = useQueryClient();
  const [signedOut, setSignedOut] = useState(false);
  const logout = useCandidateAction(() => candidateApi.logout());

  if (overview.isPending) return <LoadingState label="Loading your verification" />;
  if (overview.isError)
    return (
      <PortalFrame>
        <ErrorState onRetry={() => void overview.refetch()} />
      </PortalFrame>
    );
  const o = overview.data;
  if (!o || signedOut)
    return (
      <PortalFrame>
        <h1 className="text-section text-ink">{signedOut ? 'You have signed out' : 'Your session has ended'}</h1>
        <p className="mt-2 text-body text-ink-secondary">
          To continue, open the most recent link from your invitation email. If it no longer works, ask the
          organization that invited you to send a new one.
        </p>
      </PortalFrame>
    );

  return (
    <PortalFrame
      organization={o.organization_name}
      reference={o.case_reference}
      actions={
        <Button
          variant="ghost"
          className="text-white hover:bg-white/10"
          loading={logout.isPending}
          onClick={() =>
            logout.mutate(undefined, {
              onSettled: () => {
                setSignedOut(true);
                qc.setQueryData(OVERVIEW_KEY, null);
              },
            })
          }
        >
          <LogOut aria-hidden="true" width={16} height={16} />
          Sign out
        </Button>
      }
    >
      <h1 className="text-page-title text-ink">Preliminary background verification</h1>
      <p className="mb-6 mt-1 text-body text-ink-secondary">
        Hello {o.candidate_name}. {o.organization_name} has asked you to provide information and documents.
      </p>
      <StageView overview={o} />
      <VerifyAIChat mode="candidate" />
    </PortalFrame>
  );
}
