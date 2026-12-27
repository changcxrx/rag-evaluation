/** @type {import('tailwindcss').Config} */
export default {
  content: ["./index.html", "./src/**/*.{ts,tsx}"],
  theme: {
    extend: {
      colors: {
        canvas: "#f5f7fb",
        surface: "#ffffff",
        ink: "#162238",
        muted: "#63718a",
        line: "#dfe5ef",
        accent: "#315fee",
        "accent-soft": "#edf2ff",
        success: "#087b62",
        "success-soft": "#e3f8f1",
        danger: "#c93e4e",
        "danger-soft": "#fff0f0",
        warning: "#a05b07",
        "warning-soft": "#fff4dd",
        plum: "#8250df",
      },
      fontFamily: {
        sans: ["Inter", "Segoe UI", "PingFang SC", "Microsoft YaHei", "sans-serif"],
        mono: ["ui-monospace", "SFMono-Regular", "Menlo", "Consolas", "monospace"],
      },
      boxShadow: {
        panel: "0 2px 5px rgba(26, 48, 92, 0.035)",
      },
    },
  },
  plugins: [],
};
