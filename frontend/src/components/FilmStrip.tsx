import type { ReactNode } from "react";
import { useI18n } from "../i18n";

/** The feed: frames on a strip with sprocket holes (docs/spec/ui.md). */
export function FilmStrip({ children }: { children: ReactNode }) {
  return <ul className="strip">{children}</ul>;
}

export function Frame({
  n,
  kind,
  test,
  children,
}: {
  n?: number;
  kind?: string;
  test?: boolean; // from a test run of an action
  children: ReactNode;
}) {
  const { t } = useI18n();
  return (
    <li className="frame">
      <div className="frame-head">
        <span className="kind">{kind}</span>
        {test && <span className="tag">{t("feed.test")}</span>}
        {n !== undefined && <span className="frame-no">№ {String(n).padStart(2, "0")}</span>}
      </div>
      {children}
    </li>
  );
}
