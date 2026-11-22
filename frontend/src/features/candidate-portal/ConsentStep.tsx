import { useState } from 'react';
import { Alert, Button, Card, Checkbox, ErrorState, LoadingState } from '../../design-system';
import { problemMessage } from '../../lib/problems';
import { candidateApi, useCandidateAction, useNotice, type Notice } from './api';

/** Shows the versioned consent notice and records explicit, affirmative consent. */
export function ConsentStep({ again = false }: { again?: boolean }) {
  const notice = useNotice(true);
  const [acknowledged, setAcknowledged] = useState(false);
  const [touched, setTouched] = useState(false);
  const give = useCandidateAction((n: Notice) => candidateApi.consent(n));

  if (notice.isPending) return <LoadingState label="Loading the consent notice" />;
  if (notice.isError) return <ErrorState onRetry={() => void notice.refetch()} />;
  const n = notice.data;

  return (
    <Card title={n.title} description={`${n.organization_name} · Notice version ${n.version} · Purpose: ${n.purpose_label}`}>
      {again && (
        <Alert tone="info" className="mb-4">
          You withdrew your consent earlier. Read the notice again if you want to continue.
        </Alert>
      )}
      <div className="flex flex-col gap-4">
        {n.sections.map((s) => (
          <section key={s.heading}>
            <h3 className="text-body font-semibold text-ink">{s.heading}</h3>
            <p className="mt-1 text-body text-ink">{s.body}</p>
          </section>
        ))}
      </div>
      <div className="mt-6 flex flex-col gap-4 border-t border-border pt-4">
        <Checkbox
          label={n.acknowledgement}
          checked={acknowledged}
          onChange={(e) => setAcknowledged(e.target.checked)}
          error={touched && !acknowledged ? 'Tick the box to confirm you consent' : undefined}
        />
        {give.isError && <Alert tone="error">{problemMessage(give.error)}</Alert>}
        <div className="flex flex-wrap items-center gap-3">
          <Button
            loading={give.isPending}
            onClick={() => {
              setTouched(true);
              if (acknowledged) give.mutate(n);
            }}
          >
            I consent
          </Button>
          <p className="text-meta text-ink-secondary">
            If you do not consent, close this page. Nothing will be collected.
          </p>
        </div>
      </div>
    </Card>
  );
}
