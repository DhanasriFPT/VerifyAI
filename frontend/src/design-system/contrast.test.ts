import { describe, expect, it } from 'vitest';
import config from '../../tailwind.config';

/** WCAG 2.x relative luminance and contrast ratio. */
function luminance(hex: string): number {
  const v = hex.replace('#', '');
  const channel = (i: number) => parseInt(v.slice(i, i + 2), 16) / 255;
  const lin = (c: number) => (c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4);
  return 0.2126 * lin(channel(0)) + 0.7152 * lin(channel(2)) + 0.0722 * lin(channel(4));
}

function contrast(fg: string, bg: string): number {
  const l1 = luminance(fg);
  const l2 = luminance(bg);
  return (Math.max(l1, l2) + 0.05) / (Math.min(l1, l2) + 0.05);
}

const c = config.theme.extend.colors;
const WHITE = '#FFFFFF';

// [label, foreground, background, minimum] - every text/background pairing used by components.
const TEXT_PAIRS: Array<[string, string, string, number]> = [
  ['body text on card', c.ink.DEFAULT, c.card, 4.5],
  ['body text on canvas', c.ink.DEFAULT, c.canvas, 4.5],
  ['secondary text on card', c.ink.secondary, c.card, 4.5],
  ['secondary text on canvas', c.ink.secondary, c.canvas, 4.5],
  ['link / primary on card', c.blue.DEFAULT, c.card, 4.5],
  ['button text on primary', WHITE, c.blue.DEFAULT, 4.5],
  ['button text on navy (hover)', WHITE, c.navy, 4.5],
  ['danger button text', WHITE, c.status.error, 4.5],
  ['sidebar text', WHITE, c.sidebar, 4.5],
  ['ok badge', c.status.ok, c.status['ok-bg'], 4.5],
  ['review badge', c.status.review, c.status['review-bg'], 4.5],
  ['incomplete badge', c.status.incomplete, c.status['incomplete-bg'], 4.5],
  ['error badge', c.status.error, c.status['error-bg'], 4.5],
  ['AI badge', c.ai.DEFAULT, c.ai.bg, 4.5],
  ['body text in AI panel', c.ink.DEFAULT, c.ai.bg, 4.5],
  ['secondary text in AI panel', c.ink.secondary, c.ai.bg, 4.5],
  ['body text in review alert', c.ink.DEFAULT, c.status['review-bg'], 4.5],
  ['body text in info alert', c.ink.DEFAULT, c.status['incomplete-bg'], 4.5],
  ['body text in error alert', c.ink.DEFAULT, c.status['error-bg'], 4.5],
];

// Non-text UI components (WCAG 1.4.11): form-control borders need 3:1.
const UI_PAIRS: Array<[string, string, string, number]> = [
  ['input border on card', c.border.input, c.card, 3],
  ['input border on canvas', c.border.input, c.canvas, 3],
];

describe('WCAG AA contrast of the design tokens', () => {
  it.each([...TEXT_PAIRS, ...UI_PAIRS])('%s', (_label, fg, bg, min) => {
    expect(contrast(fg, bg)).toBeGreaterThanOrEqual(min);
  });

  it('documents that muted text is not for small text', () => {
    expect(contrast(c.ink.muted, c.card)).toBeLessThan(4.5); // decorative / large text only
  });
});
