import { ArrowRight } from 'lucide-react';
import { Link } from 'react-router-dom';
import { Card, ErrorState, PageHeader, Skeleton } from '../../design-system';
import { formatDateTime } from '../../lib/format';
import { linkClass } from '../../lib/linkStyles';
import { problemMessage } from '../../lib/problems';
import { useZohoConnection } from './api';
import { ZohoStatusBadge } from './ZohoPeoplePage';

/** Administration → Integrations: external HR systems VerifyAI can work with. */
export function IntegrationsPage() {
  const zoho = useZohoConnection();
  return (
    <>
      <PageHeader title="Integrations" description="Connect VerifyAI to your organisation’s HR systems." />
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
        <Card title="Zoho People" description="Import employees as candidates and send preliminary BGV status back after human review.">
          {zoho.isPending && <Skeleton className="h-12" />}
          {zoho.isError && <ErrorState description={problemMessage(zoho.error)} onRetry={() => void zoho.refetch()} />}
          {zoho.data && (
            <div className="flex flex-col gap-3">
              <div className="flex flex-wrap items-center gap-3">
                <ZohoStatusBadge status={zoho.data.status} />
                <span className="text-meta text-ink-secondary">
                  Last employee sync: {zoho.data.last_sync_at ? formatDateTime(zoho.data.last_sync_at) : 'never'}
                </span>
              </div>
              <Link to="/integrations/zoho" className={`${linkClass} inline-flex items-center gap-1 self-start`}>
                Open Zoho People settings
                <ArrowRight aria-hidden="true" width={16} height={16} />
              </Link>
            </div>
          )}
        </Card>
      </div>
    </>
  );
}
