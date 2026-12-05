import "@fontsource/bebas-neue/latin-400.css";
import "@fontsource/dm-sans/latin-400.css";
import "@fontsource/dm-sans/latin-500.css";
import "@fontsource/dm-sans/latin-700.css";
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import {
  createBrowserRouter,
  createRoutesFromElements,
  Navigate,
  Outlet,
  Route,
  RouterProvider,
} from "react-router-dom";
import { AuthProvider, useAuth } from "./auth";
import { AdminLayout, AppLayout } from "./components/Layout";
import { I18nProvider, useI18n } from "./i18n";
import Admin from "./pages/Admin";
import AdminTasks from "./pages/AdminTasks";
import Home from "./pages/Home";
import Login from "./pages/Login";
import Register from "./pages/Register";
import WorkspacePage from "./pages/Workspace";
import WorkspaceSettings from "./pages/WorkspaceSettings";
import "./style.css";

function RequireAuth({ children, admin }: { children: React.ReactNode; admin?: boolean }) {
  const { user, loading } = useAuth();
  const { t } = useI18n();
  if (loading) return <p className="muted center">{t("common.loading")}</p>;
  if (!user) return <Navigate to="/login" replace />;
  // Only a convenience; the API enforces admin rights.
  return admin && !user.is_admin ? <Navigate to="/" replace /> : children;
}

// A data router (not <BrowserRouter>) so that pages can block navigation with unsaved changes.
const router = createBrowserRouter(
  createRoutesFromElements(
    <Route
      element={
        <I18nProvider>
          <AuthProvider>
            <Outlet />
          </AuthProvider>
        </I18nProvider>
      }
    >
      <Route path="/login" element={<Login />} />
      <Route path="/register" element={<Register />} />
      <Route
        element={
          <RequireAuth>
            <AppLayout />
          </RequireAuth>
        }
      >
        <Route path="/" element={<Home />} />
        <Route path="/workspaces/:id" element={<WorkspacePage />} />
        <Route path="/workspaces/:id/settings" element={<WorkspaceSettings />} />
      </Route>
      <Route
        path="/admin"
        element={
          <RequireAuth admin>
            <AdminLayout />
          </RequireAuth>
        }
      >
        <Route index element={<Navigate to="tasks" replace />} />
        <Route path="cache/:kind" element={<Admin />} />
        <Route path="tasks" element={<AdminTasks />} />
      </Route>
      <Route path="*" element={<Navigate to="/" replace />} />
    </Route>,
  ),
);

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <RouterProvider router={router} />
  </StrictMode>,
);
