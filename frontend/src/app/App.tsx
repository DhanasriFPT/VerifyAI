import { BrowserRouter, Route, Routes } from 'react-router-dom';
import { AdminRedirect, AuditTrailPage, UsersAdminPage } from '../features/admin/AdministrationPage';
import { AssistantPage } from '../features/assistant/AssistantPage';
import { CaseAssistantPage } from '../features/assistant/CaseAssistantPage';
import { CandidateInvitationPage } from '../features/candidate-portal/CandidateInvitationPage';
import { CandidateInviteLinkPage } from '../features/candidate-portal/CandidateInviteLinkPage';
import { CandidatePortalPage } from '../features/candidate-portal/CandidatePortalPage';
import { CandidateDetailPage } from '../features/candidates/CandidateDetailPage';
import { CandidateListPage } from '../features/candidates/CandidateListPage';
import { CreateCandidatePage } from '../features/candidates/CreateCandidatePage';
import { CaseDetailPage } from '../features/cases/CaseDetailPage';
import { CaseListPage } from '../features/cases/CaseListPage';
import { CreateCasePage } from '../features/cases/CreateCasePage';
import { RequireAuth, RequirePermission } from '../features/auth/guards';
import type { Permission } from '../features/auth/types';
import { ForgotPasswordPage } from '../features/auth/ForgotPasswordPage';
import { LoginPage } from '../features/auth/LoginPage';
import { RegisterOrganizationPage } from '../features/auth/RegisterOrganizationPage';
import { TokenPasswordPage } from '../features/auth/TokenPasswordPage';
import { DashboardPage } from '../features/dashboard/DashboardPage';
import { PreliminaryReportPage } from '../features/discrepancies/PreliminaryReportPage';
import { PreliminaryReviewPage } from '../features/discrepancies/PreliminaryReviewPage';
import { ReportsPage } from '../features/reports/ReportsPage';
import { ImportFromZohoPage } from '../features/integrations/ImportFromZohoPage';
import { IntegrationsPage } from '../features/integrations/IntegrationsPage';
import { ZohoCallbackPage } from '../features/integrations/ZohoCallbackPage';
import { ZohoPeoplePage } from '../features/integrations/ZohoPeoplePage';
import { KnowledgePage } from '../features/knowledge/KnowledgePage';
import { ExtractionReviewPage } from '../features/review/ExtractionReviewPage';
import { HumanReviewPage } from '../features/review/HumanReviewPage';
import { AppShell } from '../features/shell/AppShell';
import { ModulePlaceholderPage } from '../features/shell/ModulePlaceholderPage';
import { TemplateDetailPage } from '../features/templates/TemplateDetailPage';
import { TemplateEditorPage } from '../features/templates/TemplateEditorPage';
import { TemplatesPage } from '../features/templates/TemplatesPage';
import { DiscrepanciesListPage } from '../features/worklists/DiscrepanciesListPage';
import { DocumentsListPage } from '../features/worklists/DocumentsListPage';
import { NAV_ITEMS } from '../features/shell/navigation';
import { NotFoundPage } from './NotFoundPage';
import { Providers } from './providers';
import { ROUTER_FUTURE } from './queryClient';

const PAGES: Record<string, () => JSX.Element> = {
  '/': () => <DashboardPage />,
  '/assistant': () => <AssistantPage />,
  '/candidates': () => <CandidateListPage />,
  '/cases': () => <CaseListPage />,
  '/reports': () => <ReportsPage />,
  '/reviews': () => <HumanReviewPage />,
  '/users': () => <UsersAdminPage />,
  '/audit': () => <AuditTrailPage />,
  '/templates': () => <TemplatesPage />,
  '/documents': () => <DocumentsListPage />,
  '/discrepancies': () => <DiscrepanciesListPage />,
  '/knowledge': () => <KnowledgePage />,
  '/integrations': () => <IntegrationsPage />,
};

/** Sub-pages below a navigation item: [path, permission, page]. */
const SUB_PAGES: Array<[string, Permission, () => JSX.Element]> = [
  ['candidates/new', 'candidates:manage', () => <CreateCandidatePage />],
  ['candidates/import-zoho', 'candidates:import', () => <ImportFromZohoPage />],
  ['candidates/:candidateId', 'candidates:read', () => <CandidateDetailPage />],
  ['cases/new', 'cases:manage', () => <CreateCasePage />],
  ['cases/:caseId', 'cases:read', () => <CaseDetailPage />],
  ['cases/:caseId/documents/:documentId/review', 'documents:read', () => <ExtractionReviewPage />],
  ['cases/:caseId/preliminary-review', 'discrepancies:read', () => <PreliminaryReviewPage />],
  ['cases/:caseId/report', 'reports:read', () => <PreliminaryReportPage />],
  ['cases/:caseId/assistant', 'assistant:use', () => <CaseAssistantPage />],
  ['templates/new', 'templates:manage', () => <TemplateEditorPage />],
  ['templates/:templateId', 'templates:read', () => <TemplateDetailPage />],
  ['templates/:templateId/new-version', 'templates:manage', () => <TemplateEditorPage />],
  ['integrations/zoho', 'integrations:read', () => <ZohoPeoplePage />],
  ['integrations/zoho/callback', 'integrations:manage', () => <ZohoCallbackPage />],
];

export function AppRoutes() {
  return (
    <Routes>
      <Route path="/login" element={<LoginPage />} />
      {/* Public account pages. Emailed links carry their single-use token in the URL fragment. */}
      <Route path="/register" element={<RegisterOrganizationPage />} />
      <Route path="/forgot-password" element={<ForgotPasswordPage />} />
      <Route path="/reset-password" element={<TokenPasswordPage kind="reset" />} />
      <Route path="/activate-account" element={<TokenPasswordPage kind="activate" />} />
      {/* Candidate portal: invitation-based, separate from the staff app and its session. */}
      <Route path="/candidate/invitation/:token" element={<CandidateInvitationPage />} />
      {/* Links shared manually by HR: checked first, then the candidate chooses Continue. */}
      <Route path="/candidate/invite/:token" element={<CandidateInviteLinkPage />} />
      <Route path="/candidate" element={<CandidatePortalPage />} />
      <Route
        element={
          <RequireAuth>
            <AppShell />
          </RequireAuth>
        }
      >
        {NAV_ITEMS.map((item) => {
          const Page = PAGES[item.to];
          const element = (
            <RequirePermission permission={item.permission}>
              {Page ? <Page /> : <ModulePlaceholderPage item={item} />}
            </RequirePermission>
          );
          return item.to === '/' ? (
            <Route key={item.to} index element={element} />
          ) : (
            <Route key={item.to} path={item.to.slice(1)} element={element} />
          );
        })}
        {SUB_PAGES.map(([path, permission, Page]) => (
          <Route
            key={path}
            path={path}
            element={
              <RequirePermission permission={permission}>
                <Page />
              </RequirePermission>
            }
          />
        ))}
        {/* Earlier URL for administration: opens Users and Roles or Audit Trail. */}
        <Route path="admin" element={<AdminRedirect />} />
        <Route path="*" element={<NotFoundPage />} />
      </Route>
    </Routes>
  );
}

export function App() {
  return (
    <Providers>
      <BrowserRouter future={ROUTER_FUTURE}>
        <AppRoutes />
      </BrowserRouter>
    </Providers>
  );
}
