import { Construction } from 'lucide-react';
import { Card, PageHeader } from '../../design-system';
import type { NavItem } from './navigation';

/** Navigation target for work areas that later milestones implement. No mock data is shown. */
export function ModulePlaceholderPage({ item }: { item: NavItem }) {
  return (
    <>
      <PageHeader title={item.label} description={item.description} />
      <Card>
        <div className="flex flex-col items-center gap-2 py-12 text-center">
          <Construction aria-hidden="true" width={32} height={32} className="text-ink-secondary" />
          <p className="text-card-title text-ink">Not available yet</p>
          <p className="max-w-md text-body text-ink-secondary">
            This area will be enabled in a later milestone. Your access to it is already configured for your
            role.
          </p>
        </div>
      </Card>
    </>
  );
}
