import { useEffect, useRef, useState, type FormEvent } from "react";
import { api, ApiError, type LetterboxdList, type Workspace } from "../api";
import { useBackdropClose } from "../components/useBackdropClose";
import { useI18n } from "../i18n";

/** A list as shown in the selector and in the action block: name, owner, number of films. */
export function ListLabel({ list }: { list: LetterboxdList }) {
  const { t } = useI18n();
  return (
    <span className="cinema">
      <span>{list.name}</span>
      <span className="muted">
        {t("list.by", { owner: list.owner_display_name })} · {t("list.films", { count: list.film_count })}
      </span>
    </span>
  );
}

/**
 * Modal with one field: a pasted `boxd.it` link is resolved on submit, other text is searched
 * as you type. A pick is confirmed before `onSelect` creates the action for it.
 */
export default function ListSelector({
  workspaceId,
  onSelect,
  onClose,
}: {
  workspaceId: Workspace["id"];
  onSelect: (list: LetterboxdList) => Promise<string>; // an error message, or "" if created
  onClose: () => void;
}) {
  const { t } = useI18n();
  const dialog = useRef<HTMLDialogElement>(null);
  const close = () => dialog.current?.close(); // fires onClose, which hands control back
  const backdrop = useBackdropClose(dialog, close);
  useEffect(() => {
    dialog.current?.showModal();
  }, []);

  const [input, setInput] = useState("");
  const [results, setResults] = useState<LetterboxdList[] | null>(null);
  const [picked, setPicked] = useState<LetterboxdList | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  const fail = (e: unknown) => setError(e instanceof ApiError ? e.message : t("common.requestFailed"));

  // Anything that looks like a link is resolved on submit; everything else is searched.
  const isLink = /^(https?:\/\/|(www\.)?(boxd\.it|letterboxd\.com)\/)/i.test(input.trim());

  // Search as you type (debounced); stale responses are ignored.
  useEffect(() => {
    if (isLink || input.trim().length < 2) {
      setResults(null);
      return;
    }
    let current = true;
    const timer = setTimeout(() => {
      setError("");
      api
        .searchLetterboxdLists(workspaceId, input.trim())
        .then((r) => current && setResults(r))
        .catch((e) => current && fail(e));
    }, 300);
    return () => {
      current = false;
      clearTimeout(timer);
    };
  }, [isLink, input, workspaceId]);

  async function resolve(e: FormEvent) {
    e.preventDefault();
    if (!isLink) return;
    setError("");
    setBusy(true);
    try {
      setPicked(await api.resolveLetterboxdList(workspaceId, input.trim()));
    } catch (err) {
      fail(err);
    } finally {
      setBusy(false);
    }
  }

  return (
    <dialog ref={dialog} className="modal" onClose={onClose} {...backdrop}>
      <div className="title-row">
        <h1 className="disp">{t("list.selectorTitle")}</h1>
        <button className="icon" aria-label={t("common.close")} onClick={close}>
          ✕
        </button>
      </div>

      {picked ? (
        <div className="assistant">
          <p>{t("list.confirm")}</p>
          <ListLabel list={picked} />
          <div className="row">
            <button
              disabled={busy}
              onClick={async () => {
                setBusy(true);
                const message = await onSelect(picked);
                setBusy(false);
                if (message) setError(message);
                else close();
              }}
            >
              {t("list.use")}
            </button>
            <button className="secondary" onClick={() => setPicked(null)}>
              {t("list.back")}
            </button>
          </div>
          {error && <p className="error">{error}</p>}
        </div>
      ) : (
        <div className="assistant">
          <form className="inline" onSubmit={resolve}>
            <input
              autoFocus
              placeholder={t("list.placeholder")}
              aria-label={t("list.placeholder")}
              value={input}
              onChange={(e) => setInput(e.target.value)}
            />
            {isLink && <button disabled={busy}>{t("list.find")}</button>}
          </form>
          {results?.length === 0 && <p className="muted">{t("list.noResults")}</p>}
          <ul className="list">
            {results?.map((l) => (
              <li key={l.id}>
                <ListLabel list={l} />
                <button className="secondary" onClick={() => setPicked(l)}>
                  {t("list.select")}
                </button>
              </li>
            ))}
          </ul>
          {error && <p className="error">{error}</p>}
        </div>
      )}
    </dialog>
  );
}
