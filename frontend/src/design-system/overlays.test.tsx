import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { useState } from 'react';
import { describe, expect, it } from 'vitest';
import { Button } from './Button';
import { Drawer, Modal } from './Overlay';
import { Tabs } from './Tabs';

function ModalHarness({ drawer = false }: { drawer?: boolean }) {
  const [open, setOpen] = useState(false);
  const Overlay = drawer ? Drawer : Modal;
  return (
    <>
      <Button onClick={() => setOpen(true)}>Open</Button>
      <Overlay
        open={open}
        onOpenChange={setOpen}
        title="Request clarification"
        description="The candidate will be notified."
        footer={<Button onClick={() => setOpen(false)}>Send</Button>}
      >
        <input aria-label="Message" />
      </Overlay>
    </>
  );
}

describe.each([
  ['Modal', false],
  ['Drawer', true],
])('%s', (_name, drawer) => {
  it('opens as a labelled modal dialog, traps focus, closes on Escape and restores focus', async () => {
    render(<ModalHarness drawer={drawer} />);
    const trigger = screen.getByRole('button', { name: 'Open' });
    await userEvent.click(trigger);

    const dialog = await screen.findByRole('dialog', { name: 'Request clarification' });
    expect(dialog).toHaveAccessibleDescription('The candidate will be notified.');
    expect(dialog.contains(document.activeElement)).toBe(true);

    await userEvent.keyboard('{Escape}');
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());
    await waitFor(() => expect(trigger).toHaveFocus());
  });

  it('closes from the labelled close button', async () => {
    render(<ModalHarness drawer={drawer} />);
    await userEvent.click(screen.getByRole('button', { name: 'Open' }));
    await userEvent.click(await screen.findByRole('button', { name: 'Close' }));
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());
  });
});

describe('Tabs', () => {
  const items = [
    { value: 'mine', label: 'My queue', count: 2, content: <p>Mine panel</p> },
    { value: 'unassigned', label: 'Unassigned', count: 0, content: <p>Unassigned panel</p> },
  ];

  it('renders a labelled tablist with counts and the first panel', () => {
    render(<Tabs label="Analyst queues" items={items} />);
    expect(screen.getByRole('tablist', { name: 'Analyst queues' })).toBeInTheDocument();
    expect(screen.getByRole('tab', { name: 'My queue 2' })).toHaveAttribute('aria-selected', 'true');
    expect(screen.getByRole('tabpanel')).toHaveTextContent('Mine panel');
  });

  it('switches with arrow keys', async () => {
    render(<Tabs label="Analyst queues" items={items} />);
    screen.getByRole('tab', { name: 'My queue 2' }).focus();
    await userEvent.keyboard('{ArrowRight}');
    expect(screen.getByRole('tab', { name: 'Unassigned 0' })).toHaveAttribute('aria-selected', 'true');
    expect(screen.getByRole('tabpanel')).toHaveTextContent('Unassigned panel');
  });
});
