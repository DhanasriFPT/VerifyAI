import { Navigate } from 'react-router-dom';
import { Card, PageHeader } from '../../design-system';
import { AuditLogPanel } from '../audit/AuditLogPage';
import { hasPermission, useMe } from '../auth/useAuth';
import { UsersPanel } from '../users/UsersPage';

/** Users and Roles (Administration). */
export function UsersAdminPage() {
  return (
    <>
      <PageHeader title="Users and Roles" description="Staff accounts, their roles and pending invitations." />
      <Card>
        <UsersPanel />
      </Card>
    </>
  );
}

/** Audit Trail (Administration). */
export function AuditTrailPage() {
  return (
    <>
      <PageHeader
        title="Audit Trail"
        description="Immutable, tamper-evident history of sensitive actions. Entries cannot be edited or deleted."
      />
      <Card>
        <AuditLogPanel />
      </Card>
    </>
  );
}

/** The earlier /admin URL opens the first administration page this role may use. */
export function AdminRedirect() {
  const me = useMe().data;
  if (hasPermission(me, 'users:read')) return <Navigate to="/users" replace />;
  if (hasPermission(me, 'audit:read')) return <Navigate to="/audit" replace />;
  return <Navigate to="/users" replace />; // the guard there explains the missing access
}
