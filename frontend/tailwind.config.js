/** @type {import('tailwindcss').Config} */
export default {
  content: ['./index.html', './src/**/*.{js,ts,jsx,tsx}'],
  theme: {
    extend: {
      colors: {
        orange: {
          brand: '#F15A24',
          hover: '#DA4C1B',
          soft: '#FDEEE6',
        },
        cream: {
          DEFAULT: '#FFF7ED',
          deep: '#F7EDE0',
          border: '#EDE1D2',
          card: '#FFFCF8',
        },
        forest: {
          DEFAULT: '#253D32',
          deep: '#1F342A',
          light: '#324D40',
          muted: '#405D4F',
        },
        charcoal: {
          DEFAULT: '#27231F',
          soft: '#5E564E',
          muted: '#8C8176',
        },
        gold: {
          DEFAULT: '#D8A34A',
          soft: '#F6E8CC',
          text: '#9B6F1F',
        },
      },
      fontFamily: {
        serif: ['Fraunces', 'Georgia', 'serif'],
        sans: ['"DM Sans"', 'system-ui', '-apple-system', 'sans-serif'],
      },
      boxShadow: {
        card: '0 2px 14px rgba(39, 35, 31, 0.05)',
        'card-hover': '0 10px 28px rgba(39, 35, 31, 0.09)',
        hero: '0 14px 40px rgba(37, 61, 50, 0.16)',
        pill: '0 4px 14px rgba(241, 90, 36, 0.24)',
      },
    },
  },
  plugins: [],
};
