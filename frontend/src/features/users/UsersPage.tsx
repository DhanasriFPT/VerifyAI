import { zodResolver } from '@hookform/resolvers/zod';
import { UserPlus } from 'lucide-react';
import { useState } from 'react';
import { useForm } from 'react-hook-form';
import { z } from 'zod';
import {
  Alert,
  Button,
  DataTable,
  EmptyState,
  ErrorState,
  Input,
  LoadingState,
  Modal,
  Select,
  StatusBadge,
} from '../../design-system';
import { formatDateTime } from '../../lib/format';
import { fieldErrors, problemMessage } from '../../lib/problems';
import { ROLE_LABELS } from '../auth/types';
import { hasPermission, useMe } from '../auth/useAuth';
import {
  INVITABLE_ROLES,
  useInviteUser,
  useUserCommand,
  useUsers,
  type InvitationResult,
  type UserRow,
} from './api';

const inviteSchema = z.object({
  email: z.string().trim().min(1, 'Enter an email address').email('Enter a valid email address'),
  full_name: z.string().trim().min(1, 'Enter their full name').max(200),
  role: z.enum(INVITABLE_ROLES),
});
type InviteValues = z.infer<typeof inviteSchema>;

function invitationNotice(result: InvitationResult): string {
  const expiry = formatDateTime(result.expires_at);
  return result.delivery_mode === 'PROVIDER'
    ? `Invitation sent to ${result.user.email}. The link expires ${expiry}.`
    : `Invitation created for ${result.user.email}. Email mode: DEVELOPMENT - the email was saved to the local development mailbox and not delivered. The link expires ${expiry}.`;
}

function InviteUserModal({
  open,
  onOpenChange,
  onInvited,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  onInvited: (message: string) => void;
}) {
  const invite = useInviteUser();
  const {
    register,
    handleSubmit,
    reset,
    formState: { errors },
  } = useForm<InviteValues>({
    resolver: zodResolver(inviteSchema),
    defaultValues: { email: '', full_name: '', role: 'HR_RECRUITER' },
  });
  const server = fieldErrors(invite.error);
  const close = (o: boolean) => {
    if (!o) {
      reset();
      invite.reset();
    }
    onOpenChange(o);
  };
  const onSubmit = handleSubmit((values) =>
    invite.mutate(values, {
      onSuccess: (result) => {
        onInvited(invitationNotice(result));
        close(false);
      },
    }),
  );

  return (
    <Modal
      open={open}
      onOpenChange={close}
      title="Invite a user"
      description="They receive a secure, expiring link to activate their account and create a password."
      footer={
        <>
          <Button variant="secondary" onClick={() => close(false)}>
            Cancel
          </Button>
          <Button type="submit" form="invite-user-form" loading={invite.isPending}>
            Send invitation
          </Button>
        </>
      }
    >
      <form id="invite-user-form" noValidate onSubmit={onSubmit} className="flex flex-col gap-4">
        {invite.isError && !server.email && <Alert tone="error">{problemMessage(invite.error)}</Alert>}
        <Input label="Work email" type="email" required error={errors.email?.message ?? server.email} {...register('email')} />
        <Input label="Full name" required error={errors.full_name?.message ?? server.full_name} {...register('full_name')} />
        <Select
          label="Role"
          required
          hint="Administrators cannot be invited. Candidates are invited from their BGV case."
          options={INVITABLE_ROLES.map((r) => ({ value: r, label: ROLE_LABELS[r] }))}
          error={errors.role?.message}
          {...register('role')}
        />
      </form>
    </Modal>
  );
}

function StatusCell({ u }: { u: UserRow }) {
  if (u.status === 'ACTIVE') return <StatusBadge tone="ok" label="Active" />;
  if (u.status === 'DISABLED') return <StatusBadge tone="neutral" label="Disabled" />;
  const expired = !u.invitation_expires_at || new Date(u.invitation_expires_at) <= new Date();
  return expired ? (
    <StatusBadge tone="review" label="Invitation expired" />
  ) : (
    <StatusBadge tone="incomplete" label="Invitation pending" />
  );
}

function UserActions({
  u,
  isSelf,
  onDone,
  onDisable,
}: {
  u: UserRow;
  isSelf: boolean;
  onDone: (message: string, error?: boolean) => void;
  onDisable: (u: UserRow) => void;
}) {
  const resend = useUserCommand<InvitationResult>('invitation/resend');
  const enable = useUserCommand('enable');
  if (isSelf) return <span className="text-meta text-ink-secondary">You</span>;
  return (
    <div className="flex flex-wrap gap-2">
      {u.status === 'INVITED' && (
        <Button
          variant="secondary"
          loading={resend.isPending}
          onClick={() =>
            resend.mutate(u.id, {
              onSuccess: (r) => onDone(invitationNotice(r)),
              onError: (e) => onDone(problemMessage(e), true),
            })
          }
          aria-label={`Resend invitation to ${u.full_name}`}
        >
          Resend invitation
        </Button>
      )}
      {u.status === 'DISABLED' ? (
        <Button
          variant="secondary"
          loading={enable.isPending}
          onClick={() =>
            enable.mutate(u.id, {
              onSuccess: (r) =>
                onDone(
                  r.status === 'INVITED'
                    ? `${u.full_name} was re-enabled. They have not activated their account yet - resend the invitation.`
                    : `${u.full_name} can sign in again.`,
                ),
              onError: (e) => onDone(problemMessage(e), true),
            })
          }
          aria-label={`Enable ${u.full_name}`}
        >
          Enable
        </Button>
      ) : (
        <Button variant="ghost" onClick={() => onDisable(u)} aria-label={`Disable ${u.full_name}`}>
          Disable
        </Button>
      )}
    </div>
  );
}

function DisableUserModal({
  user,
  onClose,
  onDone,
}: {
  user: UserRow | null;
  onClose: () => void;
  onDone: (message: string) => void;
}) {
  const disable = useUserCommand('disable');
  return (
    <Modal
      open={user !== null}
      onOpenChange={(o) => {
        if (!o) {
          disable.reset();
          onClose();
        }
      }}
      title={`Disable ${user?.full_name ?? 'user'}?`}
      description="They are signed out immediately and cannot sign in until an administrator enables the account again. Their past work and audit history are kept."
      footer={
        <>
          <Button variant="secondary" onClick={onClose}>
            Keep active
          </Button>
          <Button
            variant="danger"
            loading={disable.isPending}
            onClick={() =>
              user &&
              disable.mutate(user.id, {
                onSuccess: () => {
                  onDone(`${user.full_name} was disabled and signed out.`);
                  onClose();
                },
              })
            }
          >
            Disable user
          </Button>
        </>
      }
    >
      {disable.isError && <Alert tone="error">{problemMessage(disable.error)}</Alert>}
    </Modal>
  );
}

/** Staff accounts in the caller's organization (Administration > Users). */
export function UsersPanel() {
  const me = useMe().data;
  const canManage = hasPermission(me, 'users:manage');
  const users = useUsers();
  const [inviteOpen, setInviteOpen] = useState(false);
  const [toDisable, setToDisable] = useState<UserRow | null>(null);
  const [notice, setNotice] = useState<{ text: string; error: boolean } | null>(null);
  const done = (text: string, error = false) => setNotice({ text, error });

  let body;
  if (users.isPending) body = <LoadingState compact label="Loading users" />;
  else if (users.isError) body = <ErrorState onRetry={() => void users.refetch()} />;
  else if (users.data.items.length === 0) body = <EmptyState title="No users yet" />;
  else
    body = (
      <DataTable
        caption="Users in your organization"
        rows={users.data.items}
        rowKey={(u) => u.id}
        columns={[
          { key: 'name', header: 'Name', render: (u) => <span className="font-semibold">{u.full_name}</span> },
          { key: 'email', header: 'Email', render: (u) => <span className="break-all">{u.email}</span> },
          { key: 'roles', header: 'Roles', render: (u) => u.roles.map((r) => ROLE_LABELS[r]).join(', ') },
          { key: 'status', nowrap: true, header: 'Status', render: (u) => <StatusCell u={u} /> },
          { key: 'last', nowrap: true, header: 'Last sign-in', render: (u) => formatDateTime(u.last_login_at) },
          ...(canManage
            ? [
                {
                  key: 'actions',
                  header: 'Actions',
                  render: (u: UserRow) => (
                    <UserActions u={u} isSelf={u.id === me?.user.id} onDone={done} onDisable={setToDisable} />
                  ),
                },
              ]
            : []),
        ]}
      />
    );

  return (
    <div className="flex flex-col gap-4">
      {canManage && (
        <div className="flex flex-wrap items-center justify-between gap-3">
          <p className="text-body text-ink-secondary">
            Invite HR users and other staff. Invitation links expire and can be used once.
          </p>
          <Button onClick={() => setInviteOpen(true)}>
            <UserPlus aria-hidden="true" width={16} height={16} />
            Invite user
          </Button>
        </div>
      )}
      <div aria-live="polite">
        {notice && <Alert tone={notice.error ? 'error' : 'info'}>{notice.text}</Alert>}
      </div>
      {body}
      {canManage && (
        <>
          <InviteUserModal open={inviteOpen} onOpenChange={setInviteOpen} onInvited={(m) => done(m)} />
          <DisableUserModal user={toDisable} onClose={() => setToDisable(null)} onDone={(m) => done(m)} />
        </>
      )}
    </div>
  );
}
