import { execFileSync } from 'node:child_process';
import { resolve } from 'node:path';
import { BACKEND_DIR } from './env';

/** Ensure synthetic demo users and the Candidate A/B demo cases exist (idempotent). */
export default function globalSetup(): void {
  const python = resolve(BACKEND_DIR, '.venv', process.platform === 'win32' ? 'Scripts/python.exe' : 'bin/python');
  execFileSync(python, ['-m', 'verifyai.cli', 'seed-dev'], { cwd: BACKEND_DIR, stdio: 'inherit' });
  execFileSync(python, ['-m', 'verifyai.cli', 'seed-demo-scenarios'], { cwd: BACKEND_DIR, stdio: 'inherit' });
}
