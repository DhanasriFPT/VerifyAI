import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { useState } from 'react';
import { MemoryRouter } from 'react-router-dom';
import { describe, expect, it, vi } from 'vitest';
import { axeViolations } from '../test/utils';
import { ToastProvider } from './Toast';
import { useToast } from './toastContext';
import { ConfirmDialog, MiniProgress, ProgressTracker, SearchInput, StatCard } from './Toolkit';
import { Briefcase } from 'lucide-react';

const STEPS = [{ label: 'One' }, { label: 'Two' }, { label: 'Three' }];

describe('ProgressTracker', () => {
  it('marks done, current and not-started steps in text, not colour alone', () => {
    render(<ProgressTracker steps={STEPS} current={1} label="Demo progress" />);
    const list = screen.getByRole('list', { name: 'Demo progress' });
    const items = within(list).getAllByRole('listitem');
    expect(items[0]).toHaveTextContent('One (Done)');
    expect(items[1]).toHaveTextContent('Two (Current step)');
    expect(items[1]).toHaveAttribute('aria-current', 'step');
    expect(items[2]).toHaveTextContent('Three (Not started)');
    expect(screen.getByText('Step 2 of 3 · Two')).toBeInTheDocument(); // compact phone summary
  });

  it('shows the first step as "Next" when nothing has started', () => {
    render(<ProgressTracker steps={STEPS} current={0} notStarted label="Demo progress" />);
    expect(screen.getAllByRole('listitem')[0]).toHaveTextContent('One (Next)');
  });

  it('MiniProgress states the count for screen readers', () => {
    render(<MiniProgress done={2} total={7} label="2 of 7" />);
    expect(screen.getByText('steps complete')).toBeInTheDocument();
    expect(screen.getByText(/2\/7/)).toBeInTheDocument();
  });
});

describe('SearchInput', () => {
  it('submits the trimmed value and can be cleared', async () => {
    const onSearch = vi.fn();
    render(<SearchInput label="Search cases" value="" onSearch={onSearch} />);
    await userEvent.type(screen.getByLabelText('Search cases'), '  rahul  ');
    await userEvent.click(screen.getByRole('button', { name: 'Search' }));
    expect(onSearch).toHaveBeenLastCalledWith('rahul');
    await userEvent.click(screen.getByRole('button', { name: 'Clear search' }));
    expect(onSearch).toHaveBeenLastCalledWith('');
    expect(screen.getByLabelText('Search cases')).toHaveValue('');
  });
});

describe('StatCard', () => {
  it('is a labelled shortcut when it has a destination, and never invents a value', () => {
    const { container } = render(
      <MemoryRouter>
        <StatCard label="Review required" value={3} icon={Briefcase} to="/cases?outcome=REVIEW_REQUIRED" />
        <StatCard label="Unavailable" value={null} icon={Briefcase} />
      </MemoryRouter>,
    );
    expect(screen.getByRole('link', { name: 'Review required: 3. View cases' })).toHaveAttribute('href', '/cases?outcome=REVIEW_REQUIRED');
    expect(screen.getByText('-')).toBeInTheDocument();
    return axeViolations(container).then((v) => expect(v).toEqual([]));
  });
});

function ToastDemo() {
  const toast = useToast();
  return (
    <button type="button" onClick={() => toast.success('Case created', 'BGV-2026-00001')}>
      Create
    </button>
  );
}

describe('Toast', () => {
  it('announces a success message that can be dismissed', async () => {
    render(
      <ToastProvider>
        <ToastDemo />
      </ToastProvider>,
    );
    await userEvent.click(screen.getByRole('button', { name: 'Create' }));
    const region = screen.getByRole('region', { name: 'Status messages' });
    expect(region).toHaveAttribute('aria-live', 'polite');
    expect(within(region).getByText('Case created')).toBeVisible();
    await userEvent.click(within(region).getByRole('button', { name: 'Dismiss notification' }));
    expect(within(region).queryByText('Case created')).toBeNull();
  });

  it('does nothing outside a provider', async () => {
    render(<ToastDemo />);
    await userEvent.click(screen.getByRole('button', { name: 'Create' }));
    expect(screen.queryByText('Case created')).toBeNull();
  });
});

function ConfirmDemo({ onConfirm }: { onConfirm: () => void }) {
  const [open, setOpen] = useState(true);
  return (
    <ConfirmDialog open={open} onOpenChange={setOpen} title="Revoke link?" confirmLabel="Revoke" onConfirm={onConfirm}>
      The link stops working.
    </ConfirmDialog>
  );
}

describe('ConfirmDialog', () => {
  it('confirms or cancels', async () => {
    const onConfirm = vi.fn();
    render(<ConfirmDemo onConfirm={onConfirm} />);
    const dialog = screen.getByRole('dialog', { name: 'Revoke link?' });
    await userEvent.click(within(dialog).getByRole('button', { name: 'Revoke' }));
    expect(onConfirm).toHaveBeenCalledOnce();
    await userEvent.click(within(dialog).getByRole('button', { name: 'Cancel' }));
    expect(screen.queryByRole('dialog')).toBeNull();
  });
});
