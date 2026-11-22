import type { ReactNode } from 'react';
import { Navigate, useLocation } from 'react-router-dom';
import { ErrorState, LoadingState } from '../../design-system';
import type { Permission } from './types';
import { hasAnyPermission, useMe } from './useAuth';

/** Client-side routing guard for UX only - every API call is authorised server-side. */
export function RequireAuth({ children }: { children: ReactNode }) {
  const me = useMe();
  const location = useLocation();
  if (me.isPending) return <LoadingState label="Checking your session" />;
  if (me.isError) return <ErrorState onRetry={() => void me.refetch()} />;
  if (!me.data) return <Navigate to="/login" replace state={{ from: location.pathname }} />;
  return <>{children}</>;
}

/** Renders children when the user holds at least one of the given permissions. */
export function RequirePermission({
  permission,
  children,
}: {
  permission: Permission | readonly Permission[];
  children: ReactNode;
}) {
  const me = useMe();
  if (!hasAnyPermission(me.data, permission)) {
    return (
      <ErrorState
        title="You do not have access to this page"
        description="Your role does not include this permission. Contact your administrator if you need access."
      />
    );
  }
  return <>{children}</>;
}
