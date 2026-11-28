import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it } from 'vitest';
import { AppRoutes } from '../../app/App';
import { axeViolations, ME_ANALYST, ME_AUDITOR, renderWithProviders, signedInAs } from '../../test/utils';
import type { Me } from '../auth/types';
import type { Template, TemplateDetail } from './api';

const REGIONS = [
  { label: 'Company emblem', kind: 'LOGO' as const, x: 0.7, y: 0.01, w: 0.25, h: 0.07 },
  { label: 'Company seal', kind: 'STAMP' as const, x: 0.61, y: 0.65, w: 0.2, h: 0.15 },
];

const T: TemplateDetail = {
  id: 't2',
  template_key: 'k1',
  version_no: 2,
  version_count: 2,
  name: 'Northwind experience letter',
  document_type: 'EXPERIENCE_LETTER',
  document_label: 'Experience letter',
  issuer_name: 'Northwind Analytics (SYNTHETIC)',
  source: 'SYNTHETIC_DEMO',
  source_label: 'Synthetic template created for demonstration',
  source_note: 'Demo sample',
  status: 'ACTIVE',
  image_url: '/api/v1/templates/t2/image',
  image_width: 918,
  image_height: 1188,
  regions: REGIONS,
  expected_labels: ['Employee Name', 'Employee ID'],
  fonts: ['Helvetica'],
  created_by_name: 'Synthetic Analyst',
  created_at: '2026-11-25T10:00:00Z',
  retired_at: null,
  versions: [],
};
const V2: Template = { ...T };
delete (V2 as Partial<TemplateDetail>).versions;
T.versions = [V2, { ...V2, id: 't1', version_no: 1, status: 'RETIRED', retired_at: '2026-11-25T10:00:00Z' }];

const ANALYSIS = {
  image_data_url: 'data:image/png;base64,iVBORw0KGgo=',
  width: 918,
  height: 1188,
  has_text_layer: true,
  suggested_labels: ['Employee Name', 'Employee ID', 'Designation'],
  fonts: ['Helvetica'],
  suggested_regions: [{ label: 'QR code', kind: 'QR_CODE', x: 0.82, y: 0.81, w: 0.1, h: 0.08 }],
};

describe('Reference templates', { timeout: 30000 }, () => {
  it('lists templates with source, version and status', async () => {
    signedInAs(ME_ANALYST as Me, { '/templates': { status: 200, body: [T] } });
    const { container } = renderWithProviders(<AppRoutes />, { route: '/templates' });
    const table = await screen.findByRole('table', { name: 'Reference templates' });
    expect(within(table).getByRole('link', { name: 'Northwind experience letter' })).toHaveAttribute('href', '/templates/t2');
    expect(within(table).getByText('v2 (2 versions)')).toBeVisible();
    expect(within(table).getByText('Synthetic template created for demonstration')).toBeVisible();
    expect(screen.getByRole('link', { name: 'Add template' })).toHaveAttribute('href', '/templates/new');
    expect(screen.getByText(/never obtained from government websites or systems/)).toBeVisible();
    expect(await axeViolations(container)).toEqual([]);
  });

  it('is read-only for auditors and explains an empty list', async () => {
    signedInAs(ME_AUDITOR as Me, { '/templates': { status: 200, body: [] } });
    renderWithProviders(<AppRoutes />, { route: '/templates' });
    expect(await screen.findByText('No reference templates yet')).toBeVisible();
    expect(screen.queryByRole('link', { name: 'Add template' })).toBeNull();
    expect(screen.getByText(/Adding and retiring them is done by administrators and BGV analysts/)).toBeVisible();
  });

  it('shows a template with its areas, labels and versions, and retires it', async () => {
    const spy = signedInAs(ME_ANALYST as Me, {
      '/templates/t2': { status: 200, body: T },
      'POST /templates/t2/retire': { status: 200, body: { ...T, status: 'RETIRED' } },
    });
    const { container } = renderWithProviders(<AppRoutes />, { route: '/templates/t2' });
    expect(await screen.findByRole('heading', { name: 'Northwind experience letter', level: 1 })).toBeVisible();
    expect(screen.getByRole('img', { name: /Reference page of Northwind experience letter, version 2/ })).toHaveAttribute('src', T.image_url);
    const areas = screen.getByRole('list', { name: 'Comparison areas' });
    expect(within(areas).getAllByRole('listitem')).toHaveLength(2);
    expect(screen.getByRole('button', { name: 'Company seal (Stamp or seal)' })).toBeVisible();
    expect(screen.getByText('Employee ID')).toBeVisible();
    expect(screen.getByRole('table', { name: 'Versions of Northwind experience letter' })).toBeVisible();
    expect(screen.getByRole('link', { name: 'New version' })).toHaveAttribute('href', '/templates/t2/new-version');
    expect(await axeViolations(container)).toEqual([]);
    await userEvent.click(screen.getByRole('button', { name: 'Retire' }));
    await userEvent.click(await screen.findByRole('button', { name: 'Retire template' }));
    await waitFor(() => expect(spy.mock.calls.some(([u, i]) => String(u).endsWith('/templates/t2/retire') && i?.method === 'POST')).toBe(true));
  });

  it('creates a template from a sample: suggestions, areas, required source confirmation', async () => {
    const spy = signedInAs(ME_ANALYST as Me, {
      'POST /templates/analyze': { status: 200, body: ANALYSIS },
      'POST /templates': { status: 201, body: { ...T, id: 't9', version_no: 1 } },
      '/templates/t9': { status: 200, body: { ...T, id: 't9', version_no: 1 } },
    });
    renderWithProviders(<AppRoutes />, { route: '/templates/new' });
    expect(await screen.findByRole('heading', { name: 'Add reference template', level: 1 })).toBeVisible();
    const sample = new File(['%PDF-1.4 synthetic'], 'northwind-sample.pdf', { type: 'application/pdf' });
    expect(screen.getByRole('button', { name: 'Choose files' })).toHaveAccessibleDescription(/Sample file/);
    await userEvent.upload(document.querySelector('input[type="file"]') as HTMLInputElement, sample);
    // Suggestions from the sample: printed labels and the code position.
    expect(await screen.findByText(/3 printed label\(s\) suggested/)).toBeVisible();
    expect(screen.getByLabelText('Expected labels')).toHaveValue('Employee Name\nEmployee ID\nDesignation');
    const marked = screen.getByRole('list', { name: 'Marked areas' });
    expect(within(marked).getAllByRole('listitem')).toHaveLength(1);
    // Keyboard alternative to drawing.
    await userEvent.selectOptions(screen.getByLabelText('Type of the next area'), 'STAMP');
    await userEvent.click(screen.getByRole('button', { name: 'Add area without drawing' }));
    expect(within(marked).getAllByRole('listitem')).toHaveLength(2);
    expect(screen.getByLabelText('Area 2 name')).toHaveValue('Stamp 1');

    await userEvent.type(screen.getByLabelText(/Template name/), 'Northwind experience letter');
    await userEvent.click(screen.getByRole('button', { name: 'Save template' }));
    expect(await screen.findByText('Confirm where the sample comes from.')).toBeVisible();
    expect(spy.mock.calls.some(([u, i]) => String(u).endsWith('/api/v1/templates') && i?.method === 'POST')).toBe(false);

    await userEvent.click(screen.getByLabelText(/not obtained from a government website or system/));
    await userEvent.click(screen.getByRole('button', { name: 'Save template' }));
    await waitFor(() => expect(spy.mock.calls.some(([u, i]) => String(u).endsWith('/api/v1/templates') && i?.method === 'POST')).toBe(true));
    const call = spy.mock.calls.find(([u, i]) => String(u).endsWith('/api/v1/templates') && i?.method === 'POST');
    const body = call?.[1]?.body as FormData;
    const meta = JSON.parse(String(body.get('metadata')));
    expect(meta).toMatchObject({
      name: 'Northwind experience letter',
      document_type: 'EXPERIENCE_LETTER',
      not_from_government_source: true,
      expected_labels: ['Employee Name', 'Employee ID', 'Designation'],
    });
    expect(meta.regions.map((r: { kind: string }) => r.kind)).toEqual(['QR_CODE', 'STAMP']);
    expect(body.get('file')).toBeInstanceOf(File);
    expect(await screen.findByRole('heading', { name: 'Northwind experience letter', level: 1 })).toBeVisible();
  });

  it('prefills a new version from the current one', async () => {
    signedInAs(ME_ANALYST as Me, { '/templates/t2': { status: 200, body: T } });
    renderWithProviders(<AppRoutes />, { route: '/templates/t2/new-version' });
    expect(await screen.findByRole('heading', { name: 'New version of Northwind experience letter', level: 1 })).toBeVisible();
    expect(screen.getByLabelText(/Template name/)).toHaveValue('Northwind experience letter');
    expect(screen.getByLabelText('Document type')).toBeDisabled();
    expect(within(screen.getByRole('list', { name: 'Marked areas' })).getAllByRole('listitem')).toHaveLength(2);
    expect(screen.getByText(/A new version needs a new sample/)).toBeVisible();
  });

  it('keeps HR away from templates', async () => {
    const { ME_HR } = await import('../../test/utils');
    signedInAs(ME_HR as Me);
    renderWithProviders(<AppRoutes />, { route: '/templates' });
    expect(await screen.findByText('You do not have access to this page')).toBeVisible();
    expect(screen.queryByRole('table', { name: 'Reference templates' })).toBeNull();
  });
});
