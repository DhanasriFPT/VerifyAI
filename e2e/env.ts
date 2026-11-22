import { readFileSync } from 'node:fs';
import { dirname, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

export const ROOT = resolve(dirname(fileURLToPath(import.meta.url)), '..');
export const BACKEND_DIR = resolve(ROOT, 'backend');
export const FRONTEND_DIR = resolve(ROOT, 'frontend');

/** Read a key from the environment, falling back to backend/.env (git-ignored). */
export function backendEnv(key: string): string {
  if (process.env[key]) return process.env[key] as string;
  const line = readFileSync(resolve(BACKEND_DIR, '.env'), 'utf8')
    .split(/\r?\n/)
    .find((l) => l.trim().startsWith(`${key}=`));
  const value = line?.split('=').slice(1).join('=').trim();
  if (!value) throw new Error(`${key} is not configured (environment or backend/.env)`);
  return value;
}

/** Synthetic demo accounts created by `python -m verifyai.cli seed-dev`. */
export const DEMO = {
  adminA: 'admin@demo-a.example.com',
  hrA: 'hr@demo-a.example.com',
  auditorA: 'auditor@demo-a.example.com',
  adminB: 'admin@demo-b.example.com',
};
