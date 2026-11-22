import { Link } from 'react-router-dom';
import { EmptyState } from '../design-system';

export function NotFoundPage() {
  return (
    <div className="flex flex-col items-center">
      <EmptyState title="Page not found" description="The page you requested does not exist." />
      <Link to="/" className="focus-ring rounded-md text-button text-blue underline">
        Go to dashboard
      </Link>
    </div>
  );
}
