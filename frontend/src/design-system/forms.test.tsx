import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { useState } from 'react';
import { describe, expect, it, vi } from 'vitest';
import { axeViolations } from '../test/utils';
import { Button } from './Button';
import { Checkbox } from './Checkbox';
import { Input } from './Input';
import { PasswordInput } from './PasswordInput';
import { RadioGroup } from './RadioGroup';
import { Select } from './Select';
import { Textarea } from './Textarea';

describe('Input / Select / Textarea', () => {
  it('Input associates label, hint and error', () => {
    render(<Input label="Email" hint="Work email" error="Enter a valid email address" required />);
    const input = screen.getByLabelText(/Email/);
    expect(input).toHaveAttribute('aria-invalid', 'true');
    expect(input).toBeRequired();
    expect(input).toHaveAccessibleDescription('Work email Enter a valid email address');
  });

  it('Select renders options and a placeholder', async () => {
    const onChange = vi.fn();
    render(
      <Select
        label="Document type"
        placeholder="Choose a type"
        options={[
          { value: 'EXPERIENCE_LETTER', label: 'Experience letter' },
          { value: 'PAYSLIP', label: 'Payslip' },
        ]}
        onChange={onChange}
      />,
    );
    const select = screen.getByLabelText('Document type');
    await userEvent.selectOptions(select, 'PAYSLIP');
    expect(select).toHaveValue('PAYSLIP');
    expect(screen.getByRole('option', { name: 'Choose a type' })).toBeInTheDocument();
  });

  it('Textarea accepts text and shows errors', async () => {
    render(<Textarea label="Clarification" error="Required" />);
    const area = screen.getByLabelText('Clarification');
    await userEvent.type(area, 'Joining date differs');
    expect(area).toHaveValue('Joining date differs');
    expect(area).toHaveAccessibleDescription('Required');
  });
});

describe('PasswordInput', () => {
  it('is hidden by default and the eye button shows and hides it without submitting', async () => {
    const onSubmit = vi.fn();
    const { container } = render(
      <form onSubmit={onSubmit}>
        <PasswordInput label="New password" />
        <PasswordInput label="Confirm new password" />
      </form>,
    );
    const input = screen.getByLabelText('New password');
    await userEvent.type(input, 'synthetic-pass');
    expect(input).toHaveAttribute('type', 'password');
    await userEvent.click(screen.getByRole('button', { name: 'Show new password' }));
    expect(input).toHaveAttribute('type', 'text');
    expect(input).toHaveValue('synthetic-pass');
    // Each field is controlled separately.
    expect(screen.getByLabelText('Confirm new password')).toHaveAttribute('type', 'password');
    expect(await axeViolations(container)).toEqual([]);
    await userEvent.click(screen.getByRole('button', { name: 'Hide new password' }));
    expect(input).toHaveAttribute('type', 'password');
    expect(onSubmit).not.toHaveBeenCalled();
  });
});

describe('Checkbox and RadioGroup', () => {
  it('Checkbox toggles via its label and links its description', async () => {
    render(<Checkbox label="I have read the notice" description="Version 1.0" />);
    const box = screen.getByRole('checkbox', { name: 'I have read the notice' });
    await userEvent.click(screen.getByText('I have read the notice'));
    expect(box).toBeChecked();
    expect(box).toHaveAccessibleDescription('Version 1.0');
  });

  it('RadioGroup is a labelled group with single selection', async () => {
    function Harness() {
      const [v, setV] = useState<string>();
      return (
        <RadioGroup
          legend="Consent"
          name="consent"
          value={v}
          onChange={setV}
          options={[
            { value: 'agree', label: 'I agree' },
            { value: 'refuse', label: 'I do not agree' },
          ]}
        />
      );
    }
    render(<Harness />);
    expect(screen.getByRole('group', { name: 'Consent' })).toBeInTheDocument();
    await userEvent.click(screen.getByLabelText('I agree'));
    await userEvent.click(screen.getByLabelText('I do not agree'));
    expect(screen.getByLabelText('I do not agree')).toBeChecked();
    expect(screen.getByLabelText('I agree')).not.toBeChecked();
  });
});

describe('Button', () => {
  it('is disabled and busy while loading', () => {
    render(<Button loading>Save</Button>);
    const btn = screen.getByRole('button', { name: 'Save' });
    expect(btn).toBeDisabled();
    expect(btn).toHaveAttribute('aria-busy', 'true');
  });
});

it('a form built from these controls has no axe violations', async () => {
  const { container } = render(
    <form>
      <Input label="Full name" />
      <Select label="Role" options={[{ value: 'a', label: 'A' }]} />
      <Textarea label="Notes" />
      <Checkbox label="Confirm" />
      <RadioGroup legend="Choice" name="c" value="x" onChange={() => {}} options={[{ value: 'x', label: 'X' }]} />
      <Button type="submit">Submit</Button>
    </form>,
  );
  expect(await axeViolations(container)).toEqual([]);
});
