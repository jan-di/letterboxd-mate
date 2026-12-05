import { useEffect, useRef, useState, useSyncExternalStore } from "react";
import { useI18n } from "../i18n";

// One shared ticker, so "5 minutes ago" stays current without a timer per message.
const listeners = new Set<() => void>();
let tick = 0;
let timer: ReturnType<typeof setInterval> | undefined;

function subscribe(listener: () => void) {
  listeners.add(listener);
  timer ??= setInterval(() => {
    tick++;
    listeners.forEach((l) => l());
  }, 30_000);
  return () => {
    listeners.delete(listener);
    if (listeners.size === 0 && timer) {
      clearInterval(timer);
      timer = undefined;
    }
  };
}

/**
 * A time shown relative ("5 minutes ago"). The exact time appears in a tooltip on hover and
 * focus, and on click/tap (touch screens have no hover); another tap elsewhere closes it.
 */
export function RelativeTime({ iso }: { iso: string }) {
  const { formatDateTime, formatRelative } = useI18n();
  const [open, setOpen] = useState(false);
  const button = useRef<HTMLButtonElement>(null);
  useSyncExternalStore(subscribe, () => tick);

  useEffect(() => {
    if (!open) return;
    const away = (e: PointerEvent) => {
      if (!button.current?.contains(e.target as Node)) setOpen(false);
    };
    document.addEventListener("pointerdown", away);
    return () => document.removeEventListener("pointerdown", away);
  }, [open]);

  const absolute = formatDateTime(iso);
  return (
    <button
      ref={button}
      type="button"
      className={open ? "time-toggle open" : "time-toggle"}
      data-tip={absolute}
      aria-label={`${formatRelative(iso)}, ${absolute}`}
      aria-expanded={open}
      onClick={() => setOpen(!open)}
      onKeyDown={(e) => e.key === "Escape" && setOpen(false)}
    >
      <time dateTime={iso}>{formatRelative(iso)}</time>
    </button>
  );
}
