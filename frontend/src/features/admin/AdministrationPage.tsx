import { Card, PageHeader, Tabs, type TabItem } from '../../design-system';
import { AuditLogPanel } from '../audit/AuditLogPage';
import { hasPermission, useMe } from '../auth/useAuth';
import { UsersPanel } from '../users/UsersPage';

export function AdministrationPage() {
  const me = useMe().data;
  const tabs: TabItem[] = [];
  if (hasPermission(me, 'users:read')) tabs.push({ value: 'users', label: 'Users', content: <UsersPanel /> });
  if (hasPermission(me, 'audit:read')) tabs.push({ value: 'audit', label: 'Audit log', content: <AuditLogPanel /> });

  return (
    <>
      <PageHeader
        title="Administration"
        description="Users and the immutable audit history. Rules, thresholds and retention settings arrive in a later milestone."
      />
      <Card>
        <Tabs label="Administration sections" items={tabs} />
      </Card>
    </>
  );
}
