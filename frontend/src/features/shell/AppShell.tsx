import { ChevronsLeft, ChevronsRight, Menu as MenuIcon, ShieldCheck } from 'lucide-react';
import { useState } from 'react';
import { NavLink, Outlet, useMatch } from 'react-router-dom';
import { Drawer } from '../../design-system';
import { cn } from '../../lib/cn';
import { hasAnyPermission, hasPermission, useMe } from '../auth/useAuth';
import { VerifyAIChat } from '../chat/VerifyAIChat';
import { Breadcrumbs } from './Breadcrumbs';
import { NAV_GROUPS, NAV_ITEMS, type NavItem } from './navigation';
import { Notifications } from './Notifications';
import { UserMenu } from './UserMenu';

const COLLAPSE_KEY = 'verifyai.sidebar.collapsed';

function readCollapsed(): boolean {
  try {
    return window.localStorage.getItem(COLLAPSE_KEY) === '1';
  } catch {
    return false;
  }
}

function writeCollapsed(value: boolean): void {
  try {
    window.localStorage.setItem(COLLAPSE_KEY, value ? '1' : '0');
  } catch {
    // Storage unavailable (private mode): the choice simply is not remembered.
  }
}

/** Sections in a fixed order; empty sections (no permitted items) are not rendered. */
function useSections(): Array<{ group: string | null; items: NavItem[] }> {
  const me = useMe().data;
  const visible = NAV_ITEMS.filter((i) => hasAnyPermission(me, i.permission));
  const sections: Array<{ group: string | null; items: NavItem[] }> = [
    { group: null, items: visible.filter((i) => !i.group) },
    ...NAV_GROUPS.map((g) => ({ group: g as string, items: visible.filter((i) => i.group === g) })),
  ];
  return sections.filter((s) => s.items.length > 0);
}

function NavLinks({ onNavigate, dark, collapsed = false }: { onNavigate?: () => void; dark: boolean; collapsed?: boolean }) {
  const sections = useSections();
  return (
    <div className="flex flex-col gap-4">
      {sections.map(({ group, items }) => (
        <div key={group ?? 'top'}>
          {group &&
            (collapsed ? (
              <div aria-hidden="true" className="mx-3 mb-2 border-t border-white/10" />
            ) : (
              <p
                className={cn(
                  'mb-1 px-3 text-[11px] font-semibold uppercase tracking-wider',
                  dark ? 'text-white/60' : 'text-ink-secondary',
                )}
              >
                {group}
              </p>
            ))}
          <ul className="flex flex-col gap-0.5" aria-label={group ?? undefined}>
            {items.map(({ to, label, icon: Icon, comingSoon }) => (
              <li key={to} className="group/nav relative">
                <NavLink
                  to={to}
                  end={to === '/'}
                  onClick={onNavigate}
                  aria-label={collapsed ? `${label}${comingSoon ? ' (coming soon)' : ''}` : undefined}
                  className={({ isActive }) =>
                    cn(
                      'relative flex items-center gap-3 rounded-md py-2 text-button transition-colors',
                      collapsed ? 'justify-center px-0' : 'px-3',
                      dark
                        ? 'focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-white'
                        : 'focus-ring',
                      dark &&
                        (isActive
                          ? 'bg-white/15 text-white before:absolute before:left-0 before:top-1.5 before:h-[calc(100%-12px)] before:w-[3px] before:rounded-r before:bg-teal'
                          : 'text-white/85 hover:bg-white/10 hover:text-white'),
                      !dark && (isActive ? 'bg-status-incomplete-bg text-blue' : 'text-ink hover:bg-canvas'),
                    )
                  }
                >
                  <Icon aria-hidden="true" width={18} height={18} className="shrink-0" />
                  {!collapsed && <span className="min-w-0 flex-1 break-words leading-snug">{label}</span>}
                  {!collapsed && comingSoon && (
                    <span
                      className={cn(
                        'rounded px-1.5 py-0.5 text-[10px] font-semibold uppercase tracking-wide',
                        dark ? 'bg-white/10 text-white/80' : 'bg-canvas text-ink-secondary',
                      )}
                    >
                      Soon
                    </span>
                  )}
                </NavLink>
                {/* Tooltip for the icon-only (collapsed) sidebar: on hover and keyboard focus. */}
                {collapsed && (
                  <span
                    aria-hidden="true"
                    className="pointer-events-none absolute left-full top-1/2 z-50 ml-3 hidden -translate-y-1/2 whitespace-nowrap rounded-md bg-navy px-2 py-1 text-meta text-white shadow-raised group-focus-within/nav:block group-hover/nav:block"
                  >
                    {label}
                    {comingSoon ? ' (soon)' : ''}
                  </span>
                )}
              </li>
            ))}
          </ul>
        </div>
      ))}
    </div>
  );
}

function Brand({ compact = false }: { compact?: boolean }) {
  return (
    <div className="flex items-center gap-2">
      <ShieldCheck aria-hidden="true" width={24} height={24} className="shrink-0" />
      {compact ? <span className="sr-only">VerifyAI</span> : <span className="text-card-title">VerifyAI</span>}
    </div>
  );
}

export function AppShell() {
  const me = useMe().data;
  const onCase = useMatch('/cases/:caseId/*')?.params.caseId;
  const [mobileNavOpen, setMobileNavOpen] = useState(false);
  const [collapsed, setCollapsed] = useState(readCollapsed);
  const toggle = () =>
    setCollapsed((c) => {
      writeCollapsed(!c);
      return !c;
    });

  return (
    <div className="flex min-h-screen">
      <a
        href="#main"
        className="sr-only-focusable absolute left-2 top-2 z-50 rounded-md bg-card px-3 py-2 text-button text-blue shadow-raised"
      >
        Skip to main content
      </a>

      {/* Desktop sidebar */}
      <aside
        className={cn(
          'hidden shrink-0 bg-sidebar text-white transition-[width] duration-200 md:sticky md:top-0 md:flex md:h-screen md:flex-col',
          collapsed ? 'w-[72px]' : 'w-64',
        )}
      >
        <div className={cn('py-5', collapsed ? 'flex justify-center px-2' : 'px-6')}>
          <Brand compact={collapsed} />
        </div>
        <nav aria-label="Main navigation" className={cn('flex-1 px-3 pb-4', collapsed ? 'overflow-visible' : 'overflow-y-auto [scrollbar-width:thin]')}>
          <NavLinks dark collapsed={collapsed} />
        </nav>
        <div className="border-t border-white/10 px-3 py-3">
          {!collapsed && (
            <p className="mb-2 px-3 text-meta text-white/85">Preliminary AI-assisted review. Not authoritative verification.</p>
          )}
          <button
            type="button"
            onClick={toggle}
            aria-label={collapsed ? 'Expand sidebar' : 'Collapse sidebar'}
            aria-expanded={!collapsed}
            className={cn(
              'flex w-full items-center gap-2 rounded-md py-2 text-meta text-white/85 hover:bg-white/10 hover:text-white focus-visible:outline focus-visible:outline-2 focus-visible:outline-white',
              collapsed ? 'justify-center' : 'px-3',
            )}
          >
            {collapsed ? <ChevronsRight aria-hidden="true" width={18} height={18} /> : <ChevronsLeft aria-hidden="true" width={18} height={18} />}
            {!collapsed && 'Collapse'}
          </button>
        </div>
      </aside>

      {/* Mobile navigation */}
      <Drawer open={mobileNavOpen} onOpenChange={setMobileNavOpen} side="left" title="VerifyAI" description="Main navigation">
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
      {hasPermission(me, 'chat:access') && <VerifyAIChat mode="staff" pageCaseId={onCase && onCase !== 'new' ? onCase : null} />}
    </div>
  );
}
