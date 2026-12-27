/** @type {import('tailwindcss').Config} */
export default {
  content: ['./index.html', './src/**/*.{js,ts,jsx,tsx}'],
  theme: {
    extend: {
      colors: {
        navy: {
          950: '#071527',
          900: '#0B1F3A',
          800: '#102A4C',
          700: '#183B66',
        },
        teal: {
          600: '#0D9488',
          700: '#0F766E',
          500: '#14B8A6',
          50: '#F0FDFA',
        },
      },
      fontFamily: {
        sans: ['Inter', 'system-ui', '-apple-system', 'Segoe UI', 'Roboto', 'sans-serif'],
      },
    },
  },
  plugins: [],
}
