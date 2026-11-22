import { ShieldCheck } from 'lucide-react';
import type { ReactNode } from 'react';

/** Minimal chrome for the candidate portal (no staff navigation). */
export function PortalFrame({
  organization,
  reference,
  actions,
  children,
}: {
  organization?: string;
  reference?: string;
  actions?: ReactNode;
  children: ReactNode;
}) {
  return (
    <div className="min-h-screen bg-canvas">
      <header className="bg-navy text-white">
        <div className="mx-auto flex max-w-4xl flex-wrap items-center justify-between gap-3 px-4 py-3">
          <div className="flex items-center gap-2">
            <ShieldCheck aria-hidden="true" width={24} height={24} />
            <span className="text-card-title">VerifyAI</span>
            {organization && <span className="text-meta text-white/90">for {organization}</span>}
          </div>
          <div className="flex items-center gap-3">
            {reference && <span className="text-meta text-white/90">Reference {reference}</span>}
            {actions}
          </div>
        </div>
      </header>
      <main className="mx-auto max-w-4xl px-4 py-8">{children}</main>
    </div>
  );
}
