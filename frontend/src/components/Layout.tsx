import { useEffect, useRef, useState, type ReactNode } from "react";
import { Link, NavLink, Outlet, useLocation } from "react-router-dom";
import { useAuth } from "../auth";
import { LANGS, useI18n } from "../i18n";
import { Back, Chevron, Shield } from "./icons";

export function Logo({ to = "/" }: { to?: string }) {
  const { t } = useI18n();
  return (
    <Link to={to} className="logo">
      <img src="/favicon.svg" width={32} height={32} alt="" className="logo-mark" />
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
          <Link to="/profile" className="btn secondary" onClick={() => setOpen(false)}>
            {t("profile.menu")}
          </Link>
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

const ADMIN_MENU: { group: string; items: { to: string; label: string }[] }[] = [
  { group: "nav.adminTasks", items: [{ to: "/admin/tasks", label: "admin.tasksOverview" }] },
  { group: "nav.adminUsers", items: [{ to: "/admin/users", label: "admin.users" }] },
  {
    group: "nav.adminCache",
    items: [
      { to: "/admin/cache/letterboxd-users", label: "admin.kind.letterboxd-users" },
      { to: "/admin/cache/letterboxd-lists", label: "admin.kind.letterboxd-lists" },
      { to: "/admin/cache/kinoheld-cinemas", label: "admin.kind.kinoheld-cinemas" },
      { to: "/admin/cache/letterboxd-films", label: "admin.kind.letterboxd-films" },
      { to: "/admin/cache/letterboxd-film-stats", label: "admin.kind.letterboxd-film-stats" },
      { to: "/admin/cache/letterboxd-activity", label: "admin.kind.letterboxd-activity" },
      { to: "/admin/cache/letterboxd-rankings", label: "admin.kind.letterboxd-rankings" },
      { to: "/admin/cache/letterboxd-unwatched", label: "admin.kind.letterboxd-unwatched" },
      { to: "/admin/cache/letterboxd-watchlists", label: "admin.kind.letterboxd-watchlists" },
      { to: "/admin/cache/letterboxd-watched", label: "admin.kind.letterboxd-watched" },
      { to: "/admin/cache/kinoheld-programs", label: "admin.kind.kinoheld-programs" },
      { to: "/admin/cache/kinoheld-matches", label: "admin.kind.kinoheld-matches" },
    ],
  },
];

/** Navigation of the admin area: a sidebar on wide screens, a collapsible list on narrow ones. */
function AdminMenu() {
  const { t } = useI18n();
  const { pathname } = useLocation();
  const [open, setOpen] = useState(false);
  useEffect(() => setOpen(false), [pathname]);
  const current = ADMIN_MENU.flatMap((g) => g.items).find((i) => pathname.startsWith(i.to));
  return (
    <aside className="admin-menu">
      <button
        className="secondary admin-menu-toggle"
        aria-expanded={open}
        aria-controls="admin-menu-list"
        onClick={() => setOpen(!open)}
      >
        <span>{current ? t(current.label as "admin.tasksOverview") : t("nav.adminMenu")}</span>
        <Chevron size={16} />
      </button>
      <nav id="admin-menu-list" aria-label={t("nav.adminMenu")} data-open={open}>
        {ADMIN_MENU.map((g, i) => (
          <div className="menu-group" key={i}>
            <p className="menu-heading">{t(g.group as "nav.adminCache")}</p>
            {g.items.map((item) => (
              <NavLink key={item.to} to={item.to} className="menu-item">
                {t(item.label as "admin.tasksOverview")}
              </NavLink>
            ))}
          </div>
        ))}
      </nav>
    </aside>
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
      <div className="admin-body">
        <AdminMenu />
        <main className="page">
          <Outlet />
        </main>
      </div>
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
        <div className="auth-lang">
          <LanguageSwitch />
        </div>
      </div>
    </main>
  );
}
