import {
  BookOpen,
  Briefcase,
  ClipboardCheck,
  FileBarChart,
  FileText,
  History,
  LayoutDashboard,
  LayoutTemplate,
  Plug,
  Scale,
  Sparkles,
  UserCog,
  Users,
  type LucideIcon,
} from 'lucide-react';
import type { Permission } from '../auth/types';

export type NavGroup = 'BGV Management' | 'Document Intelligence' | 'Administration';

export interface NavItem {
  to: string;
  label: string;
  icon: LucideIcon;
  /** Visible when the user holds any of these permissions (UX only; the API enforces access). */
  permission: Permission | readonly Permission[];
  description: string;
  /** Sidebar section; undefined = top level. */
  group?: NavGroup;
  /** Planned module not built yet: shown with a "Soon" tag instead of looking finished. */
  comingSoon?: boolean;
}

export const NAV_GROUPS: readonly NavGroup[] = ['BGV Management', 'Document Intelligence', 'Administration'];

/** Single source for the sidebar, mobile menu, breadcrumbs and route permissions. */
export const NAV_ITEMS: readonly NavItem[] = [
  {
    to: '/',
    label: 'Dashboard',
    icon: LayoutDashboard,
    permission: 'dashboard:view',
    description: 'What needs attention today, case metrics and recent activity.',
  },
  {
    to: '/candidates',
    label: 'Candidates',
    icon: Users,
    permission: 'candidates:read',
    description: 'Create and manage candidate records and secure invitations.',
    group: 'BGV Management',
  },
  {
    to: '/cases',
    label: 'BGV Cases',
    icon: Briefcase,
    permission: 'cases:read',
    description: 'Track preliminary BGV cases from invitation to human verification.',
    group: 'BGV Management',
  },
  {
    to: '/reviews',
    label: 'Human Review',
    icon: ClipboardCheck,
    permission: 'reviews:read',
    description: 'Cases waiting for an analyst decision or a candidate clarification.',
    group: 'BGV Management',
  },
  {
    to: '/reports',
    label: 'Reports',
    icon: FileBarChart,
    permission: 'reports:read',
    description: 'Evidence-linked preliminary reports for human approval.',
    group: 'BGV Management',
  },
  {
    to: '/assistant',
    label: 'AI Assistant',
    icon: Sparkles,
    permission: 'assistant:use',
    description: 'Case-scoped questions answered from case evidence, with citations.',
    group: 'BGV Management',
  },
  {
    to: '/documents',
    label: 'Documents',
    icon: FileText,
    permission: 'documents:read',
    description: 'Candidate-provided documents, quality checks and AI field extraction for human review.',
    group: 'Document Intelligence',
  },
  {
    to: '/discrepancies',
    label: 'Discrepancies',
    icon: Scale,
    permission: 'discrepancies:read',
    description: 'Evidence-linked findings that need human review or candidate clarification.',
    group: 'Document Intelligence',
  },
  {
    to: '/templates',
    label: 'Reference Templates',
    icon: LayoutTemplate,
    permission: 'templates:read',
    description: 'Internal reference layouts (your own samples) used to compare document layouts.',
    group: 'Document Intelligence',
  },
  {
    to: '/users',
    label: 'Users and Roles',
    icon: UserCog,
    permission: 'users:read',
    description: 'Staff accounts, roles and invitations.',
    group: 'Administration',
  },
  {
    to: '/knowledge',
    label: 'Assistant Guides',
    icon: BookOpen,
    permission: 'knowledge:manage',
    description: 'Approved texts the VerifyAI Assistant may quote.',
    group: 'Administration',
  },
  {
    to: '/integrations',
    label: 'Integrations',
    icon: Plug,
    permission: 'integrations:read',
    description: 'Connections to HR systems such as Zoho People.',
    group: 'Administration',
  },
  {
    to: '/audit',
    label: 'Audit Trail',
    icon: History,
    permission: 'audit:read',
    description: 'Immutable, tamper-evident history of every sensitive action.',
    group: 'Administration',
  },
];

export interface Crumb {
  label: string;
  to?: string;
}

const SUB_PAGE_LABELS: Record<string, { new: string; detail: string; pages?: Record<string, string> }> = {
  '/candidates': { new: 'Create candidate', detail: 'Candidate details', pages: { 'import-zoho': 'Import from Zoho' } },
  '/cases': { new: 'Create BGV case', detail: 'Case details' },
  '/integrations': { new: 'New integration', detail: 'Zoho People' },
};

export function breadcrumbsFor(pathname: string): Crumb[] {
  if (pathname === '/') return [{ label: 'Dashboard' }];
  const item = NAV_ITEMS.find((n) => n.to !== '/' && (pathname === n.to || pathname.startsWith(`${n.to}/`)));
  if (!item) return [{ label: 'Dashboard', to: '/' }, { label: 'Page not found' }];
  const rest = pathname.slice(item.to.length).replace(/^\/+|\/+$/g, '');
  if (!rest) return [{ label: 'Dashboard', to: '/' }, { label: item.label }];
  const labels = SUB_PAGE_LABELS[item.to];
  const sub = labels?.pages?.[rest] ?? (rest === 'new' ? labels?.new : labels?.detail);
  return [{ label: 'Dashboard', to: '/' }, { label: item.label, to: item.to }, { label: sub ?? 'Details' }];
}
