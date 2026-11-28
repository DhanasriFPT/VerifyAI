import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { apiFetch } from '../../lib/api';

/** Mirrors backend modules/templates (internal reference templates; never a verdict). */
export const REGION_KINDS = ['LOGO', 'LABEL', 'FIELD', 'STAMP', 'SIGNATURE', 'QR_CODE', 'OTHER'] as const;
export type RegionKind = (typeof REGION_KINDS)[number];

export const REGION_KIND_LABEL: Record<RegionKind, string> = {
  LOGO: 'Logo',
  LABEL: 'Printed label',
  FIELD: 'Field value (presence only)',
  STAMP: 'Stamp or seal',
  SIGNATURE: 'Signature (presence only)',
  QR_CODE: 'QR code / barcode position',
  OTHER: 'Other fixed area',
};

/** Outline colour of each area type (Tailwind tokens of the fixed palette). */
export const KIND_STYLE: Record<RegionKind, string> = {
  LOGO: 'border-blue text-blue',
  LABEL: 'border-ink-secondary text-ink-secondary',
  FIELD: 'border-status-review text-status-review',
  STAMP: 'border-teal text-teal',
  SIGNATURE: 'border-navy text-navy',
  QR_CODE: 'border-ink text-ink',
  OTHER: 'border-ink-secondary text-ink-secondary',
};

export const SOURCES = ['SYNTHETIC_DEMO', 'ORGANIZATION_SUPPLIED', 'ISSUER_SUPPLIED_WITH_PERMISSION', 'INTERNAL_APPROVED_SAMPLE'] as const;
export type TemplateSource = (typeof SOURCES)[number];

export const SOURCE_LABEL: Record<TemplateSource, string> = {
  SYNTHETIC_DEMO: 'Synthetic template created for demonstration',
  ORGANIZATION_SUPPLIED: 'Supplied voluntarily by our organisation',
  ISSUER_SUPPLIED_WITH_PERMISSION: "Supplied by the candidate's organisation, with permission",
  INTERNAL_APPROVED_SAMPLE: 'Internally approved sample document',
};

export interface Region {
  label: string;
  kind: RegionKind;
  x: number;
  y: number;
  w: number;
  h: number;
}

export interface Template {
  id: string;
  template_key: string;
  version_no: number;
  version_count: number;
  name: string;
  document_type: string;
  document_label: string;
  issuer_name: string | null;
  source: TemplateSource;
  source_label: string;
  source_note: string | null;
  status: 'ACTIVE' | 'RETIRED';
  image_url: string;
  image_width: number;
  image_height: number;
  regions: Region[];
  expected_labels: string[];
  fonts: string[];
  created_by_name: string | null;
  created_at: string;
  retired_at: string | null;
}

export interface TemplateDetail extends Template {
  versions: Template[];
}

export interface SampleAnalysis {
  image_data_url: string;
  width: number;
  height: number;
  has_text_layer: boolean;
  suggested_labels: string[];
  fonts: string[];
  suggested_regions: Region[];
}

export interface TemplateInput {
  name: string;
  document_type: string;
  issuer_name: string | null;
  source: TemplateSource;
  source_note: string | null;
  not_from_government_source: boolean;
  regions: Region[];
  expected_labels: string[];
  template_key?: string;
}

export function useTemplates(includeRetired: boolean) {
  return useQuery({
    queryKey: ['templates', { includeRetired }],
    queryFn: ({ signal }) => apiFetch<Template[]>(`/templates${includeRetired ? '?include_retired=true' : ''}`, { signal }),
  });
}

export function useTemplate(id: string | undefined) {
  return useQuery({
    queryKey: ['templates', 'detail', id],
    queryFn: ({ signal }) => apiFetch<TemplateDetail>(`/templates/${id}`, { signal }),
    enabled: Boolean(id),
  });
}

export function useAnalyzeSample() {
  return useMutation({
    mutationFn: (file: File) => {
      const body = new FormData();
      body.append('file', file);
      return apiFetch<SampleAnalysis>('/templates/analyze', {
        method: 'POST',
        body,
      });
    },
  });
}

export function useCreateTemplate() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ file, input }: { file: File; input: TemplateInput }) => {
      const body = new FormData();
      body.append('file', file);
      body.append('metadata', JSON.stringify(input));
      return apiFetch<TemplateDetail>('/templates', { method: 'POST', body });
    },
    onSuccess: () => void qc.invalidateQueries({ queryKey: ['templates'] }),
  });
}

export function useRetireTemplate() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: string) => apiFetch<TemplateDetail>(`/templates/${id}/retire`, { method: 'POST' }),
    onSuccess: () => void qc.invalidateQueries({ queryKey: ['templates'] }),
  });
}
