/** @type {import('tailwindcss').Config} */
module.exports = {
  content: ["./app/**/*.{ts,tsx}", "./src/**/*.{ts,tsx}"],
  presets: [require("nativewind/preset")],
  theme: {
    extend: {
      colors: {
        bg: "#0b1220",
        surface: "#131c2e",
        "surface-2": "#1b2640",
        border: "#2a3754",
        fg: "#e6edf7",
        muted: "#93a1bb",
        primary: "#3b82f6",
        ok: "#22c55e",
        warn: "#f59e0b",
        err: "#ef4444",
      },
    },
  },
  plugins: [],
};
