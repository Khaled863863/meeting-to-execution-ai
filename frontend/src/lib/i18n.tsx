"use client";
// English is the key language: t("Approve") returns the Arabic string when locale is "ar" and a translation
// exists, otherwise the English key. `{name}` placeholders are interpolated. Direction switches to RTL for Arabic.
import { createContext, useCallback, useContext, useEffect, useMemo, useState } from "react";
import { AR } from "./i18n-ar";

export type Locale = "en" | "ar";

type Ctx = { locale: Locale; dir: "ltr" | "rtl"; setLocale: (l: Locale) => void; t: (k: string, v?: Record<string, string | number>) => string };
const I18nContext = createContext<Ctx | null>(null);

export function I18nProvider({ children }: { children: React.ReactNode }) {
  const [locale, setLocaleState] = useState<Locale>("en");
  useEffect(() => {
    const saved = window.localStorage.getItem("m2e_locale");
    if (saved === "ar" || saved === "en") setLocaleState(saved);
  }, []);
  useEffect(() => {
    document.documentElement.lang = locale;
    document.documentElement.dir = locale === "ar" ? "rtl" : "ltr";
  }, [locale]);
  const setLocale = useCallback((l: Locale) => {
    window.localStorage.setItem("m2e_locale", l);
    setLocaleState(l);
  }, []);
  const t = useCallback(
    (k: string, v?: Record<string, string | number>) => {
      let s = locale === "ar" ? AR[k] ?? k : k;
      if (v) for (const [name, val] of Object.entries(v)) s = s.replaceAll(`{${name}}`, String(val));
      return s;
    },
    [locale],
  );
  const value = useMemo(() => ({ locale, dir: (locale === "ar" ? "rtl" : "ltr") as "ltr" | "rtl", setLocale, t }), [locale, setLocale, t]);
  return <I18nContext.Provider value={value}>{children}</I18nContext.Provider>;
}

export function useI18n() {
  const c = useContext(I18nContext);
  if (!c) throw new Error("useI18n outside provider");
  return c;
}
