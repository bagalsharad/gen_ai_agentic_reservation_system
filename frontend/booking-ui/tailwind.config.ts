import type { Config } from 'tailwindcss'

const config: Config = {
  content: [
    './app/**/*.{ts,tsx}',
    './components/**/*.{ts,tsx}',
  ],
  theme: {
    extend: {
      colors: {
        navy:  '#1a2744',
        'navy-light': '#243358',
        gold:  '#c9a84c',
        'gold-light': '#e2c47a',
        cream: '#f8f4ef',
        dark:  '#1a1a1a',
        muted: '#6b7280',
      },
      fontFamily: {
        serif: ['Georgia', 'Cambria', 'serif'],
        sans:  ['Inter', 'system-ui', 'sans-serif'],
      },
    },
  },
  plugins: [],
}
export default config
