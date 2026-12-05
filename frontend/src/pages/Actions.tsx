import { useCallback, useEffect, useId, useRef, useState } from "react";
import {
  api,
  ApiError,
  type Action,
  type ActionType,
  type Cinema,
  type CompareWith,
  type Workspace,
} from "../api";
import { useDirtySection } from "../components/Dirty";
import { Chevron, Plus } from "../components/icons";
import { useBackdropClose } from "../components/useBackdropClose";
import { useI18n } from "../i18n";
import CinemaSelector from "./CinemaSelector";

const TYPES: ActionType[] = ["cinema_program"];
const COMPARE_WITH: CompareWith[] = ["watchlist"];

/** The workspace's actions as stacked, collapsed-by-default blocks (docs/spec/ui.md). */
export default function Actions({ workspace }: { workspace: Workspace }) {
  const { t } = useI18n();
  const id = workspace.id;
  const manager = workspace.role === "manager";
  const [actions, setActions] = useState<Action[] | null>(null);
  const [open, setOpen] = useState<Set<string>>(new Set());
  const [choosing, setChoosing] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  const fail = useCallback(
    (e: unknown) => setError(e instanceof ApiError ? e.message : t("common.requestFailed")),
    [t],
  );
  useEffect(() => {
    api.actions(id).then(setActions).catch(fail);
  }, [id, fail]);

  async function add(type: ActionType) {
    setError("");
    setBusy(true);
    setChoosing(false);
    try {
      const action = await api.createAction(id, type, t(`actions.defaultName.${type}`));
      setActions((list) => [...(list ?? []), action]);
      setOpen((s) => new Set(s).add(action.id)); // show the new block's settings right away
    } catch (e) {
      fail(e);
    } finally {
      setBusy(false);
    }
  }

  const toggle = (actionId: string) =>
    setOpen((s) => {
      const next = new Set(s);
      if (!next.delete(actionId)) next.add(actionId);
      return next;
    });

  return (
    <section className="panel">
      <div className="title-row">
        <h2 className="disp">{t("actions.title")}</h2>
        {manager && (
          <button disabled={busy} onClick={() => setChoosing(true)}>
            <Plus /> {t("actions.add")}
          </button>
        )}
      </div>
      {choosing && <TypeChooser onPick={(x) => void add(x)} onClose={() => setChoosing(false)} />}
      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
      {actions?.length === 0 && <p className="muted">{t("actions.empty")}</p>}
      <div className="action-list">
        {actions?.map((a) => (
          <ActionBlock
            key={a.id}
            workspaceId={id}
            action={a}
            manager={manager}
            open={open.has(a.id)}
            onToggle={() => toggle(a.id)}
            onChange={(next) => setActions((list) => list?.map((x) => (x.id === next.id ? next : x)) ?? null)}
            onRemoved={() => setActions((list) => list?.filter((x) => x.id !== a.id) ?? null)}
          />
        ))}
      </div>
    </section>
  );
}

/** Modal: choose which kind of action to add. */
function TypeChooser({ onPick, onClose }: { onPick: (t: ActionType) => void; onClose: () => void }) {
  const { t } = useI18n();
  const dialog = useRef<HTMLDialogElement>(null);
  const close = () => dialog.current?.close();
  const backdrop = useBackdropClose(dialog, close);
  useEffect(() => {
    dialog.current?.showModal();
  }, []);
  return (
    <dialog
      ref={dialog}
      className="modal"
      onClose={onClose}
      {...backdrop}
    >
      <div className="title-row">
        <h1 className="disp">{t("actions.chooseType")}</h1>
        <button className="icon" aria-label={t("common.close")} onClick={close}>
          ✕
        </button>
      </div>
      <ul className="list">
        {TYPES.map((x) => (
          <li key={x}>
            <span>{t(`actions.type.${x}`)}</span>
            <button onClick={() => onPick(x)}>{t("common.add")}</button>
          </li>
        ))}
      </ul>
    </dialog>
  );
}

/** The editable part of an action: what the block's inputs show until it is saved. */
interface Draft {
  name: string;
  enabled: boolean;
  compare_with: CompareWith[];
  cinemas: Cinema[];
}

const draftOf = (a: Action): Draft => ({
  name: a.name,
  enabled: a.enabled,
  compare_with: a.compare_with,
  cinemas: a.cinemas,
});
const byName = (a: Cinema, b: Cinema) => a.name.localeCompare(b.name) || a.id.localeCompare(b.id);
const sameSet = (a: string[], b: string[]) => a.length === b.length && a.every((x) => b.includes(x));

function ActionBlock({
  workspaceId,
  action,
  manager,
  open,
  onToggle,
  onChange,
  onRemoved,
}: {
  workspaceId: string;
  action: Action;
  manager: boolean;
  open: boolean;
  onToggle: () => void;
  onChange: (a: Action) => void;
  onRemoved: () => void;
}) {
  const { t } = useI18n();
  const [draft, setDraft] = useState<Draft>(() => draftOf(action));
  const [selecting, setSelecting] = useState(false);
  const [error, setError] = useState("");
  const bodyId = `action-${action.id}`;

  const draftIds = draft.cinemas.map((c) => c.id);
  const changes = {
    name: draft.name.trim() !== action.name,
    enabled: draft.enabled !== action.enabled,
    compare_with: !sameSet(draft.compare_with, action.compare_with),
    cinemas: !sameSet(
      draftIds,
      action.cinemas.map((c) => c.id),
    ),
  };
  const dirty = Object.values(changes).some(Boolean);

  useDirtySection(`action:${action.id}`, {
    dirty,
    reset: () => setDraft(draftOf(action)),
    save: async () => {
      // One request with only what differs; the server answers with the action as stored.
      const next = await api.updateAction(workspaceId, action.id, {
        ...(changes.name && { name: draft.name }),
        ...(changes.enabled && { enabled: draft.enabled }),
        ...(changes.compare_with && { compare_with: draft.compare_with }),
        ...(changes.cinemas && { cinema_ids: draftIds }),
      });
      onChange(next);
      setDraft(draftOf(next));
    },
  });

  async function remove() {
    if (!confirm(t("actions.deleteConfirm", { name: action.name }))) return;
    setError("");
    try {
      await api.deleteAction(workspaceId, action.id);
      onRemoved();
    } catch (e) {
      setError(e instanceof ApiError ? e.message : t("common.requestFailed"));
    }
  }

  const count = draft.cinemas.length;
  const shownName = draft.name.trim() || action.name;

  return (
    <article className={`action-block${draft.enabled ? "" : " off"}`}>
      <button
        className="action-head"
        aria-expanded={open}
        aria-controls={bodyId}
        aria-label={t("actions.expand", { name: shownName })}
        onClick={onToggle}
      >
        <Chevron className="chev" />
        <span className="action-title">
          <span className="kind">{t(`actions.type.${action.type}`)}</span>
          <span className="action-name">{shownName}</span>
        </span>
        <span className="action-summary muted">
          {count === 1 ? t("actions.cinemaCountOne") : t("actions.cinemaCount", { count })}
        </span>
        {dirty && <span className="tag unsaved">{t("dirty.marker")}</span>}
        <span className={`tag state${draft.enabled ? " on" : ""}`}>
          {draft.enabled ? t("actions.enabled") : t("actions.disabled")}
        </span>
      </button>

      {open && (
        <div className="action-body" id={bodyId}>
          {manager && (
            <input
              value={draft.name}
              onChange={(e) => setDraft({ ...draft, name: e.target.value })}
              maxLength={80}
              required
              aria-label={t("actions.name")}
            />
          )}

          <label className="switch">
            <input
              type="checkbox"
              role="switch"
              checked={draft.enabled}
              disabled={!manager}
              onChange={(e) => setDraft({ ...draft, enabled: e.target.checked })}
            />
            <span>{t("actions.enabled")}</span>
          </label>

          <fieldset className="stack compare">
            <legend className="label">{t("compare.title")}</legend>
            {COMPARE_WITH.map((option) => {
              const checked = draft.compare_with.includes(option);
              const last = checked && draft.compare_with.length === 1; // at least one must stay
              return (
                <label key={option} className="check">
                  <input
                    type="checkbox"
                    checked={checked}
                    disabled={!manager || last}
                    onChange={(e) =>
                      setDraft({
                        ...draft,
                        compare_with: COMPARE_WITH.filter((o) =>
                          o === option ? e.target.checked : draft.compare_with.includes(o),
                        ),
                      })
                    }
                  />
                  <span>{t(`compare.${option}`)}</span>
                </label>
              );
            })}
          </fieldset>

          <div className="stack">
            <div className="title-row">
              <h3 className="label">{t("cinemas.title")}</h3>
              {manager && (
                <button className="secondary" onClick={() => setSelecting(true)}>
                  <Plus /> {t("cinemas.add")}
                </button>
              )}
            </div>
            {count === 0 && <p className="muted">{t("cinemas.none")}</p>}
            <ul className="list">
              {draft.cinemas.map((c) => (
                <li key={c.id}>
                  <CinemaLabel cinema={c} />
                  {manager && (
                    <button
                      className="secondary"
                      aria-label={t("cinemas.remove", { name: c.name })}
                      onClick={() => setDraft({ ...draft, cinemas: draft.cinemas.filter((x) => x.id !== c.id) })}
                    >
                      {t("common.remove")}
                    </button>
                  )}
                </li>
              ))}
            </ul>
          </div>

          <p className="muted">{t("actions.notRunning")}</p>
          {error && (
            <p className="error" role="alert">
              {error}
            </p>
          )}
          {manager && (
            <div>
              <button className="danger" onClick={() => void remove()}>
                {t("actions.delete")}
              </button>
            </div>
          )}
        </div>
      )}

      {selecting && (
        <CinemaSelector
          workspaceId={workspaceId}
          selected={new Set(draftIds)}
          onAdd={(c) =>
            setDraft((d) => ({ ...d, cinemas: [...d.cinemas, c].sort(byName) }))
          }
          onClose={() => setSelecting(false)}
        />
      )}
    </article>
  );
}

export function CinemaLabel({ cinema }: { cinema: Cinema }) {
  const { t, formatNumber } = useI18n();
  return (
    <span className="row cinema-row">
      <CinemaPicture cinema={cinema} />
      <span className="cinema">
        <span>{cinema.name}</span>
        <span className="muted">
          <CityPopover cinema={cinema} />
          {cinema.distance_km !== null &&
            ` · ${t("cinemas.distance", { km: formatNumber(cinema.distance_km, { maximumFractionDigits: 1 }) })}`}
        </span>
      </span>
    </span>
  );
}

/** The cinema's picture (loaded from Kinoheld), or its initial if it has none. */
export function CinemaPicture({ cinema }: { cinema: { name: string; image_url: string | null } }) {
  return cinema.image_url ? (
    <img className="cinema-pic" src={cinema.image_url} alt="" loading="lazy" referrerPolicy="no-referrer" />
  ) : (
    <span className="cinema-pic placeholder" aria-hidden>
      {cinema.name[0]?.toUpperCase()}
    </span>
  );
}

/** The city; hovering, focusing or tapping it shows the full address in a popover. */
function CityPopover({ cinema }: { cinema: Cinema }) {
  const id = useId();
  const button = useRef<HTMLButtonElement>(null);
  const [pos, setPos] = useState<{ top: number; left: number } | null>(null);
  const [pinned, setPinned] = useState(false); // opened by tap/click: stays until dismissed

  function show() {
    const r = button.current?.getBoundingClientRect();
    if (r) setPos({ top: r.bottom + 6, left: Math.max(8, Math.min(r.left, window.innerWidth - 248)) });
  }
  function hide() {
    setPos(null);
    setPinned(false);
  }

  useEffect(() => {
    if (!pos) return;
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && (e.stopPropagation(), hide());
    const onOutside = (e: PointerEvent) => !button.current?.contains(e.target as Node) && hide();
    document.addEventListener("keydown", onKey, true);
    document.addEventListener("pointerdown", onOutside);
    window.addEventListener("scroll", hide, true);
    return () => {
      document.removeEventListener("keydown", onKey, true);
      document.removeEventListener("pointerdown", onOutside);
      window.removeEventListener("scroll", hide, true);
    };
  }, [pos]);

  return (
    <>
      <button
        ref={button}
        type="button"
        className="city-link"
        aria-describedby={pos ? id : undefined}
        aria-expanded={pos !== null}
        onMouseEnter={show}
        onMouseLeave={() => !pinned && hide()}
        onFocus={show}
        onBlur={() => !pinned && hide()}
        onClick={() => (pinned ? hide() : (show(), setPinned(true)))}
      >
        {cinema.city}
      </button>
      {pos && (
        <span role="tooltip" id={id} className="address-pop" style={{ top: pos.top, left: pos.left }}>
          {cinema.name}
          <br />
          {cinema.street}
          <br />
          {cinema.postcode} {cinema.city}
        </span>
      )}
    </>
  );
}
