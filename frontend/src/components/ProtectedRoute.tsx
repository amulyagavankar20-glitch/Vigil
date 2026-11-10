import { Navigate, Outlet } from "react-router-dom";
import { useAuth } from "../hooks/useAuth";
import { Spinner } from "./ui";

export default function ProtectedRoute({ role }: { role?: string }) {
  const { user, loading } = useAuth();
  if (loading) return <div className="p-8"><Spinner /></div>;
  if (!user) return <Navigate to="/login" replace />;
  if (role && user.role !== role) {
    return <p role="alert" className="p-8 text-sm text-slate-600 dark:text-slate-400">You don't have access to this page.</p>;
  }
  return <Outlet />;
}
