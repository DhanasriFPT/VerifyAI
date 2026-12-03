import { Alert } from '../../design-system';
import type { ReportContent } from './api';

/** Shown on reports whose values no person has checked. */
export function AutomaticReviewNotice({ review }: { review: NonNullable<ReportContent['automatic_review']> }) {
  return (
    <Alert tone="warning" title="Values accepted automatically">
      <p>{review.notice}</p>
      <p>{review.accepted} value(s) accepted automatically.</p>
      {review.unclear.length > 0 && (
        <>
          <p>Could not be read clearly, so not used:</p>
          <ul className="list-inside list-disc">
            {review.unclear.map((u, i) => (
              <li key={i}>{u.document_ref ? `${u.document_ref} · ${u.field}` : u.field}</li>
            ))}
          </ul>
        </>
      )}
    </Alert>
  );
}
