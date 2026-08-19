import typography from '@tailwindcss/typography';

export default {
  content: ['./index.html', './src/**/*.{ts,tsx}'],
  theme: {
    extend: {
      boxShadow: {
        glow: '0 0 30px rgba(56,189,248,0.18)',
      },
      backgroundImage: {
        'hero-gradient': 'radial-gradient(circle at top, rgba(56,189,248,0.18,0.35), transparent 35%), linear-gradient(180deg, #020617 0%, #06122a 100%)',
      },
      colors: {
        navy: '#041124',
        cyan: '#3DD9F8',
        slate: '#0F172A',
      },
    },
  },
  plugins: [typography],
};
