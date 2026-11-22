import { ShieldCheck } from 'lucide-react';
import type { ReactNode } from 'react';

/** Centered card layout shared by sign-in, registration and password/account-link pages. */
export function AuthLayout({
  title,
  subtitle = 'AI-assisted preliminary background verification',
  children,
  below,
  wide = false,
}: {
  title: string;
  subtitle?: string;
  children: ReactNode;
  below?: ReactNode;
  wide?: boolean;
}) {
  return (
    <main className="flex min-h-screen items-center justify-center bg-canvas px-4 py-8">
      <div className={wide ? 'w-full max-w-lg' : 'w-full max-w-md'}>
        <div className="mb-6 flex flex-col items-center text-center">
          <span className="mb-3 inline-flex h-12 w-12 items-center justify-center rounded-lg bg-navy text-white">
            <ShieldCheck aria-hidden="true" width={28} height={28} />
          </span>
          <h1 className="text-section text-ink">{title}</h1>
          <p className="mt-1 text-body text-ink-secondary">{subtitle}</p>
        </div>
        <div className="rounded-lg border border-border bg-card p-6 shadow-card">{children}</div>
        {below}
        <p className="mt-6 text-center text-meta text-ink-secondary">
          Preliminary review only. VerifyAI does not replace authoritative verification sources
          or make hiring decisions.
        </p>
      </div>
    </main>
  );
}
