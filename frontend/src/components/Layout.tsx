import { NavLink, Outlet } from "react-router-dom";
import { useAuth } from "../hooks/useAuth";
import { Badge, btnGhost } from "./ui";
import ThemeToggle from "./ThemeToggle";

const link = ({ isActive }: { isActive: boolean }) =>
  `rounded-xl px-3 py-2 text-sm transition ${isActive ? "bg-moss-100 font-semibold text-moss-900 dark:bg-moss-900/50 dark:text-moss-100" : "text-slate-600 hover:bg-white/70 dark:text-slate-400 dark:hover:bg-slate-800"}`;

export default function Layout() {
  const { user, logout } = useAuth();
  if (!user) return null;
  return (
    <div className="mx-auto max-w-7xl px-4 pb-10 sm:px-6 lg:px-8">
      <header className="sticky top-0 z-30 -mx-4 mb-2 flex flex-wrap items-center justify-between gap-3 border-b border-white/70 bg-white/75 px-4 py-3 backdrop-blur-xl dark:border-slate-800/70 dark:bg-slate-950/75 sm:-mx-6 sm:px-6 lg:-mx-8 lg:px-8">
        <div className="flex items-center gap-4">
          <span className="flex items-center gap-2 text-lg font-bold tracking-tight">
            <span className="grid h-8 w-8 place-items-center rounded-xl bg-moss-700 text-sm text-white shadow-sm dark:bg-moss-500 dark:text-slate-950">V</span>
            Vigil
          </span>
          <nav className="flex gap-1" aria-label="Main">
            <NavLink to="/" end className={link}>Ask</NavLink>
            <NavLink to="/history" className={link}>History</NavLink>
            {user.role === "admin" && <NavLink to="/admin" className={link}>Admin</NavLink>}
            <NavLink to="/account" className={link}>Account</NavLink>
          </nav>
        </div>
        <div className="flex items-center gap-2.5 text-sm">
          <span className="hidden max-w-44 truncate text-slate-500 sm:inline">{user.email}</span>
          <Badge>{user.role}</Badge>
          <ThemeToggle />
          <button onClick={logout} className={btnGhost}>Log out</button>
        </div>
      </header>
      <Outlet />
    </div>
  );
}
