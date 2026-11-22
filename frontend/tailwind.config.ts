import type { Config } from 'tailwindcss';

/**
 * VerifyAI design tokens - the single source of truth for colour and type.
 * Do not change the palette without an explicit request (approved design system).
 *
 * Contrast notes (WCAG AA, measured in Milestone 0):
 *  - text-muted (#7B8794) is 3.66:1 on white: use only for disabled/decorative or >=24px text.
 *    Metadata (12px/500) uses text-secondary (6.46:1).
 *  - border (#D9E2EC) is decorative only; form inputs use border-input (#7B8794, 3.66:1 >= 3:1).
 */
export default {
  content: ['./index.html', './src/**/*.{ts,tsx}'],
  theme: {
    extend: {
      colors: {
        navy: '#0F3057',
        blue: { DEFAULT: '#0F4C81' },
        teal: '#00798C',
        canvas: '#F7F9FC',
        card: '#FFFFFF',
        sidebar: '#0B2239',
        border: { DEFAULT: '#D9E2EC', input: '#7B8794' },
        ink: { DEFAULT: '#172B4D', secondary: '#52606D', muted: '#7B8794' },
        status: {
          ok: '#15803D',
          'ok-bg': '#DCFCE7',
          review: '#B45309',
          'review-bg': '#FEF3C7',
          incomplete: '#0369A1',
          'incomplete-bg': '#E0F2FE',
          error: '#B91C1C',
          'error-bg': '#FEE2E2',
        },
        ai: { DEFAULT: '#00798C', bg: '#E6FFFB', border: '#99F6E4' },
      },
      fontFamily: {
        sans: ['Inter', 'ui-sans-serif', 'system-ui', 'Segoe UI', 'Roboto', 'sans-serif'],
      },
      fontSize: {
        'page-title': ['32px', { lineHeight: '40px', fontWeight: '700' }],
        section: ['24px', { lineHeight: '32px', fontWeight: '700' }],
        'card-title': ['18px', { lineHeight: '26px', fontWeight: '600' }],
        body: ['14px', { lineHeight: '22px', fontWeight: '400' }],
        button: ['14px', { lineHeight: '20px', fontWeight: '600' }],
        meta: ['12px', { lineHeight: '16px', fontWeight: '500' }],
      },
      borderRadius: { md: '8px', lg: '12px' },
      boxShadow: {
        card: '0 1px 2px rgba(16, 24, 40, 0.06), 0 1px 3px rgba(16, 24, 40, 0.08)',
        raised: '0 4px 12px rgba(16, 24, 40, 0.10)',
      },
    },
  },
  plugins: [],
} satisfies Config;
