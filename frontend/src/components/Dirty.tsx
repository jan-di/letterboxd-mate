import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from "react";
import { useBlocker } from "react-router-dom";
import { ApiError } from "../api";
import { useConfirm } from "./Confirm";
import { useI18n } from "../i18n";

/**
 * Unsaved-changes handling for a page (docs/spec/ui.md, "Editing"). Every editable section
 * keeps its own draft and reports through `useDirtySection`; the provider shows one bar with
 * "Save changes" / "Reset changes" while any section is dirty, and guards leaving the page.
 */
export interface DirtySection {
  dirty: boolean;
  /** Sections are saved in ascending order (default 0). */
  order?: number;
  /** Problems that prevent saving (user-readable); shown in the bar, which disables Save. */
  issues?: string[];
  /** Persist the draft. Rejects (with a user-readable message) if it could not be saved. */
  save: () => Promise<void>;
  /** Throw the draft away. */
  reset: () => void;
}

interface Registry {
  report: (key: string, section: DirtySection | null) => void;
  changed: () => void;
}

const Ctx = createContext<Registry | null>(null);

export function DirtyProvider({ children }: { children: ReactNode }) {
  const { t } = useI18n();
  const confirm = useConfirm();
  const sections = useRef(new Map<string, DirtySection>());
  const [count, setCount] = useState(0);
  const [issues, setIssues] = useState<string[]>([]);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");

  const changed = useCallback(() => {
    const dirtySections = [...sections.current.values()].filter((s) => s.dirty);
    setCount(dirtySections.length);
    const all = [...new Set(dirtySections.flatMap((s) => s.issues ?? []))];
    setIssues((old) => (old.join("\n") === all.join("\n") ? old : all));
  }, []);
  const report = useCallback(
    (key: string, section: DirtySection | null) => {
      if (section) sections.current.set(key, section);
      else sections.current.delete(key);
      changed();
    },
    [changed],
  );
  const registry = useMemo(() => ({ report, changed }), [report, changed]);
  const dirty = count > 0;

  async function save() {
    if (issues.length > 0) return;
    setSaving(true);
    setError("");
    const messages = new Set<string>();
    const dirtySections = [...sections.current.values()]
      .filter((s) => s.dirty)
      .sort((a, b) => (a.order ?? 0) - (b.order ?? 0));
    for (const section of dirtySections) {
      try {
        await section.save();
      } catch (e) {
        messages.add(e instanceof ApiError || e instanceof Error ? e.message : t("common.requestFailed"));
      }
    }
    setError([...messages].join(" "));
    setSaving(false);
  }

  function reset() {
    setError("");
    for (const section of sections.current.values()) if (section.dirty) section.reset();
  }

  // Leaving the page (close tab, reload, other site): the browser asks.
  useEffect(() => {
    if (!dirty) return;
    const onUnload = (e: BeforeUnloadEvent) => {
      e.preventDefault();
      e.returnValue = ""; // some browsers need this to show the prompt
    };
    window.addEventListener("beforeunload", onUnload);
    return () => window.removeEventListener("beforeunload", onUnload);
  }, [dirty]);

  // Leaving to another route inside the app: we ask.
  const blocker = useBlocker(
    ({ currentLocation, nextLocation }) => dirty && currentLocation.pathname !== nextLocation.pathname,
  );
  useEffect(() => {
    if (blocker.state !== "blocked") return;
    void confirm({ message: t("dirty.leave"), confirmLabel: t("dirty.discard"), danger: true }).then((ok) => {
      if (ok) blocker.proceed();
      else blocker.reset();
    });
  }, [blocker, t, confirm]);

  return (
    <Ctx.Provider value={registry}>
      {children}
      {(dirty || error) && (
        <div className="dirty-bar" role="region" aria-label={t("dirty.title")}>
          <div className="dirty-text">
            <strong>{t("dirty.title")}</strong>
            {issues.map((issue) => (
              <span className="error" key={issue}>
                {issue}
              </span>
            ))}
            {error && (
              <span className="error" role="alert">
                {error}
              </span>
            )}
          </div>
          <span className="row">
            <button className="secondary" disabled={saving || !dirty} onClick={reset}>
              {t("dirty.reset")}
            </button>
            <button disabled={saving || !dirty || issues.length > 0} onClick={() => void save()}>
              {saving ? t("dirty.saving") : t("dirty.save")}
            </button>
          </span>
        </div>
      )}
    </Ctx.Provider>
  );
}

/** Register an editable section under a unique `key`; call it with the current state each render. */
export function useDirtySection(key: string, section: DirtySection) {
  const registry = useContext(Ctx);
  if (!registry) throw new Error("useDirtySection needs a DirtyProvider");
  const latest = useRef(section);
  latest.current = section; // the registry always calls the newest closures

  useEffect(() => {
    registry.report(key, {
      get dirty() {
        return latest.current.dirty;
      },
      get issues() {
        return latest.current.issues;
      },
      get order() {
        return latest.current.order;
      },
      save: () => latest.current.save(),
      reset: () => latest.current.reset(),
    });
    return () => registry.report(key, null);
  }, [registry, key]);

  const issueKey = (section.issues ?? []).join("\n");
  useEffect(() => registry.changed(), [registry, section.dirty, issueKey]);
}
