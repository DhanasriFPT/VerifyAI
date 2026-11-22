import {
  Briefcase,
  ClipboardCheck,
  FileBarChart,
  FileText,
  LayoutDashboard,
  Scale,
  Settings,
  Sparkles,
  Users,
  type LucideIcon,
} from 'lucide-react';
import type { Permission } from '../auth/types';

export interface NavItem {
  to: string;
  label: string;
  icon: LucideIcon;
  /** Visible when the user holds any of these permissions (UX only; the API enforces access). */
  permission: Permission | readonly Permission[];
  description: string;
}

/** Single source for the sidebar, mobile menu, breadcrumbs and route permissions. */
export const NAV_ITEMS: readonly NavItem[] = [
  {
    to: '/',
    label: 'Dashboard',
    icon: LayoutDashboard,
    permission: 'dashboard:view',
    description: 'Case metrics and analyst work queues.',
  },
  {
    to: '/candidates',
    label: 'Candidates',
    icon: Users,
    permission: 'candidates:read',
    description: 'Create and manage candidate records and secure invitations.',
  },
  {
    to: '/cases',
    label: 'BGV Cases',
    icon: Briefcase,
    permission: 'cases:read',
    description: 'Track preliminary BGV cases from invitation to human verification.',
  },
  {
    to: '/documents',
    label: 'Documents',
    icon: FileText,
    permission: 'documents:read',
    description: 'Candidate-provided documents, quality checks and AI field extraction for human review.',
  },
  {
    to: '/reviews',
    label: 'Preliminary Reviews',
    icon: ClipboardCheck,
    permission: 'reviews:read',
    description: 'Area-level preliminary results with evidence comparison matrices.',
  },
  {
    to: '/discrepancies',
    label: 'Discrepancies',
    icon: Scale,
    permission: 'discrepancies:read',
    description: 'Evidence-linked findings that need human review or candidate clarification.',
  },
  {
    to: '/assistant',
    label: 'AI Assistant',
    icon: Sparkles,
    permission: 'assistant:use',
    description: 'Case-scoped questions answered from case evidence, with citations.',
  },
  {
    to: '/reports',
    label: 'Reports',
    icon: FileBarChart,
    permission: 'reports:read',
    description: 'Evidence-linked preliminary reports for human approval.',
  },
  {
    to: '/admin',
    label: 'Administration',
    icon: Settings,
    permission: ['users:read', 'audit:read'],
    description: 'Users, audit history and configuration.',
  },
];

export interface Crumb {
  label: string;
  to?: string;
}

const SUB_PAGE_LABELS: Record<string, { new: string; detail: string }> = {
  '/candidates': { new: 'Create candidate', detail: 'Candidate details' },
  '/cases': { new: 'Create BGV case', detail: 'Case details' },
};

export function breadcrumbsFor(pathname: string): Crumb[] {
  if (pathname === '/') return [{ label: 'Dashboard' }];
  const item = NAV_ITEMS.find((n) => n.to !== '/' && (pathname === n.to || pathname.startsWith(`${n.to}/`)));
  if (!item) return [{ label: 'Dashboard', to: '/' }, { label: 'Page not found' }];
  const rest = pathname.slice(item.to.length).replace(/^\/+|\/+$/g, '');
  if (!rest) return [{ label: 'Dashboard', to: '/' }, { label: item.label }];
  const labels = SUB_PAGE_LABELS[item.to];
  const sub = rest === 'new' ? labels?.new : labels?.detail;
  return [{ label: 'Dashboard', to: '/' }, { label: item.label, to: item.to }, { label: sub ?? 'Details' }];
}
