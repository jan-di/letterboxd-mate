import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from "react";
import de from "./de";
import en, { type Key } from "./en";

export type Lang = "en" | "de";
export const LANGS: { code: Lang; label: string }[] = [
  { code: "de", label: "Deutsch" },
  { code: "en", label: "English" },
];

const catalogs: Record<Lang, Record<Key, string>> = { en, de };
const STORAGE_KEY = "mate_lang";

const isLang = (v: unknown): v is Lang => v === "en" || v === "de";

/** Stored choice wins; else the first browser language we support (any de-* is de); else en. */
export function detectLang(): Lang {
  try {
    const stored = localStorage.getItem(STORAGE_KEY);
    if (isLang(stored)) return stored;
  } catch {
    // storage unavailable: fall through to detection
  }
  for (const tag of navigator.languages ?? [navigator.language]) {
    const base = tag.toLowerCase().split("-")[0];
    if (isLang(base)) return base;
  }
  return "en";
}

type Params = Record<string, string | number>;

export interface I18n {
  lang: Lang;
  setLang: (l: Lang) => void;
  t: (key: Key, params?: Params) => string;
  formatDateTime: (iso: string) => string;
  formatNumber: (n: number, options?: Intl.NumberFormatOptions) => string;
}

const Ctx = createContext<I18n | null>(null);

export function I18nProvider({ children }: { children: ReactNode }) {
  const [lang, setLangState] = useState<Lang>(detectLang);

  useEffect(() => {
    document.documentElement.lang = lang;
  }, [lang]);

  const setLang = useCallback((l: Lang) => {
    setLangState(l);
    try {
      localStorage.setItem(STORAGE_KEY, l);
    } catch {
      // not persisted; still applies for this visit
    }
  }, []);

  const value = useMemo<I18n>(
    () => ({
      lang,
      setLang,
      // Missing keys fall back to English (docs/spec/ui.md).
      t: (key, params) =>
        (catalogs[lang][key] ?? en[key]).replace(/\{(\w+)\}/g, (m, p: string) =>
          p in (params ?? {}) ? String(params![p]) : m,
        ),
      formatDateTime: (iso) =>
        new Intl.DateTimeFormat(lang, { dateStyle: "medium", timeStyle: "short" }).format(new Date(iso)),
      formatNumber: (n, options) => new Intl.NumberFormat(lang, options).format(n),
    }),
    [lang, setLang],
  );
  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}

export function useI18n(): I18n {
  const ctx = useContext(Ctx);
  if (!ctx) throw new Error("useI18n outside I18nProvider");
  return ctx;
}
