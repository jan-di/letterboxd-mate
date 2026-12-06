import { useCallback, useEffect, useId, useRef, useState } from "react";
import { RelativeTime } from "../components/RelativeTime";
import {
  api,
  ApiError,
  type Action,
  type ActionChanges,
  type ActionType,
  type ActivityType,
  type Cinema,
  type CompareWith,
  type LetterboxdList,
  type LetterboxdUser,
  type ListSort,
  type FilmSet,
} from "../api";
import { useDirtySection } from "../components/Dirty";
import { Chevron, Plus } from "../components/icons";
import { useBackdropClose } from "../components/useBackdropClose";
import { useI18n, type I18n } from "../i18n";
import CinemaSelector from "./CinemaSelector";
import { AvatarStack } from "./LetterboxdUsers";
import ListSelector, { ListLabel } from "./ListSelector";

const TYPES: ActionType[] = ["cinema_program", "activity", "track_list", "track_dynamic_list"];
const COMPARE_WITH: CompareWith[] = ["watchlist", "watched"];
const MIN_RATINGS = [0.5, 1, 1.5, 2, 2.5, 3, 3.5, 4, 4.5, 5];
const ACTIVITY_TYPES: ActivityType[] = ["diary", "review", "watchlist", "like", "rating"];
const SORTS: ListSort[] = [
  "popularity",
  "popularity_week",
  "popularity_month",
  "popularity_year",
  "rating_high",
  "rating_low",
  "release_latest",
  "release_earliest",
  "duration_longest",
  "duration_shortest",
  "film_name",
];
const MAX_LIMIT = 1000;

/** Shown in this order, then by title (ties keep the order of creation). */
const TYPE_ORDER: ActionType[] = ["activity", "track_list", "track_dynamic_list", "cinema_program"];

function sortActions(actions: Action[], t: I18n["t"]): Action[] {
  return [...actions].sort(
    (a, b) =>
      TYPE_ORDER.indexOf(a.type) - TYPE_ORDER.indexOf(b.type) ||
      actionTitle(a, t).localeCompare(actionTitle(b, t)),
  );
}

/** The title of an action, derived from its identifying setting (docs/spec/actions.md); for
 * activity the number of activity types, taken from the draft while editing. */
export function actionTitle(action: Action, t: I18n["t"], draftCount?: number): string {
  switch (action.type) {
    case "cinema_program":
      if (action.cinema) return action.cinema.name;
      break;
    case "track_list":
      if (action.list) return action.list.name;
      break;
    case "track_dynamic_list":
      if (action.sort) return t("dynamic.summary", { order: t(`sort.${action.sort}`), limit: action.limit ?? "?" });
      break;
    case "activity": {
      const count = (draftCount ?? action.activity_types?.length) as number;
      return count === 1 ? t("actions.activityCountOne") : t("actions.activityCount", { count });
    }
  }
  return t(`actions.type.${action.type}`);
}

const isNew = (a: Action) => a.id.startsWith("new:");
let newCounter = 0;

/** An action that was added but not created yet, with the settings a new action starts with
 * (the same as the server's, docs/spec/actions.md). */
function newAction(type: ActionType, what: { cinema?: Cinema; list?: LetterboxdList } = {}): Action {
  const tracks = type === "track_list" || type === "track_dynamic_list";
  return {
    id: `new:${++newCounter}`,
    type,
    enabled: true,
    compare_with: type === "cinema_program" ? ["watchlist"] : null,
    min_rating: null,
    cinema: what.cinema ?? null,
    activity_types: type === "activity" ? [...ACTIVITY_TYPES] : null,
    list: what.list ?? null,
    track_next_unwatched: tracks ? true : null,
    show_rank: tracks ? true : null,
    sort: type === "track_dynamic_list" ? "popularity" : null,
    limit: type === "track_dynamic_list" ? 100 : null,
    letterboxd_users: null,
    last_attempt_at: null,
    last_ok: null,
    last_error: null,
  };
}

/** The set's actions as stacked, collapsed-by-default blocks (docs/spec/ui.md). */
export default function Actions({
  set,
  usersVersion,
}: {
  set: FilmSet;
  usersVersion: number; // changes when the set's Letterboxd users change: reload
}) {
  const { t } = useI18n();
  const id = set.id;
  const manager = set.role === "manager";
  const [actions, setActions] = useState<Action[] | null>(null);
  const [users, setUsers] = useState<LetterboxdUser[]>([]);
  const [open, setOpen] = useState<Set<string>>(new Set());
  const [step, setStep] = useState<"type" | "cinema" | "list" | null>(null);
  const [removed, setRemoved] = useState<Set<string>>(new Set()); // marked for deletion, not deleted yet
  const [pending, setPending] = useState<Action[]>([]); // added, not created yet (ids "new:...")
  const [error, setError] = useState("");

  const fail = useCallback(
    (e: unknown) => setError(e instanceof ApiError ? e.message : t("common.requestFailed")),
    [t],
  );
  // Removing a Letterboxd user also changes the selections of actions, so both are reloaded.
  useEffect(() => {
    Promise.all([api.actions(id), api.letterboxdUsers(id)])
      .then(([a, u]) => (setActions(a), setUsers(u)))
      .catch(fail);
  }, [id, usersVersion, fail]);

  /** Add an action to the draft; it is created (with its settings) when the page is saved. */
  function add(preview: Action) {
    setPending((list) => [...list, preview]);
    setOpen((s) => new Set(s).add(preview.id)); // show the new block's settings right away
  }

  function pick(type: ActionType) {
    if (type === "cinema_program") setStep("cinema");
    else if (type === "track_list") setStep("list");
    else {
      setStep(null);
      add(newAction(type));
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
          <button onClick={() => setStep("type")}>
            <Plus /> {t("actions.add")}
          </button>
        )}
      </div>
      {step === "type" && <TypeChooser onPick={pick} onClose={() => setStep(null)} />}
      {step === "cinema" && (
        <CinemaSelector
          setId={id}
          selected={new Set([...(actions ?? []), ...pending].flatMap((a) => (a.cinema ? [a.cinema.id] : [])))}
          onAdd={async (c) => (add(newAction("cinema_program", { cinema: c })), "")}
          onClose={() => setStep(null)}
        />
      )}
      {step === "list" && (
        <ListSelector
          setId={id}
          onSelect={async (l) => (add(newAction("track_list", { list: l })), "")}
          onClose={() => setStep(null)}
        />
      )}
      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
      {actions?.length === 0 && pending.length === 0 && <p className="muted">{t("actions.empty")}</p>}
      <div className="action-list">
        {sortActions([...(actions ?? []), ...pending], t).map((a) => (
          <ActionBlock
            key={a.id}
            setId={id}
            action={a}
            isNew={isNew(a)}
            removed={removed.has(a.id)}
            onMarkRemoved={() => setRemoved((r) => new Set(r).add(a.id))}
            onRestore={() =>
              setRemoved((r) => {
                const next = new Set(r);
                next.delete(a.id);
                return next;
              })
            }
            users={users}
            manager={manager}
            hasActivityAction={[...(actions ?? []), ...pending].some(
              (x) => x.type === "activity" && x.enabled && !removed.has(x.id),
            )}
            open={open.has(a.id)}
            onToggle={() => toggle(a.id)}
            onChange={(next) => setActions((list) => list?.map((x) => (x.id === next.id ? next : x)) ?? null)}
            onCreated={(created) => {
              setPending((list) => list.filter((x) => x.id !== a.id));
              setActions((list) => [...(list ?? []), created]);
              setOpen((s) => (s.has(a.id) ? new Set(s).add(created.id) : s));
            }}
            onRemoved={() => {
              setPending((list) => list.filter((x) => x.id !== a.id));
              setActions((list) => list?.filter((x) => x.id !== a.id) ?? null);
            }}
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
  enabled: boolean;
  user_ids: string[] | null; // null: all users of the set
  compare_with: CompareWith[];
  min_rating: string; // "": no minimum
  activity_types: ActivityType[];
  track_next_unwatched: boolean;
  show_rank: boolean;
  sort: ListSort;
  limit: string; // as typed; validated on save
}

const draftOf = (a: Action): Draft => ({
  enabled: a.enabled,
  user_ids: a.letterboxd_users?.map((u) => u.id) ?? null,
  compare_with: a.compare_with ?? [],
  min_rating: a.min_rating === null ? "" : String(a.min_rating),
  activity_types: a.activity_types ?? [],
  track_next_unwatched: a.track_next_unwatched ?? false,
  show_rank: a.show_rank ?? false,
  sort: a.sort ?? "popularity",
  limit: String(a.limit ?? ""),
});
const sameSet = (a: string[], b: string[]) => a.length === b.length && a.every((x) => b.includes(x));

/** Which settings of the draft differ from the stored action (only those of the action's type). */
function changesOf(action: Action, draft: Draft): Record<string, boolean> {
  const stored = action.letterboxd_users?.map((u) => u.id) ?? null;
  const c: Record<string, boolean> = {
    enabled: draft.enabled !== action.enabled,
    users: (draft.user_ids === null) !== (stored === null) || (!!draft.user_ids && !sameSet(draft.user_ids, stored ?? [])),
  };
  switch (action.type) {
    case "cinema_program":
      c.compare_with = !sameSet(draft.compare_with, action.compare_with ?? []);
      c.min_rating = draft.min_rating !== (action.min_rating === null ? "" : String(action.min_rating));
      break;
    case "activity":
      c.activity_types = !sameSet(draft.activity_types, action.activity_types ?? []);
      break;
    case "track_dynamic_list":
      c.sort = draft.sort !== action.sort;
      c.limit = draft.limit.trim() !== String(action.limit);
      break;
  }
  if (action.type === "track_list" || action.type === "track_dynamic_list") {
    c.track_next_unwatched = draft.track_next_unwatched !== action.track_next_unwatched;
    c.show_rank = draft.show_rank !== action.show_rank;
  }
  return c;
}

/** The request body for what differs; throws a readable message if the draft is invalid. */
function requestOf(draft: Draft, changes: Record<string, boolean>, userIds: string[] | null): ActionChanges {
  const body: ActionChanges = {};
  if (changes.enabled) body.enabled = draft.enabled;
  if (changes.users) body.letterboxd_user_ids = userIds;
  if (changes.compare_with) body.compare_with = draft.compare_with;
  if (changes.min_rating) body.min_rating = draft.min_rating === "" ? null : Number(draft.min_rating);
  if (changes.activity_types) body.activity_types = draft.activity_types;
  if (changes.track_next_unwatched) body.track_next_unwatched = draft.track_next_unwatched;
  if (changes.show_rank) body.show_rank = draft.show_rank;
  if (changes.sort) body.sort = draft.sort;
  if (changes.limit) {
    const n = Number(draft.limit);
    if (!/^\d+$/.test(draft.limit.trim()) || n < 1 || n > MAX_LIMIT) throw new LimitError();
    body.limit = n;
  }
  return body;
}

class LimitError extends Error {}
class NoUsersError extends Error {}

function ActionBlock({
  setId,
  action,
  isNew,
  removed,
  onMarkRemoved,
  onRestore,
  users,
  manager,
  hasActivityAction,
  open,
  onToggle,
  onChange,
  onCreated,
  onRemoved,
}: {
  setId: string;
  action: Action;
  isNew: boolean; // added in this draft: created on save, discarded by reset
  removed: boolean; // marked for deletion: deleted on save, restored by reset
  onMarkRemoved: () => void;
  onRestore: () => void;
  users: LetterboxdUser[]; // the set's Letterboxd users
  manager: boolean;
  hasActivityAction: boolean; // the set has an enabled Activity action (else Show rank has no effect)
  open: boolean;
  onToggle: () => void;
  onChange: (a: Action) => void;
  onCreated: (a: Action) => void;
  onRemoved: () => void;
}) {
  const { t } = useI18n();
  const [draft, setDraft] = useState<Draft>(() => draftOf(action));
  const bodyId = `action-${action.id}`;
  const [test, setTest] = useState<{ state: "sending" } | { state: "queued" } | { state: "failed"; error: string }>();

  async function runTest() {
    setTest({ state: "sending" });
    try {
      await api.testAction(setId, action.id);
      setTest({ state: "queued" });
    } catch (e) {
      setTest({ state: "failed", error: e instanceof ApiError ? e.message : t("common.requestFailed") });
    }
  }

  // Users removed from the set meanwhile are not part of a selection any more.
  const userIds = draft.user_ids && draft.user_ids.filter((x) => users.some((u) => u.id === x));
  const changes = changesOf(action, draft);
  const dirty = isNew || removed || Object.values(changes).some(Boolean);

  // A reload (e.g. after a Letterboxd user was removed) updates blocks without unsaved edits.
  const dirtyNow = useRef(dirty);
  dirtyNow.current = dirty;
  useEffect(() => {
    if (!dirtyNow.current) setDraft(draftOf(action));
  }, [action]);

  useDirtySection(`action:${action.id}`, {
    dirty,
    reset: () => {
      if (isNew) onRemoved();
      else (onRestore(), setDraft(draftOf(action)));
    },
    save: async () => {
      if (removed) {
        await api.deleteAction(setId, action.id);
        onRemoved();
        return;
      }
      // One request with only what differs; the server answers with the action as stored.
      let body: ActionChanges;
      try {
        if (changes.users && userIds?.length === 0) throw new NoUsersError();
        body = requestOf(draft, changes, userIds);
      } catch (e) {
        if (e instanceof LimitError) throw new Error(t("dynamic.limitInvalid", { max: MAX_LIMIT }));
        if (e instanceof NoUsersError) throw new Error(t("users.atLeastOne"));
        throw e;
      }
      if (isNew) {
        // Created with the server's defaults, then the draft's differences are applied.
        const created = await api.createAction(setId, {
          type: action.type,
          ...(action.cinema ? { cinema_id: action.cinema.id } : {}),
          ...(action.list ? { list_id: action.list.id } : {}),
        });
        // Swap the block for the stored action only once the draft is applied, so the remounted
        // block never shows (or keeps) the defaults.
        let stored = created;
        try {
          const rest = requestOf(draft, changesOf(created, draft), userIds);
          if (Object.keys(rest).length > 0) stored = await api.updateAction(setId, created.id, rest);
        } catch (e) {
          onCreated(created); // exists now; the settings stay unsaved on it
          throw e;
        }
        onCreated(stored);
        return;
      }
      const next = await api.updateAction(setId, action.id, body);
      onChange(next);
      setDraft(draftOf(next));
    },
  });

  function remove() {
    if (isNew) onRemoved(); // never created: just discard
    else onMarkRemoved();
  }

  const title = actionTitle(action, t, draft.activity_types.length);
  const kind = t(`actions.type.${action.type}`);
  const set = (patch: Partial<Draft>) => setDraft((d) => ({ ...d, ...patch }));

  let summary = "";
  switch (action.type) {
    case "cinema_program":
      summary = action.cinema?.city ?? "";
      break;
    case "track_list":
      summary = action.list ? t("list.films", { count: action.list.film_count }) : "";
      break;
  }

  return (
    <article className={`action-block${open ? " open" : ""}${draft.enabled && !removed ? "" : " off"}`}>
      <button
        className="action-head"
        aria-expanded={open}
        aria-controls={bodyId}
        aria-label={t("actions.expand", { name: title })}
        onClick={onToggle}
      >
        <Chevron className="chev" />
        <span className="action-title">
          <span className="kind">{kind}</span>
          {(title !== kind || summary) && (
            <span className="action-line">
              {title !== kind && <span className="action-name">{title}</span>}
              <span className="action-summary muted">{summary}</span>
            </span>
          )}
        </span>
        {userIds && <AvatarStack users={users.filter((u) => userIds.includes(u.id))} />}
        {removed ? (
          <span className="tag state">{t("settings.removed")}</span>
        ) : !draft.enabled ? (
          <span className="tag state">{t("actions.disabled")}</span>
        ) : (
          <span className={`tag state${action.last_ok === false ? " bad" : " on"}`}>
            {action.last_ok === null ? t("actions.enabled") : action.last_ok ? t("channels.ok") : t("channels.failed")}
          </span>
        )}
      </button>

      {open && (
        <div className="action-body" id={bodyId}>
          <div className="basic-row">
            <label className="switch">
              <input
                type="checkbox"
                role="switch"
                checked={draft.enabled}
                disabled={!manager}
                onChange={(e) => set({ enabled: e.target.checked })}
              />
              <span>{t("actions.enabled")}</span>
            </label>
            <UsersMode
              users={users}
              value={userIds}
              disabled={!manager}
              onChange={(user_ids) => set({ user_ids })}
            />
          </div>
          {userIds && (
            <UsersList users={users} value={userIds} disabled={!manager} onChange={(user_ids) => set({ user_ids })} />
          )}

          {action.type === "cinema_program" && (
            <>
              <CheckSet
                legend={t("compare.title")}
                options={COMPARE_WITH}
                label={(o) => t(`compare.${o}`)}
                value={draft.compare_with}
                disabled={!manager}
                onChange={(compare_with) => set({ compare_with })}
              />
              {draft.compare_with.includes("watched") && (
                <label>
                  {t("compare.minRating")}
                  <select
                    value={draft.min_rating}
                    disabled={!manager}
                    onChange={(e) => set({ min_rating: e.target.value })}
                  >
                    <option value="">{t("compare.anyRating")}</option>
                    {MIN_RATINGS.map((r) => (
                      <option key={r} value={String(r)}>
                        {"★".repeat(Math.floor(r)) + (r % 1 ? "½" : "")} ({r})
                      </option>
                    ))}
                  </select>
                </label>
              )}
              {action.cinema && (
                <div className="stack">
                  <h3 className="label">{t("cinemas.title")}</h3>
                  <CinemaLabel cinema={action.cinema} />
                </div>
              )}
            </>
          )}

          {action.type === "activity" && (
            <CheckSet
              legend={t("activity.title")}
              options={ACTIVITY_TYPES}
              label={(o) => t(`activity.${o}`)}
              value={draft.activity_types}
              disabled={!manager}
              onChange={(activity_types) => set({ activity_types })}
            />
          )}

          {action.type === "track_list" && action.list && (
            <div className="stack">
              <h3 className="label">{t("list.title")}</h3>
              <ListLabel list={action.list} />
            </div>
          )}

          {action.type === "track_dynamic_list" && (
            <div className="stack dynamic">
              <label>
                {t("dynamic.order")}
                <select
                  value={draft.sort}
                  disabled={!manager}
                  onChange={(e) => set({ sort: e.target.value as ListSort })}
                >
                  {SORTS.map((o) => (
                    <option key={o} value={o}>
                      {t(`sort.${o}`)}
                    </option>
                  ))}
                </select>
              </label>
              <label>
                {t("dynamic.limit")}
                <input
                  type="number"
                  inputMode="numeric"
                  min={1}
                  max={MAX_LIMIT}
                  value={draft.limit}
                  disabled={!manager}
                  onChange={(e) => set({ limit: e.target.value })}
                />
                <span className="muted">{t("dynamic.limitHelp", { max: MAX_LIMIT })}</span>
              </label>
            </div>
          )}

          {(action.type === "track_list" || action.type === "track_dynamic_list") && (
            <div className="stack">
              <label className="check">
                <input
                  type="checkbox"
                  checked={draft.track_next_unwatched}
                  disabled={!manager}
                  onChange={(e) => set({ track_next_unwatched: e.target.checked })}
                />
                <span>{t("track.nextUnwatched")}</span>
              </label>
              <label className="check">
                <input
                  type="checkbox"
                  checked={draft.show_rank}
                  disabled={!manager || !hasActivityAction}
                  onChange={(e) => set({ show_rank: e.target.checked })}
                />
                <span className={hasActivityAction ? undefined : "muted"}>
                  {t("track.showRank")}
                  {!hasActivityAction && ` (${t("track.showRankNeedsActivity")})`}
                </span>
              </label>
            </div>
          )}

          {action.last_attempt_at && (
            <p className={action.last_ok ? "muted" : "error"}>
              {t("actions.lastRun")} <RelativeTime iso={action.last_attempt_at} />:{" "}
              {action.last_ok ? t("channels.ok") : t("channels.failedWith", { error: action.last_error ?? "" })}
            </p>
          )}
          {test && (
            <p className={test.state === "failed" ? "error" : "muted"} role="status">
              {test.state === "sending"
                ? t("actions.testing")
                : test.state === "queued"
                  ? t("actions.testQueued")
                  : test.error}
            </p>
          )}
          {manager && (
            <div className="end">
              {!isNew && !removed && (
                <button
                  className="secondary"
                  disabled={dirty || test?.state === "sending"}
                  title={dirty ? t("actions.testNeedsSave") : undefined}
                  onClick={() => void runTest()}
                >
                  {t("actions.test")}
                </button>
              )}
              {removed ? (
                <button className="secondary" onClick={onRestore}>
                  {t("settings.undo")}
                </button>
              ) : (
                <button className="danger" onClick={remove}>
                  {t("actions.delete")}
                </button>
              )}
            </div>
          )}
        </div>
      )}

    </article>
  );
}

/** Basic control of every action: all Letterboxd users of the set, or only some of them. */
export function UsersMode({
  users,
  value,
  disabled,
  onChange,
}: {
  users: LetterboxdUser[];
  value: string[] | null;
  disabled: boolean;
  onChange: (ids: string[] | null) => void;
}) {
  const { t } = useI18n();
  return (
    <label className="inline-field">
      <span>{t("users.title")}</span>
      <select
        value={value === null ? "all" : "selected"}
        disabled={disabled}
        onChange={(e) => onChange(e.target.value === "all" ? null : users.map((u) => u.id))}
      >
        <option value="all">{t("users.all")}</option>
        <option value="selected" disabled={users.length === 0}>
          {t("users.selected")}
        </option>
      </select>
    </label>
  );
}

/** The users an action is restricted to; at least one must stay selected. */
export function UsersList({
  users,
  value,
  disabled,
  onChange,
}: {
  users: LetterboxdUser[];
  value: string[];
  disabled: boolean;
  onChange: (ids: string[]) => void;
}) {
  return (
    <ul className="list sub">
      {users.map((u) => {
        const checked = value.includes(u.id);
        return (
          <li key={u.id}>
            <label className="check">
              <input
                type="checkbox"
                checked={checked}
                disabled={disabled || (checked && value.length === 1)}
                onChange={(e) =>
                  onChange(users.filter((x) => (x.id === u.id ? e.target.checked : value.includes(x.id))).map((x) => x.id))
                }
              />
              <span>
                {u.display_name}
                <span className="muted"> @{u.username}</span>
              </span>
            </label>
          </li>
        );
      })}
    </ul>
  );
}

/** A group of checkboxes (any may be unchecked); the value keeps option order. */
function CheckSet<T extends string>({
  legend,
  options,
  label,
  value,
  disabled,
  onChange,
}: {
  legend: string;
  options: readonly T[];
  label: (option: T) => string;
  value: T[];
  disabled: boolean;
  onChange: (value: T[]) => void;
}) {
  return (
    <fieldset className="stack compare">
      <legend className="label">{legend}</legend>
      {options.map((option) => {
        const checked = value.includes(option);
        return (
          <label key={option} className="check">
            <input
              type="checkbox"
              checked={checked}
              disabled={disabled}
              onChange={(e) => onChange(options.filter((o) => (o === option ? e.target.checked : value.includes(o))))}
            />
            <span>{label(option)}</span>
          </label>
        );
      })}
    </fieldset>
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
