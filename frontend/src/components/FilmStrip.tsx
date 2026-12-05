import type { ReactNode } from "react";

/** The feed: frames on a strip with sprocket holes (docs/spec/ui.md). */
export function FilmStrip({ children }: { children: ReactNode }) {
  return <ul className="strip">{children}</ul>;
}

export function Frame({ n, kind, children }: { n?: number; kind?: string; children: ReactNode }) {
  return (
    <li className="frame">
      <div className="frame-head">
        <span className="kind">{kind}</span>
        {n !== undefined && <span className="frame-no">№ {String(n).padStart(2, "0")}</span>}
      </div>
      {children}
    </li>
  );
}
