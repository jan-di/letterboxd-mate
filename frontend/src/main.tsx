import "@fontsource/bebas-neue/latin-400.css";
import "@fontsource/dm-sans/latin-400.css";
import "@fontsource/dm-sans/latin-500.css";
import "@fontsource/dm-sans/latin-700.css";
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import {
  createBrowserRouter,
  createRoutesFromElements,
  isRouteErrorResponse,
  Navigate,
  Outlet,
  Route,
  RouterProvider,
  useLocation,
  useRouteError,
} from "react-router-dom";
import { AuthProvider, useAuth } from "./auth";
import { ConfirmProvider } from "./components/Confirm";
import { AdminLayout, AppLayout } from "./components/Layout";
import { I18nProvider, useI18n } from "./i18n";
import Admin from "./pages/Admin";
import AdminTasks from "./pages/AdminTasks";
import AdminUsers from "./pages/AdminUsers";
import Home from "./pages/Home";
import Login from "./pages/Login";
import Profile from "./pages/Profile";
import Register from "./pages/Register";
import SetPage from "./pages/Set";
import SetSettings from "./pages/SetSettings";
import "./style.css";

function RequireAuth({ children, admin }: { children: React.ReactNode; admin?: boolean }) {
  const { user, loading } = useAuth();
  const { t } = useI18n();
  const location = useLocation();
  if (loading) return <p className="muted center">{t("common.loading")}</p>;
  // Remember the requested URL so Login can send the user back after signing in.
  if (!user) {
    const from = location.pathname + location.search + location.hash;
    return <Navigate to="/login" replace state={{ from }} />;
  }
  // Only a convenience; the API enforces admin rights.
  return admin && !user.is_admin ? <Navigate to="/" replace /> : children;
}

function ErrorPage() {
  const error = useRouteError();
  console.error(error);
  // Rendered outside the layout route, so it brings its own I18nProvider.
  return (
    <I18nProvider>
      <ErrorContent error={error} />
    </I18nProvider>
  );
}

// Dev only: `import.meta.env.DEV` is a build-time constant, so this is dropped from production bundles.
function errorDetails(error: unknown): string {
  if (isRouteErrorResponse(error)) {
    return `${error.status} ${error.statusText}\n${JSON.stringify(error.data, null, 2)}`;
  }
  if (error instanceof Error) return error.stack ?? `${error.name}: ${error.message}`;
  return String(error);
}

function ErrorContent({ error }: { error: unknown }) {
  const { t } = useI18n();
  return (
    <div className="center" role="alert">
      <h1>{t("error.title")}</h1>
      <p className="muted">{t("error.body")}</p>
      <button type="button" onClick={() => window.location.reload()}>
        {t("error.reload")}
      </button>
      {import.meta.env.DEV && <pre className="error-details">{errorDetails(error)}</pre>}
    </div>
  );
}

// A data router (not <BrowserRouter>) so that pages can block navigation with unsaved changes.
const router = createBrowserRouter(
  createRoutesFromElements(
    <Route
      errorElement={<ErrorPage />}
      element={
        <I18nProvider>
          <AuthProvider>
            <ConfirmProvider>
              <Outlet />
            </ConfirmProvider>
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
        <Route path="/profile" element={<Profile />} />
        <Route path="/sets/:id" element={<SetPage />} />
        <Route path="/sets/:id/settings" element={<SetSettings />} />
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
        <Route path="users" element={<AdminUsers />} />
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
