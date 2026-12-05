import { useRef, useState } from "react";
import { useI18n } from "../i18n";
import { useBackdropClose } from "./useBackdropClose";

/** A film poster; clicking it shows the poster larger in a dialog. */
export function Poster({ url, film }: { url?: string; film: string }) {
  const { t } = useI18n();
  const [open, setOpen] = useState(false);
  const dialog = useRef<HTMLDialogElement>(null);
  const backdrop = useBackdropClose(dialog, () => setOpen(false));

  if (!url) return <div className="poster" />;
  return (
    <>
      <button
        type="button"
        className="poster-button"
        aria-label={t("feed.enlargePoster", { film })}
        onClick={() => setOpen(true)}
      >
        <img className="poster" src={url} alt="" loading="lazy" />
      </button>
      {open && (
        <dialog
          className="lightbox"
          ref={(el) => {
            dialog.current = el;
            if (el && !el.open) el.showModal();
          }}
          onClose={() => setOpen(false)}
          aria-label={film}
          {...backdrop}
        >
          <img src={url} alt={film} onClick={() => setOpen(false)} />
          <button
            type="button"
            className="icon lightbox-close"
            aria-label={t("common.close")}
            onClick={() => setOpen(false)}
          >
            ✕
          </button>
        </dialog>
      )}
    </>
  );
}
