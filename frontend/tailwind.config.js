/** @type {import('tailwindcss').Config} */
export default {
  content: ["./index.html", "./src/**/*.{ts,tsx}"],
  darkMode: "class",
  theme: {
    extend: {
      colors: {
        slate: {
          50: "#faf8f2", 100: "#f1eee5", 200: "#e5e0d4", 300: "#d1cbbb", 400: "#9f9a8b",
          500: "#777568", 600: "#5e5c52", 700: "#45443c", 800: "#2e2e29", 900: "#20211d", 950: "#151612",
        },
        moss: { 50: "#f4f5eb", 100: "#e7ead9", 300: "#aab58a", 500: "#71834d", 700: "#52613a", 900: "#303b29" },
        clay: { 50: "#fff5ef", 100: "#ffe6d9", 500: "#df7859", 700: "#b8503b" },
        plum: { 100: "#f4eaf2", 500: "#8a5d7e", 700: "#65425d" },
        saffron: { 100: "#fff4d2", 500: "#e0ad35", 700: "#aa7818" },
      },
    },
  },
  plugins: [],
};
