import * as Menu from '@radix-ui/react-dropdown-menu';
import { ChevronDown, LogOut } from 'lucide-react';
import { useNavigate } from 'react-router-dom';
import { ROLE_LABELS } from '../auth/types';
import { useLogout, useMe } from '../auth/useAuth';

function initials(name: string): string {
  return name
    .split(/\s+/)
    .filter(Boolean)
    .slice(0, 2)
    .map((p) => p[0]?.toUpperCase())
    .join('');
}

export function UserMenu() {
  const me = useMe().data;
  const logout = useLogout();
  const navigate = useNavigate();
  if (!me) return null;
  const name = me.user.full_name;

  return (
    <Menu.Root>
      <Menu.Trigger
        aria-label={`Account menu for ${name}`}
        className="focus-ring flex items-center gap-2 rounded-md p-1 pr-2 hover:bg-canvas"
      >
        <span
          aria-hidden="true"
          className="flex h-8 w-8 items-center justify-center rounded-full bg-navy text-meta text-white"
        >
          {initials(name)}
        </span>
        <span className="hidden text-left sm:block">
          <span className="block text-button text-ink">{name}</span>
          <span className="block text-meta text-ink-secondary">{me.roles.map((r) => ROLE_LABELS[r]).join(', ')}</span>
        </span>
        <ChevronDown aria-hidden="true" width={16} height={16} className="text-ink-secondary" />
      </Menu.Trigger>
      <Menu.Portal>
        <Menu.Content
          align="end"
          sideOffset={8}
          className="z-50 w-72 max-w-[calc(100vw-2rem)] rounded-lg border border-border bg-card p-2 shadow-raised"
        >
          <div className="px-2 py-2">
            <p className="text-button text-ink">{name}</p>
            <p className="break-all text-meta text-ink-secondary">{me.user.email}</p>
            <p className="mt-1 text-meta text-ink-secondary">{me.organization.name}</p>
            <p className="text-meta text-ink-secondary">{me.roles.map((r) => ROLE_LABELS[r]).join(', ')}</p>
          </div>
          <Menu.Separator className="my-1 h-px bg-border" />
          <Menu.Item
            onSelect={() =>
              logout.mutate(undefined, { onSettled: () => navigate('/login', { replace: true }) })
            }
            className="flex cursor-pointer items-center gap-2 rounded-md px-2 py-2 text-button text-ink outline-none data-[highlighted]:bg-canvas"
          >
            <LogOut aria-hidden="true" width={16} height={16} />
            Sign out
          </Menu.Item>
        </Menu.Content>
      </Menu.Portal>
    </Menu.Root>
  );
}
