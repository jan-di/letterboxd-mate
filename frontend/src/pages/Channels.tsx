import { useCallback, useEffect, useRef, useState } from "react";
import { api, ApiError, type Channel, type Channels as ChannelList, type LetterboxdUser, type PairingStatus, type TelegramPairing, type FilmSet } from "../api";
import { useDirtySection } from "../components/Dirty";
import { Chevron, Plus } from "../components/icons";
import { useBackdropClose } from "../components/useBackdropClose";
import { RelativeTime } from "../components/RelativeTime";
import { LANGS, useI18n, type Lang } from "../i18n";
import { AvatarStack } from "./LetterboxdUsers";
import { UsersList, UsersMode } from "./Actions";

type TestState = { state: "sending" } | { state: "ok" } | { state: "failed"; error: string };

/** The set's external channels (the feed is not listed), see docs/spec/ui.md#channels.
 * Only testing is immediate; removing, and a paired channel starts disabled and, like enabled, language and
 * users, is a draft saved with the bar. */
export default function Channels({
  set,
  usersVersion,
}: {
  set: FilmSet;
  usersVersion: number; // changes when the set's Letterboxd users change: reload
}) {
  const { t } = useI18n();
  const id = set.id;
  const manager = set.role === "manager";
  const [list, setList] = useState<ChannelList | null>(null);
  const [users, setUsers] = useState<LetterboxdUser[]>([]);
  const [adding, setAdding] = useState(false);
  const [tests, setTests] = useState<Record<string, TestState>>({});
  const [open, setOpen] = useState<Set<string>>(new Set());
  const [removed, setRemoved] = useState<Set<string>>(new Set()); // marked for removal, not removed yet
  const [fresh, setFresh] = useState<Set<string>>(new Set()); // paired in this visit, to be switched on
  const [error, setError] = useState("");

  const toggle = (channelId: string) =>
    setOpen((s) => {
      const next = new Set(s);
      if (!next.delete(channelId)) next.add(channelId);
      return next;
    });

  const message = useCallback((e: unknown) => (e instanceof ApiError ? e.message : t("common.requestFailed")), [t]);
  // Removing a Letterboxd user also changes the selections of channels, so both are reloaded.
  const load = useCallback(
    () => Promise.all([api.channels(id), api.letterboxdUsers(id)]).then(([c, u]) => (setList(c), setUsers(u))),
    [id],
  );
  useEffect(() => {
    load().catch((e) => setError(message(e)));
  }, [load, message, usersVersion]);

  async function test(c: Channel) {
    setTests((s) => ({ ...s, [c.id]: { state: "sending" } }));
    try {
      await api.testChannel(id, c.id);
      setTests((s) => ({ ...s, [c.id]: { state: "ok" } }));
    } catch (e) {
      setTests((s) => ({ ...s, [c.id]: { state: "failed", error: message(e) } }));
    }
    await load().catch(() => undefined); // shows the new "last message"
  }

  return (
    <section className="panel">
      <div className="title-row">
        <h2 className="disp">{t("channels.title")}</h2>
        {manager && list?.telegram_configured && (
          <button onClick={() => setAdding(true)}>
            <Plus /> {t("channels.add")}
          </button>
        )}
      </div>
      <p className="muted">{t("channels.intro")}</p>
      {list && !list.telegram_configured && <p className="muted">{t("channels.notConfigured")}</p>}
      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
      {list?.items.length === 0 && <p className="muted">{t("channels.empty")}</p>}
      <div className="action-list">
        {list?.items.map((c) => (
          <ChannelBlock
            key={c.id}
            setId={id}
            channel={c}
            fresh={fresh.has(c.id)}
            users={users}
            manager={manager}
            open={open.has(c.id)}
            onToggle={() => toggle(c.id)}
            result={tests[c.id]}
            onTest={() => void test(c)}
            removed={removed.has(c.id)}
            onRemove={() => setRemoved((r) => new Set(r).add(c.id))}
            onRestore={() =>
              setRemoved((r) => {
                const next = new Set(r);
                next.delete(c.id);
                return next;
              })
            }
            onRemoved={() => void load().catch((e) => setError(message(e)))}
            onChange={(next) =>
              setList((l) => (l ? { ...l, items: l.items.map((x) => (x.id === next.id ? next : x)) } : l))
            }
          />
        ))}
      </div>
      {adding && (
        <AddChannelDialog
          setId={id}
          onPaired={(channel) => {
            setFresh((s) => new Set(s).add(channel.id));
            setOpen((s) => new Set(s).add(channel.id));
          }}
          onClose={() => {
            setAdding(false);
            void load().catch((e) => setError(message(e)));
          }}
        />
      )}
    </section>
  );
}

interface Draft {
  enabled: boolean;
  language: Lang | null; // null: not a choice of this channel
  user_ids: string[] | null; // null: all users of the set
}

const draftOf = (c: Channel, fresh = false): Draft => ({ enabled: fresh || c.enabled, language: c.language, user_ids: c.letterboxd_users?.map((u) => u.id) ?? null });
const sameSet = (a: string[], b: string[]) => a.length === b.length && a.every((x) => b.includes(x));

function ChannelBlock({
  setId,
  channel: c,
  fresh,
  users,
  manager,
  open,
  onToggle,
  result,
  onTest,
  removed,
  onRemove,
  onRestore,
  onRemoved,
  onChange,
}: {
  setId: string;
  channel: Channel;
  fresh: boolean; // just paired: starts disabled on the server, the draft switches it on
  users: LetterboxdUser[]; // the set's Letterboxd users
  manager: boolean;
  open: boolean;
  onToggle: () => void;
  result: TestState | undefined;
  onTest: () => void;
  removed: boolean; // marked for removal: removed on save, restored by reset
  onRemove: () => void;
  onRestore: () => void;
  onRemoved: () => void; // after it was removed on the server
  onChange: (c: Channel) => void;
}) {
  const { t } = useI18n();
  const [draft, setDraft] = useState<Draft>(() => draftOf(c, fresh));
  const bodyId = `channel-${c.id}`;
  const chat = c.chat_type ? t(`channels.chat.${c.chat_type}` as never) : "";

  // Users removed from the set meanwhile are not part of a selection any more.
  const userIds = draft.user_ids && draft.user_ids.filter((x) => users.some((u) => u.id === x));
  const stored = c.letterboxd_users?.map((u) => u.id) ?? null;
  const changed = {
    enabled: draft.enabled !== c.enabled,
    language: draft.language !== c.language,
    users: (draft.user_ids === null) !== (stored === null) || (!!draft.user_ids && !sameSet(draft.user_ids, stored ?? [])),
  };
  const dirty = removed || changed.enabled || changed.language || changed.users;

  // A reload (e.g. after a Letterboxd user was removed) updates blocks without unsaved edits.
  const dirtyNow = useRef(dirty);
  dirtyNow.current = dirty;
  useEffect(() => {
    if (!dirtyNow.current) setDraft(draftOf(c));
  }, [c]);

  useDirtySection(`channel:${c.id}`, {
    dirty,
    reset: () => {
      onRestore();
      setDraft(draftOf(c, false));
    },
    save: async () => {
      if (removed) {
        await api.deleteChannel(setId, c.id);
        onRemoved();
        return;
      }
      if (changed.users && userIds?.length === 0) throw new Error(t("users.atLeastOne"));
      const next = await api.updateChannel(setId, c.id, {
        ...(changed.enabled ? { enabled: draft.enabled } : {}),
        ...(changed.language && draft.language ? { language: draft.language } : {}),
        ...(changed.users ? { letterboxd_user_ids: userIds } : {}),
      });
      onChange(next);
      setDraft(draftOf(next));
    },
  });

  return (
    <article className={`action-block${open ? " open" : ""}${draft.enabled && !removed ? "" : " off"}`}>
      <button
        className="action-head"
        aria-expanded={open}
        aria-controls={bodyId}
        aria-label={t("channels.expand", { name: c.title })}
        onClick={onToggle}
      >
        <Chevron className="chev" />
        <span className="action-title">
          <span className="kind">{t(`channels.type.${c.type}`)}</span>
          <span className="action-line">
            <span className="action-name">{c.title}</span>
            <span className="action-summary muted">{chat}</span>
          </span>
        </span>
        {userIds && <AvatarStack users={users.filter((u) => userIds.includes(u.id))} />}
        {removed ? (
          <span className="tag state">{t("settings.removed")}</span>
        ) : draft.enabled ? (
          <span className={`tag state${c.last_ok === true ? " on" : c.last_ok === false ? " bad" : ""}`}>
            {c.last_ok === null ? t("channels.never") : c.last_ok ? t("channels.ok") : t("channels.failed")}
          </span>
        ) : (
          <span className="tag state">{t("actions.disabled")}</span>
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
                onChange={(e) => setDraft((d) => ({ ...d, enabled: e.target.checked }))}
              />
              <span>{t("actions.enabled")}</span>
            </label>
            <UsersMode
              users={users}
              value={userIds}
              disabled={!manager}
              onChange={(user_ids) => setDraft((d) => ({ ...d, user_ids }))}
            />
            {draft.language && (
              <label className="inline-field">
                <span>{t("channels.language")}</span>
                <select
                  value={draft.language}
                  disabled={!manager}
                  onChange={(e) => setDraft((d) => ({ ...d, language: e.target.value as Lang }))}
                >
                  {LANGS.map((l) => (
                    <option key={l.code} value={l.code}>
                      {l.label}
                    </option>
                  ))}
                </select>
              </label>
            )}
          </div>
          {userIds && (
            <UsersList
              users={users}
              value={userIds}
              disabled={!manager}
              onChange={(user_ids) => setDraft((d) => ({ ...d, user_ids }))}
            />
          )}
          <p className="muted">{chat}</p>
          <p className={c.last_ok === false ? "error" : "muted"}>
            {c.last_attempt_at ? (
              <>
                {t("channels.lastSend")} <RelativeTime iso={c.last_attempt_at} />:{" "}
                {c.last_ok ? t("channels.ok") : t("channels.failedWith", { error: c.last_error ?? "" })}
              </>
            ) : (
              t("channels.neverSent")
            )}
          </p>
          {result && (
            <p className={result.state === "failed" ? "error" : "muted"} role="status">
              {result.state === "sending"
                ? t("channels.testing")
                : result.state === "ok"
                  ? t("channels.testOk")
                  : t("channels.testFailed", { error: result.error })}
            </p>
          )}
          {manager && (
            <div className="row">
              <button className="secondary" disabled={result?.state === "sending"} onClick={onTest}>
                {t("channels.test")}
              </button>
              {removed ? (
                <button className="secondary" onClick={onRestore}>
                  {t("settings.undo")}
                </button>
              ) : (
                <button className="danger" onClick={onRemove}>
                  {t("channels.remove")}
                </button>
              )}
            </div>
          )}
        </div>
      )}
    </article>
  );
}

const POLL_MS = 2000;

/** The assistant that connects a Telegram chat: choose the kind, follow the steps, wait for the
 * bot to hear from the chat (docs/spec/channels.md#pairing-adding-a-channel). */
function AddChannelDialog({
  setId,
  onPaired,
  onClose,
}: {
  setId: string;
  onPaired: (channel: Channel) => void;
  onClose: () => void;
}) {
  const { t } = useI18n();
  const dialog = useRef<HTMLDialogElement>(null);
  const close = () => dialog.current?.close(); // fires onClose, which hands control back
  const backdrop = useBackdropClose(dialog, close);
  useEffect(() => {
    dialog.current?.showModal();
  }, []);

  const [step, setStep] = useState<"type" | "chat" | "pair">("type");
  const [pairing, setPairing] = useState<TelegramPairing | null>(null);
  const [error, setError] = useState("");

  async function start(chat: "private" | "group") {
    setError("");
    try {
      setPairing(await api.createTelegramPairing(setId, chat));
      setStep("pair");
    } catch (e) {
      setError(e instanceof ApiError ? e.message : t("common.requestFailed"));
    }
  }

  return (
    <dialog ref={dialog} className="modal" onClose={onClose} {...backdrop}>
      <div className="title-row">
        <h1 className="disp">{t("channels.add")}</h1>
        <button className="icon" aria-label={t("common.close")} onClick={close}>
          ✕
        </button>
      </div>
      {step === "type" && (
        <>
          <p>{t("channels.chooseType")}</p>
          <ul className="list">
            <li>
              <span>{t("channels.type.telegram")}</span>
              <button onClick={() => setStep("chat")}>{t("common.add")}</button>
            </li>
          </ul>
        </>
      )}
      {step === "chat" && (
        <>
          <p>{t("channels.telegram.choose")}</p>
          <ul className="list">
            <li>
              <span>
                {t("channels.chat.private")}
                <br />
                <span className="muted">{t("channels.telegram.privateDesc")}</span>
              </span>
              <button onClick={() => void start("private")}>{t("common.add")}</button>
            </li>
            <li>
              <span>
                {t("channels.chat.group")}
                <br />
                <span className="muted">{t("channels.telegram.groupDesc")}</span>
              </span>
              <button onClick={() => void start("group")}>{t("common.add")}</button>
            </li>
          </ul>
        </>
      )}
      {step === "pair" && pairing && (
        <Pairing
          setId={setId}
          pairing={pairing}
          onPaired={onPaired}
          onRestart={() => {
            setPairing(null);
            setStep("chat");
          }}
          onDone={close}
        />
      )}
      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
    </dialog>
  );
}

function Pairing({
  setId,
  pairing,
  onPaired,
  onRestart,
  onDone,
}: {
  setId: string;
  pairing: TelegramPairing;
  onPaired: (channel: Channel) => void;
  onRestart: () => void;
  onDone: () => void;
}) {
  const { t } = useI18n();
  const [status, setStatus] = useState<PairingStatus | null>(null);
  const [now, setNow] = useState(() => Date.now());
  const [copied, setCopied] = useState(false);
  const finished = status?.status === "done" || status?.status === "expired";
  const paired = status?.status === "done" ? status.channel : null;
  useEffect(() => {
    if (paired) onPaired(paired);
  }, [paired]); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    if (finished) return;
    const timer = setInterval(() => {
      setNow(Date.now());
      api
        .telegramPairing(setId, pairing.id)
        .then(setStatus)
        .catch(() => undefined); // a failed poll is simply tried again
    }, POLL_MS);
    return () => clearInterval(timer);
  }, [setId, pairing.id, finished]);

  if (status?.status === "done" && status.channel) {
    return (
      <>
        <p>{t("channels.telegram.connected", { name: status.channel.title })}</p>
        <p className="muted">{t("channels.telegram.connectedNote")}</p>
        <div className="end">
          <button onClick={onDone}>{t("common.done")}</button>
        </div>
      </>
    );
  }
  if (status?.status === "expired") {
    return (
      <>
        <p className="error">{t("channels.telegram.expired")}</p>
        <div className="end">
          <button onClick={onRestart}>{t("channels.telegram.again")}</button>
        </div>
      </>
    );
  }

  const left = Math.max(0, Math.round((new Date(pairing.expires_at).getTime() - now) / 1000));
  const time = `${Math.floor(left / 60)}:${String(left % 60).padStart(2, "0")}`;
  async function copy() {
    await navigator.clipboard?.writeText(pairing.command).catch(() => undefined);
    setCopied(true);
  }
  return (
    <>
      <ol>
        <li>{t(`channels.telegram.step1.${pairing.chat}`)}</li>
        <li>{t("channels.telegram.step2")}</li>
      </ol>
      <p className="row">
        <a className="btn" href={pairing.url} target="_blank" rel="noreferrer">
          {t("channels.telegram.open")}
        </a>
        <span className="muted">{t("channels.telegram.botName")}</span>
        <code>@{pairing.bot_username}</code>
      </p>
      <p className="muted">{t(pairing.chat === "group" ? "channels.telegram.manual.group" : "channels.telegram.manual")}</p>
      <p className="row">
        <code>{pairing.command}</code>
        <button className="secondary" onClick={() => void copy()}>
          {copied ? t("channels.telegram.copied") : t("channels.telegram.copy")}
        </button>
      </p>
      {status?.error && (
        <p className="error" role="alert">
          {t("channels.telegram.problem", { error: status.error })}
        </p>
      )}
      <p className="muted" role="status">
        {t("channels.telegram.waiting", { time })}
      </p>
    </>
  );
}
