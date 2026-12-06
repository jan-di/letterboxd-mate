import { useEffect, useState } from "react";
import { Navigate, useParams } from "react-router-dom";
import {
  api,
  ApiError,
  type CacheKind,
  type CachedCinema,
  type CachedEntry,
  type CachedLetterboxdList,
  type CachedLetterboxdUser,
} from "../api";
import { useI18n } from "../i18n";
import { CinemaPicture } from "./Actions";

const PAGE = 50;

/** Read-only browser for the cached Letterboxd member profiles. */
function LetterboxdUsersCache() {
  const { t, formatDateTime } = useI18n();
  const [q, setQ] = useState("");
  const [query, setQuery] = useState(""); // debounced q
  const [offset, setOffset] = useState(0);
  const [data, setData] = useState<{ total: number; items: CachedLetterboxdUser[] } | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    const timer = setTimeout(() => {
      setQuery(q);
      setOffset(0);
    }, 250);
    return () => clearTimeout(timer);
  }, [q]);

  useEffect(() => {
    let current = true;
    api
      .adminCachedLetterboxdUsers(query, PAGE, offset)
      .then((d) => current && (setData(d), setError("")))
      .catch((e) => current && setError(e instanceof ApiError ? e.message : t("common.requestFailed")));
    return () => {
      current = false;
    };
  }, [query, offset, t]);

  return (
    <>
      <label>
        {t("admin.search")}
        <input
          value={q}
          onChange={(e) => setQ(e.target.value)}
          placeholder={t("admin.searchPlaceholder")}
          maxLength={100}
        />
      </label>
      {error && <p className="error">{error}</p>}
      {data === null ? (
        <p className="muted">{t("common.loading")}</p>
      ) : data.items.length === 0 ? (
        <p className="muted">{t("admin.noEntries")}</p>
      ) : (
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>{t("admin.colUser")}</th>
                <th>{t("admin.colId")}</th>
                <th>{t("admin.colFetched")}</th>
                <th>{t("admin.colSets")}</th>
              </tr>
            </thead>
            <tbody>
              {data.items.map((u) => (
                <tr key={u.id}>
                  <td>
                    {u.display_name}
                    <span className="muted"> @{u.username}</span>
                  </td>
                  <td>
                    <code>{u.id}</code>
                  </td>
                  <td>
                    {formatDateTime(u.fetched_at)}
                    {u.stale && <span className="muted"> {t("admin.stale")}</span>}
                  </td>
                  <td>{u.set_count}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {data && data.total > PAGE && (
        <p className="row">
          <button className="secondary" disabled={offset === 0} onClick={() => setOffset(offset - PAGE)}>
            {t("admin.prev")}
          </button>
          <span className="muted">
            {t("admin.range", { from: offset + 1, to: Math.min(offset + PAGE, data.total), total: data.total })}
          </span>
          <button
            className="secondary"
            disabled={offset + PAGE >= data.total}
            onClick={() => setOffset(offset + PAGE)}
          >
            {t("admin.next")}
          </button>
        </p>
      )}
    </>
  );
}

/** Read-only browser for the cached Kinoheld cinemas. */
function CinemasCache() {
  const { t, formatDateTime } = useI18n();
  const [q, setQ] = useState("");
  const [query, setQuery] = useState(""); // debounced q
  const [offset, setOffset] = useState(0);
  const [data, setData] = useState<{ total: number; items: CachedCinema[] } | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    const timer = setTimeout(() => {
      setQuery(q);
      setOffset(0);
    }, 250);
    return () => clearTimeout(timer);
  }, [q]);

  useEffect(() => {
    let current = true;
    api
      .adminCachedCinemas(query, PAGE, offset)
      .then((d) => current && (setData(d), setError("")))
      .catch((e) => current && setError(e instanceof ApiError ? e.message : t("common.requestFailed")));
    return () => {
      current = false;
    };
  }, [query, offset, t]);

  return (
    <>
      <label>
        {t("admin.search")}
        <input
          value={q}
          onChange={(e) => setQ(e.target.value)}
          placeholder={t("admin.searchCinemasPlaceholder")}
          maxLength={100}
        />
      </label>
      {error && <p className="error">{error}</p>}
      {data === null ? (
        <p className="muted">{t("common.loading")}</p>
      ) : data.items.length === 0 ? (
        <p className="muted">{t("admin.noEntries")}</p>
      ) : (
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>{t("admin.colCinema")}</th>
                <th>{t("admin.colKinoheldId")}</th>
                <th>{t("admin.colFetched")}</th>
                <th>{t("admin.colSets")}</th>
              </tr>
            </thead>
            <tbody>
              {data.items.map((c) => (
                <tr key={c.id}>
                  <td>
                    <span className="row">
                      <CinemaPicture cinema={c} />
                      <span>
                        {c.name}
                        <span className="muted">
                          {" "}
                          {c.postcode} {c.city}
                        </span>
                      </span>
                    </span>
                  </td>
                  <td>
                    <code>{c.id}</code>
                  </td>
                  <td>
                    {formatDateTime(c.fetched_at)}
                    {c.stale && <span className="muted"> {t("admin.stale")}</span>}
                  </td>
                  <td>{c.set_count}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {data && data.total > PAGE && (
        <p className="row">
          <button className="secondary" disabled={offset === 0} onClick={() => setOffset(offset - PAGE)}>
            {t("admin.prev")}
          </button>
          <span className="muted">
            {t("admin.range", { from: offset + 1, to: Math.min(offset + PAGE, data.total), total: data.total })}
          </span>
          <button
            className="secondary"
            disabled={offset + PAGE >= data.total}
            onClick={() => setOffset(offset + PAGE)}
          >
            {t("admin.next")}
          </button>
        </p>
      )}
    </>
  );
}

/** Read-only browser for the cached Letterboxd lists. */
function ListsCache() {
  const { t, formatDateTime } = useI18n();
  const [q, setQ] = useState("");
  const [query, setQuery] = useState(""); // debounced q
  const [offset, setOffset] = useState(0);
  const [data, setData] = useState<{ total: number; items: CachedLetterboxdList[] } | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    const timer = setTimeout(() => {
      setQuery(q);
      setOffset(0);
    }, 250);
    return () => clearTimeout(timer);
  }, [q]);

  useEffect(() => {
    let current = true;
    api
      .adminCachedLetterboxdLists(query, PAGE, offset)
      .then((d) => current && (setData(d), setError("")))
      .catch((e) => current && setError(e instanceof ApiError ? e.message : t("common.requestFailed")));
    return () => {
      current = false;
    };
  }, [query, offset, t]);

  return (
    <>
      <label>
        {t("admin.search")}
        <input
          value={q}
          onChange={(e) => setQ(e.target.value)}
          placeholder={t("admin.searchListsPlaceholder")}
          maxLength={100}
        />
      </label>
      {error && <p className="error">{error}</p>}
      {data === null ? (
        <p className="muted">{t("common.loading")}</p>
      ) : data.items.length === 0 ? (
        <p className="muted">{t("admin.noEntries")}</p>
      ) : (
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>{t("admin.colList")}</th>
                <th>{t("admin.colId")}</th>
                <th>{t("admin.colFetched")}</th>
                <th>{t("admin.colSets")}</th>
              </tr>
            </thead>
            <tbody>
              {data.items.map((c) => (
                <tr key={c.id}>
                  <td>
                    {c.name}
                    <span className="muted">
                      {" "}
                      {c.owner_display_name} · {t("list.films", { count: c.film_count })}
                    </span>
                  </td>
                  <td>
                    <code>{c.id}</code>
                  </td>
                  <td>
                    {formatDateTime(c.fetched_at)}
                    {c.stale && <span className="muted"> {t("admin.stale")}</span>}
                  </td>
                  <td>{c.set_count}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {data && data.total > PAGE && (
        <p className="row">
          <button className="secondary" disabled={offset === 0} onClick={() => setOffset(offset - PAGE)}>
            {t("admin.prev")}
          </button>
          <span className="muted">
            {t("admin.range", { from: offset + 1, to: Math.min(offset + PAGE, data.total), total: data.total })}
          </span>
          <button
            className="secondary"
            disabled={offset + PAGE >= data.total}
            onClick={() => setOffset(offset + PAGE)}
          >
            {t("admin.next")}
          </button>
        </p>
      )}
    </>
  );
}

/** Read-only browser for cache kinds shown as a plain table (films, rankings, next unwatched). */
function GenericCache({ kind }: { kind: string }) {
  const { t, formatDateTime } = useI18n();
  const [q, setQ] = useState("");
  const [query, setQuery] = useState(""); // debounced q
  const [offset, setOffset] = useState(0);
  const [data, setData] = useState<{ total: number; items: CachedEntry[] } | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    const timer = setTimeout(() => {
      setQuery(q);
      setOffset(0);
    }, 250);
    return () => clearTimeout(timer);
  }, [q]);

  useEffect(() => {
    let current = true;
    api
      .adminCachedEntries(kind, query, PAGE, offset)
      .then((d) => current && (setData(d), setError("")))
      .catch((e) => current && setError(e instanceof ApiError ? e.message : t("common.requestFailed")));
    return () => {
      current = false;
    };
  }, [kind, query, offset, t]);

  return (
    <>
      <label>
        {t("admin.search")}
        <input
          value={q}
          onChange={(e) => setQ(e.target.value)}
          placeholder={t("admin.searchKeyPlaceholder")}
          maxLength={100}
        />
      </label>
      {error && <p className="error">{error}</p>}
      {data === null ? (
        <p className="muted">{t("common.loading")}</p>
      ) : data.items.length === 0 ? (
        <p className="muted">{t("admin.noEntries")}</p>
      ) : (
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>{t("admin.colKey")}</th>
                <th>{t("admin.colSummary")}</th>
                <th>{t("admin.colFetched")}</th>
                <th>{t("admin.colSets")}</th>
              </tr>
            </thead>
            <tbody>
              {data.items.map((e) => (
                <tr key={e.key}>
                  <td>
                    <code>{e.key}</code>
                  </td>
                  <td>{e.summary}</td>
                  <td>
                    {formatDateTime(e.fetched_at)}
                    {e.stale && <span className="muted"> {t("admin.stale")}</span>}
                  </td>
                  <td>{e.set_count ?? "–"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {data && data.total > PAGE && (
        <p className="row">
          <button className="secondary" disabled={offset === 0} onClick={() => setOffset(offset - PAGE)}>
            {t("admin.prev")}
          </button>
          <span className="muted">
            {t("admin.range", { from: offset + 1, to: Math.min(offset + PAGE, data.total), total: data.total })}
          </span>
          <button
            className="secondary"
            disabled={offset + PAGE >= data.total}
            onClick={() => setOffset(offset + PAGE)}
          >
            {t("admin.next")}
          </button>
        </p>
      )}
    </>
  );
}

const GENERIC_KINDS = [
  "letterboxd-films",
  "letterboxd-film-stats",
  "letterboxd-activity",
  "letterboxd-rankings",
  "letterboxd-unwatched",
  "letterboxd-watchlists",
  "letterboxd-watched",
  "kinoheld-programs",
  "kinoheld-matches",
];

const KINDS = [
  "letterboxd-users",
  "kinoheld-cinemas",
  "letterboxd-lists",
  "letterboxd-films",
  "letterboxd-film-stats",
  "letterboxd-activity",
  "letterboxd-rankings",
  "letterboxd-unwatched",
  "letterboxd-watchlists",
  "letterboxd-watched",
  "kinoheld-programs",
  "kinoheld-matches",
] as const;

/** One cache kind, chosen in the admin menu (`/admin/cache/:kind`). */
export default function Admin() {
  const { t, formatNumber } = useI18n();
  const { kind = "" } = useParams();
  const [info, setInfo] = useState<CacheKind | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    api
      .adminCacheKinds()
      .then((all) => setInfo(all.find((k) => k.kind === kind) ?? null))
      .catch((e) => setError(e instanceof ApiError ? e.message : t("common.requestFailed")));
  }, [kind, t]);

  if (!KINDS.includes(kind as (typeof KINDS)[number])) return <Navigate to="/admin" replace />;

  const ttl = (seconds: number) =>
    seconds % 86400 === 0
      ? formatNumber(seconds / 86400, { style: "unit", unit: "day", unitDisplay: "short" })
      : seconds % 3600 === 0
        ? formatNumber(seconds / 3600, { style: "unit", unit: "hour", unitDisplay: "short" })
        : formatNumber(Math.round(seconds / 60), { style: "unit", unit: "minute", unitDisplay: "short" });

  return (
    <>
      <div className="page-title">
        <h1 className="disp">{t(`admin.kind.${kind as (typeof KINDS)[number]}`)}</h1>
      </div>
      <p className="muted">
        {t("admin.cacheNote")}
        {info && <> {t("admin.entries", { count: info.count, ttl: ttl(info.ttl_seconds) })}</>}
      </p>
      {error && <p className="error">{error}</p>}
      <section className="panel">
        {kind === "letterboxd-users" && <LetterboxdUsersCache />}
        {kind === "kinoheld-cinemas" && <CinemasCache />}
        {kind === "letterboxd-lists" && <ListsCache />}
        {GENERIC_KINDS.includes(kind) && <GenericCache kind={kind} />}
      </section>
    </>
  );
}
