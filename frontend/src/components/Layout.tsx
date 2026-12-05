import { useEffect, useRef, useState, type ReactNode } from "react";
import { Link, Outlet } from "react-router-dom";
import { useAuth } from "../auth";
import { LANGS, useI18n } from "../i18n";
import { Back, Chevron, Clapper, Shield } from "./icons";

export function Logo({ to = "/" }: { to?: string }) {
  const { t } = useI18n();
  return (
    <Link to={to} className="logo">
      <Clapper size={26} />
      <span className="disp">{t("app.name")}</span>
    </Link>
  );
}

export function LanguageSwitch() {
  const { lang, setLang, t } = useI18n();
  return (
    <div role="group" aria-label={t("user.language")} className="seg">
      {LANGS.map((l) => (
        <button
          key={l.code}
          type="button"
          className={l.code === lang ? "on" : ""}
          aria-pressed={l.code === lang}
          lang={l.code}
          onClick={() => setLang(l.code)}
        >
          {l.label}
        </button>
      ))}
    </div>
  );
}

/** Always shows who is logged in; opens language choice and logout. */
function UserMenu() {
  const { user, logout } = useAuth();
  const { t } = useI18n();
  const [open, setOpen] = useState(false);
  const root = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!open) return;
    const onDown = (e: MouseEvent) => !root.current?.contains(e.target as Node) && setOpen(false);
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && setOpen(false);
    document.addEventListener("mousedown", onDown);
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("mousedown", onDown);
      document.removeEventListener("keydown", onKey);
    };
  }, [open]);

  if (!user) return null;
  return (
    <div className="usermenu" ref={root}>
      <button
        className="chip"
        aria-expanded={open}
        aria-haspopup="true"
        aria-label={`${t("user.menu")}: ${user.username}`}
        onClick={() => setOpen(!open)}
      >
        <span className="avatar" aria-hidden="true">
          {user.username[0]?.toUpperCase()}
        </span>
        <span className="chip-name">{user.username}</span>
        <Chevron size={16} />
      </button>
      {open && (
        <div className="popover">
          <p className="muted">{t("user.signedInAs", { name: user.username })}</p>
          <div className="field">
            <span className="label">{t("user.language")}</span>
            <LanguageSwitch />
          </div>
          <button className="secondary" onClick={() => void logout()}>
            {t("user.logout")}
          </button>
        </div>
      )}
    </div>
  );
}

function Header({ children }: { children: ReactNode }) {
  return (
    <header className="app-header">
      {children}
      <div className="header-right">
        <UserMenu />
      </div>
    </header>
  );
}

/** Regular app: header with the admin entry button (admins only) and the user menu. */
export function AppLayout() {
  const { user } = useAuth();
  const { t } = useI18n();
  return (
    <>
      <Header>
        <Logo />
        {user?.is_admin && (
          <Link to="/admin" className="btn outline admin-entry" aria-label={t("nav.adminArea")}>
            <Shield />
            <span className="hide-narrow">{t("nav.admin")}</span>
          </Link>
        )}
      </Header>
      <main className="page">
        <Outlet />
      </main>
    </>
  );
}

/** Admin area: completely separate tree with its own, clearly different header. */
export function AdminLayout() {
  const { t } = useI18n();
  return (
    <div className="admin-shell">
      <Header>
        <Logo to="/admin" />
        <span className="tag admin-tag">{t("nav.adminArea")}</span>
        <Link to="/" className="btn secondary admin-back">
          <Back />
          <span className="hide-narrow">{t("nav.backToApp")}</span>
        </Link>
      </Header>
      <main className="page">
        <Outlet />
      </main>
    </div>
  );
}

/** Centered card for login and registration. */
export function AuthLayout({ children }: { children: ReactNode }) {
  return (
    <main className="auth">
      <div className="card">
        <Logo />
        {children}
        <LanguageSwitch />
      </div>
    </main>
  );
}
