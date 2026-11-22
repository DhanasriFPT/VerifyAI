import { Menu as MenuIcon, ShieldCheck } from 'lucide-react';
import { useState } from 'react';
import { NavLink, Outlet } from 'react-router-dom';
import { Drawer } from '../../design-system';
import { cn } from '../../lib/cn';
import { hasAnyPermission, useMe } from '../auth/useAuth';
import { Breadcrumbs } from './Breadcrumbs';
import { NAV_ITEMS } from './navigation';
import { Notifications } from './Notifications';
import { UserMenu } from './UserMenu';

function NavLinks({ onNavigate, dark }: { onNavigate?: () => void; dark: boolean }) {
  const me = useMe().data;
  const items = NAV_ITEMS.filter((i) => hasAnyPermission(me, i.permission));
  return (
    <ul className="flex flex-col gap-1">
      {items.map(({ to, label, icon: Icon }) => (
        <li key={to}>
          <NavLink
            to={to}
            end={to === '/'}
            onClick={onNavigate}
            className={({ isActive }) =>
              cn(
                'flex items-center gap-3 rounded-md px-3 py-2 text-button',
                dark
                  ? 'focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-white'
                  : 'focus-ring',
                dark && (isActive ? 'bg-white/15 text-white' : 'text-white/85 hover:bg-white/10 hover:text-white'),
                !dark && (isActive ? 'bg-status-incomplete-bg text-blue' : 'text-ink hover:bg-canvas'),
              )
            }
          >
            <Icon aria-hidden="true" width={18} height={18} />
            {label}
          </NavLink>
        </li>
      ))}
    </ul>
  );
}

function Brand() {
  return (
    <div className="flex items-center gap-2">
      <ShieldCheck aria-hidden="true" width={24} height={24} />
      <span className="text-card-title">VerifyAI</span>
    </div>
  );
}

export function AppShell() {
  const me = useMe().data;
  const [mobileNavOpen, setMobileNavOpen] = useState(false);

  return (
    <div className="flex min-h-screen">
      <a
        href="#main"
        className="sr-only-focusable absolute left-2 top-2 z-50 rounded-md bg-card px-3 py-2 text-button text-blue shadow-raised"
      >
        Skip to main content
      </a>

      {/* Desktop sidebar */}
      <aside className="hidden w-64 shrink-0 bg-sidebar text-white md:sticky md:top-0 md:flex md:h-screen md:flex-col">
        <div className="px-6 py-5">
          <Brand />
        </div>
        <nav aria-label="Main navigation" className="flex-1 overflow-y-auto px-3 pb-4">
          <NavLinks dark />
        </nav>
        <p className="border-t border-white/10 px-6 py-4 text-meta text-white/85">
          Preliminary AI-assisted review. Not authoritative verification.
        </p>
      </aside>

      {/* Mobile navigation */}
      <Drawer
        open={mobileNavOpen}
        onOpenChange={setMobileNavOpen}
        side="left"
        title="VerifyAI"
        description="Main navigation"
      >
        <nav aria-label="Main navigation">
          <NavLinks dark={false} onNavigate={() => setMobileNavOpen(false)} />
        </nav>
      </Drawer>

      <div className="flex min-w-0 flex-1 flex-col">
        <header className="sticky top-0 z-30 flex items-center gap-3 border-b border-border bg-card px-4 py-2 md:px-8">
          <button
            type="button"
            aria-label="Open navigation menu"
            onClick={() => setMobileNavOpen(true)}
            className="focus-ring rounded-md p-2 text-ink hover:bg-canvas md:hidden"
          >
            <MenuIcon aria-hidden="true" width={20} height={20} />
          </button>
          <div className="min-w-0 flex-1">
            <Breadcrumbs />
          </div>
          <p className="hidden truncate text-meta text-ink-secondary lg:block">{me?.organization.name}</p>
          <Notifications />
          <UserMenu />
        </header>
        <main id="main" tabIndex={-1} className="flex-1 px-4 py-6 md:px-8 md:py-8">
          <div className="mx-auto w-full max-w-7xl">
            <Outlet />
          </div>
        </main>
      </div>
    </div>
  );
}
