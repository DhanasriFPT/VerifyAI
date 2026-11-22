/** File-selection rules shared by FileUploader and its callers (UX checks only). */

export interface FileRule {
  /** MIME type to extension(s) allowed, e.g. { 'application/pdf': ['.pdf'] }. */
  accept: Record<string, string[]>;
  maxSizeBytes: number;
  maxFiles?: number;
}

export interface RejectedFile {
  name: string;
  reason: string;
}

export const DEFAULT_DOCUMENT_RULE: FileRule = {
  accept: {
    'application/pdf': ['.pdf'],
    'image/jpeg': ['.jpg', '.jpeg'],
    'image/png': ['.png'],
  },
  maxSizeBytes: 10 * 1024 * 1024,
  maxFiles: 10,
};

export function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(0)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

/** Client-side checks are for user feedback only; the server re-validates every file. */
export function validateFiles(files: File[], rule: FileRule, alreadySelected = 0) {
  const accepted: File[] = [];
  const rejected: RejectedFile[] = [];
  const allowedExt = Object.values(rule.accept).flat();
  const label = allowedExt.map((e) => e.replace('.', '').toUpperCase()).join(', ');
  for (const file of files) {
    const dot = file.name.lastIndexOf('.');
    const ext = dot > 0 ? file.name.slice(dot).toLowerCase() : '';
    const extsForType = rule.accept[file.type];
    if (!extsForType || !extsForType.includes(ext)) {
      rejected.push({ name: file.name, reason: `File type not allowed. Allowed: ${label}.` });
    } else if (file.size > rule.maxSizeBytes) {
      rejected.push({ name: file.name, reason: `File is larger than ${formatBytes(rule.maxSizeBytes)}.` });
    } else if (file.size === 0) {
      rejected.push({ name: file.name, reason: 'File is empty.' });
    } else if (rule.maxFiles !== undefined && alreadySelected + accepted.length >= rule.maxFiles) {
      rejected.push({ name: file.name, reason: `No more than ${rule.maxFiles} files can be added.` });
    } else {
      accepted.push(file);
    }
  }
  return { accepted, rejected, allowedLabel: label };
}
