import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { Briefcase } from 'lucide-react';
import { useState } from 'react';
import { describe, expect, it, vi } from 'vitest';
import { DataTable } from './DataTable';
import { FileUploader } from './FileUploader';
import { DEFAULT_DOCUMENT_RULE, formatBytes, validateFiles } from './fileRules';
import { MetricCard } from './MetricCard';
import { LoadingState } from './Spinner';
import { EmptyState, ErrorState } from './States';
import { Timeline } from './Timeline';

const file = (name: string, type: string, size = 1024) =>
  new File([new Uint8Array(size)], name, { type });

describe('MetricCard', () => {
  it('shows label, value and definition', () => {
    render(<MetricCard label="Total Cases" value={12} description="All cases except cancelled." icon={Briefcase} />);
    expect(screen.getByRole('term')).toHaveTextContent('Total Cases');
    expect(screen.getByText('12')).toBeVisible();
    expect(screen.getByText('All cases except cancelled.')).toBeVisible();
  });

  it('marks the value busy while loading', () => {
    render(<MetricCard label="AI Processing" value={undefined} loading />);
    expect(screen.getAllByRole('definition')[0]).toHaveAttribute('aria-busy', 'true');
  });
});

describe('States and DataTable', () => {
  it('LoadingState announces status', () => {
    render(<LoadingState label="Loading queues" />);
    expect(screen.getByRole('status')).toHaveTextContent('Loading queues');
  });

  it('ErrorState is an alert with retry', async () => {
    const retry = vi.fn();
    render(<ErrorState onRetry={retry} />);
    expect(screen.getByRole('alert')).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Try again' }));
    expect(retry).toHaveBeenCalledOnce();
  });

  it('EmptyState shows title and description', () => {
    render(<EmptyState title="No cases" description="Nothing to review." />);
    expect(screen.getByText('No cases')).toBeVisible();
  });

  it('DataTable has a caption and column headers', () => {
    render(
      <DataTable
        caption="Cases"
        rows={[{ id: '1', ref: 'BGV-1' }]}
        rowKey={(r) => r.id}
        columns={[{ key: 'ref', header: 'Case', render: (r) => r.ref }]}
      />,
    );
    const table = screen.getByRole('table', { name: 'Cases' });
    expect(within(table).getByRole('columnheader', { name: 'Case' })).toBeInTheDocument();
    expect(within(table).getByRole('cell', { name: 'BGV-1' })).toBeInTheDocument();
  });
});

describe('FileUploader', () => {
  it('validateFiles accepts allowed types and rejects wrong type, oversize, empty and spoofed extension', () => {
    const { accepted, rejected } = validateFiles(
      [
        file('letter.pdf', 'application/pdf'),
        file('photo.JPG', 'image/jpeg'),
        file('script.exe', 'application/x-msdownload'),
        file('huge.pdf', 'application/pdf', DEFAULT_DOCUMENT_RULE.maxSizeBytes + 1),
        file('empty.png', 'image/png', 0),
        file('fake.pdf', 'image/png'),
      ],
      DEFAULT_DOCUMENT_RULE,
    );
    expect(accepted.map((f) => f.name)).toEqual(['letter.pdf', 'photo.JPG']);
    expect(rejected.map((r) => r.name)).toEqual(['script.exe', 'huge.pdf', 'empty.png', 'fake.pdf']);
  });

  it('formats sizes', () => {
    expect(formatBytes(10 * 1024 * 1024)).toBe('10.0 MB');
  });

  function Harness() {
    const [files, setFiles] = useState<File[]>([]);
    return <FileUploader label="Upload experience letter" files={files} onFilesChange={setFiles} />;
  }

  it('lists accepted files, reports rejected ones and allows removal', async () => {
    const { container } = render(<Harness />);
    const button = screen.getByRole('button', { name: 'Choose files' });
    expect(button).toHaveAccessibleDescription(/Upload experience letter/);
    const input = container.querySelector('input[type="file"]') as HTMLInputElement;
    expect(input).toHaveAttribute('tabindex', '-1');

    await userEvent.upload(input, [file('letter.pdf', 'application/pdf')], { applyAccept: false });
    expect(within(screen.getByRole('list', { name: 'Selected files' })).getByText('letter.pdf')).toBeVisible();

    await userEvent.upload(input, [file('virus.exe', 'application/x-msdownload')], { applyAccept: false });
    expect(screen.getByRole('alert')).toHaveTextContent('virus.exe: File type not allowed');

    await userEvent.click(screen.getByRole('button', { name: 'Remove letter.pdf' }));
    expect(screen.queryByRole('list', { name: 'Selected files' })).not.toBeInTheDocument();
  });
});

describe('Timeline', () => {
  it('renders an ordered, labelled list and marks AI events', () => {
    render(
      <Timeline
        label="Case activity"
        items={[
          { id: '1', title: 'Case created', timestamp: '2026-11-01T10:00:00Z', actorType: 'USER', actorName: 'HR' },
          { id: '2', title: 'Fields extracted', timestamp: '2026-11-02T10:00:00Z', actorType: 'AI' },
        ]}
      />,
    );
    const list = screen.getByRole('list', { name: 'Case activity' });
    expect(within(list).getAllByRole('listitem')).toHaveLength(2);
    expect(within(list).getByText('AI', { selector: 'span' })).toBeInTheDocument();
    expect(list.querySelector('time')).toHaveAttribute('dateTime', '2026-11-01T10:00:00Z');
  });
});

describe('DataTable paging', () => {
  const rows = Array.from({ length: 60 }, (_, i) => ({ id: `r${i + 1}`, name: `Row ${i + 1}` }));
  const columns = [{ key: 'name', header: 'Name', render: (r: { name: string }) => r.name, nowrap: true }];

  it('shows 25 rows per page with previous/next controls', async () => {
    render(<DataTable caption="Paged rows" columns={columns} rows={rows} rowKey={(r) => r.id} />);
    const table = screen.getByRole('table', { name: 'Paged rows' });
    expect(within(table).getAllByRole('row')).toHaveLength(26); // header + 25
    expect(screen.getByText('Showing 1–25 of 60')).toBeVisible();
    expect(screen.getByRole('button', { name: /Previous/ })).toBeDisabled();
    await userEvent.click(screen.getByRole('button', { name: /Next/ }));
    await userEvent.click(screen.getByRole('button', { name: /Next/ }));
    expect(screen.getByText('Showing 51–60 of 60')).toBeVisible();
    expect(screen.getByText('Page 3 of 3')).toBeVisible();
    expect(screen.getByRole('button', { name: /Next/ })).toBeDisabled();
    expect(within(table).getByText('Row 60').closest('td')).toHaveClass('whitespace-nowrap');
  });

  it('hides paging for short lists or when disabled', () => {
    const { rerender } = render(<DataTable caption="Short" columns={columns} rows={rows.slice(0, 5)} rowKey={(r) => r.id} />);
    expect(screen.queryByRole('navigation', { name: 'Short pages' })).not.toBeInTheDocument();
    rerender(<DataTable caption="Short" columns={columns} rows={rows} rowKey={(r) => r.id} pageSize={0} />);
    expect(within(screen.getByRole('table')).getAllByRole('row')).toHaveLength(61);
  });
});
