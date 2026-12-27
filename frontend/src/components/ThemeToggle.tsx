import { useTheme } from "../hooks/useTheme";

const ICON = {
  light: <path d="M12 3v2m0 14v2M5.6 5.6l1.4 1.4m10 10 1.4 1.4M3 12h2m14 0h2M5.6 18.4 7 17m10-10 1.4-1.4M12 8a4 4 0 100 8 4 4 0 000-8z" />,
  dark: <path d="M21 12.8A9 9 0 1111.2 3a7 7 0 009.8 9.8z" />,
  system: <path d="M4 5h16v11H4zM9 20h6m-3-4v4" />,
};

export default function ThemeToggle() {
  const { mode, cycle } = useTheme();
  return (
    <button
      onClick={cycle}
      title={`Theme: ${mode} (click to change)`}
      aria-label={`Theme: ${mode}. Click to change.`}
      className="rounded-xl border border-slate-200 bg-white/70 p-2 text-moss-700 transition hover:border-moss-500 hover:bg-moss-50 dark:border-slate-700 dark:bg-slate-900/70 dark:text-moss-100 dark:hover:bg-slate-800"
    >
      <svg viewBox="0 0 24 24" className="h-4 w-4" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
        {ICON[mode]}
      </svg>
    </button>
  );
}
