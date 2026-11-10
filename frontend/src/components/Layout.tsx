import { NavLink, Outlet } from "react-router-dom";
import { useAuth } from "../hooks/useAuth";
import { Badge, btnGhost } from "./ui";
import ThemeToggle from "./ThemeToggle";

const link = ({ isActive }: { isActive: boolean }) =>
  `rounded-md px-3 py-1.5 text-sm ${isActive ? "bg-slate-200 font-medium dark:bg-slate-800" : "text-slate-600 hover:bg-slate-100 dark:text-slate-400 dark:hover:bg-slate-800"}`;

export default function Layout() {
  const { user, logout } = useAuth();
  if (!user) return null;
  return (
    <div className="mx-auto max-w-6xl px-4 pb-8 sm:px-6">
      <header className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-200 py-3 dark:border-slate-800">
        <div className="flex items-center gap-4">
          <span className="text-lg font-semibold">SafeQuery</span>
          <nav className="flex gap-1" aria-label="Main">
            <NavLink to="/" end className={link}>Ask</NavLink>
            <NavLink to="/history" className={link}>History</NavLink>
            {user.role === "admin" && <NavLink to="/admin" className={link}>Admin</NavLink>}
            <NavLink to="/account" className={link}>Account</NavLink>
          </nav>
        </div>
        <div className="flex items-center gap-3 text-sm">
          <span className="hidden text-slate-500 sm:inline">{user.email}</span>
          <Badge>{user.role}</Badge>
          <ThemeToggle />
          <button onClick={logout} className={btnGhost}>Log out</button>
        </div>
      </header>
      <Outlet />
    </div>
  );
}
