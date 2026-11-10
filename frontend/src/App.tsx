import { lazy, Suspense, useEffect } from "react";
import { BrowserRouter, Route, Routes } from "react-router-dom";
import ErrorBoundary from "./components/ErrorBoundary";
import Layout from "./components/Layout";
import ProtectedRoute from "./components/ProtectedRoute";
import { Spinner } from "./components/ui";
import { useAuth } from "./hooks/useAuth";
import Account from "./pages/Account";
import Ask from "./pages/Ask";
import Login from "./pages/Login";

const History = lazy(() => import("./pages/History"));
const Admin = lazy(() => import("./pages/Admin"));

export default function App() {
  const init = useAuth((s) => s.init);
  useEffect(() => {
    void init();
  }, [init]);

  return (
    <ErrorBoundary>
      <BrowserRouter>
        <Suspense fallback={<div className="p-8"><Spinner /></div>}>
          <Routes>
            <Route path="/login" element={<Login />} />
            <Route element={<ProtectedRoute />}>
              <Route element={<Layout />}>
                <Route path="/" element={<Ask />} />
                <Route path="/history" element={<History />} />
                <Route path="/account" element={<Account />} />
                <Route element={<ProtectedRoute role="admin" />}>
                  <Route path="/admin" element={<Admin />} />
                </Route>
              </Route>
            </Route>
            <Route path="*" element={<p className="p-8 text-sm text-slate-500">Page not found.</p>} />
          </Routes>
        </Suspense>
      </BrowserRouter>
    </ErrorBoundary>
  );
}
