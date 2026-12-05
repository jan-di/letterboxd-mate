import { useCallback, useEffect, useState } from "react";
import { api, ApiError, type ActivityMessage, type FeedMessage, type NextUnwatched } from "../api";
import { useI18n } from "../i18n";
import { FilmStrip, Frame } from "./FilmStrip";
import { Eye, Heart, Repeat, ReviewText } from "./icons";
import { Poster } from "./Poster";
import { RelativeTime } from "./RelativeTime";

function UserChip({ user }: { user: NextUnwatched["user"] }) {
  return (
    <span className="row">
      {user.avatar_url ? (
        <img className="avatar small" src={user.avatar_url} alt="" loading="lazy" />
      ) : (
        <span className="avatar placeholder small">{user.display_name.slice(0, 1).toUpperCase()}</span>
      )}
      {user.display_name}
    </span>
  );
}

/** One `next_unwatched` message (docs/spec/ui.md): the message holds data, the texts are ours. */
function NextUnwatchedBody({ data, when }: { data: NextUnwatched; when: string }) {
  const { t } = useI18n();
  const { source, film, rank, user } = data;
  const sourceName =
    source.kind === "list" ? (source.name ?? "") : t("dynamic.summary", { order: t(`sort.${source.sort!}`), limit: source.limit! });
  const sourceLink = (
    <a href={source.url} target="_blank" rel="noreferrer">
      {sourceName}
    </a>
  );
  return (
    <>
      <div className="act-who">
        <span className="act-sentence">
          <UserChip user={user} />{" "}
          <span className="muted">{film ? t("feed.nextIn") : t("feed.done")}</span> {sourceLink}
        </span>
        <span className="muted act-time">
          <RelativeTime iso={when} />
        </span>
      </div>
      {film && (
        <div className="feed-film">
          <Poster url={film.poster_url} film={film.name} />
          <div className="feed-text">
            <p className="feed-title">
              <span className="rank">#{rank}</span>{" "}
              <a href={film.url} target="_blank" rel="noreferrer">
                {film.name}
              </a>
              {film.year ? <span className="muted"> ({film.year})</span> : null}
            </p>
          </div>
        </div>
      )}
    </>
  );
}

function stars(rating: number): string {
  const full = Math.floor(rating);
  return "★".repeat(full) + (rating - full >= 0.5 ? "½" : "");
}

function SourceName({ source }: { source: NextUnwatched["source"] }) {
  const { t } = useI18n();
  const name =
    source.kind === "list" ? (source.name ?? "") : t("dynamic.summary", { order: t(`sort.${source.sort!}`), limit: source.limit! });
  return (
    <a href={source.url} target="_blank" rel="noreferrer">
      {name}
    </a>
  );
}

/** One `activity` message: what a Letterboxd user did, with film statistics and list ranks. */
function ActivityBody({ data }: { data: ActivityMessage }) {
  const { t, formatNumber } = useI18n();
  const { film, user } = data;
  const rating = data.rating !== undefined ? stars(data.rating) : "";
  const compact = (n: number) => formatNumber(n, { notation: "compact", maximumFractionDigits: 1 });
  const max = Math.max(1, ...(film.histogram ?? []));
  // "added to his diary": diary and watchlist name the user's possessive pronoun.
  const subject = data.pronoun?.subject === "he" || data.pronoun?.subject === "she" ? data.pronoun.subject : "they";
  const activityText = () =>
    data.kind === "diary" || data.kind === "watchlist"
      ? t(`feed.activity.${data.kind}`, { his: t(`feed.his.${subject}.${data.kind}`) })
      : t(`feed.activity.${data.kind}`);
  const hasTake = rating || data.liked || data.rewatch || data.tags.length > 0 || data.review;
  const hasData = film.watches !== undefined || film.rating !== undefined || data.ranks.length > 0;
  return (
    <>
      <div className="act-who">
        <span className="act-sentence">
          <UserChip user={user} /> <span className="muted">{activityText()}</span>
        </span>
        <span className="muted act-time">
          <RelativeTime iso={data.when} />
        </span>
      </div>
      <div className="feed-film">
        <Poster url={film.poster_url} film={film.name} />
        <div className="feed-text">
          <p className="feed-title">
            <a href={film.url} target="_blank" rel="noreferrer">
              {film.name}
            </a>
            {film.year ? <span className="muted"> ({film.year})</span> : null}
          </p>
          {film.directors.length > 0 && (
            <p className="muted">
              {film.directors[0]}
              {film.directors.length > 1 ? ` +${film.directors.length - 1}` : ""}
            </p>
          )}
        </div>
      </div>
      {hasTake && (
        <div className="act-take">
          {(rating || data.liked || data.rewatch || data.tags.length > 0) && (
            <div className="log-line">
              {rating && <span>{rating}</span>}
              {data.liked && <Heart size={18} className="filled" />}
              {data.rewatch && (
                <span className="rewatch">
                  <Repeat size={16} /> {t("feed.rewatch")}
                </span>
              )}
              {data.tags.map((x) => (
                <span className="chip" key={x}>
                  #{x}
                </span>
              ))}
            </div>
          )}
          {data.review &&
            (data.review.spoilers ? (
              <details className="review">
                <summary>{t("feed.spoilerReview")}</summary>
                <p>{data.review.text}</p>
              </details>
            ) : (
              <p className="review">{data.review.text}</p>
            ))}
        </div>
      )}
      {hasData && (
        <div className="act-data">
          {(film.rating !== undefined || film.watches !== undefined) && (
            <div className="film-stats">
              {(film.rating !== undefined || (film.histogram && film.histogram.length > 0)) && (
                <span className="rating-block">
                  {film.histogram && film.histogram.length > 0 && (
                    <span className="histogram" aria-hidden="true">
                      {film.histogram.map((c, i) => (
                        <span key={i} style={{ height: `${Math.max(4, (c / max) * 100)}%` }} />
                      ))}
                    </span>
                  )}
                  {film.rating !== undefined && (
                    <span className="average">{t("feed.average", { rating: film.rating.toFixed(1) })}</span>
                  )}
                </span>
              )}
              {film.watches !== undefined && (
                <span
                  className="counts muted"
                  title={t("feed.stats", {
                    watches: formatNumber(film.watches),
                    likes: formatNumber(film.likes ?? 0),
                    reviews: formatNumber(film.reviews ?? 0),
                  })}
                >
                  <span>
                    <Eye size={16} /> {compact(film.watches)}
                  </span>
                  <span>
                    <Heart size={16} /> {compact(film.likes ?? 0)}
                  </span>
                  <span>
                    <ReviewText size={16} /> {compact(film.reviews ?? 0)}
                  </span>
                </span>
              )}
            </div>
          )}
          {data.ranks.length > 0 && (
            <p className="chips">
              {data.ranks.map((r, i) => (
                <span className="chip" key={i}>
                  <span className="rank">#{r.rank}</span> {t("feed.in")} <SourceName source={r.source} />
                </span>
              ))}
            </p>
          )}
        </div>
      )}
    </>
  );
}

function MessageFrame({ message, n }: { message: FeedMessage; n: number }) {
  const { t } = useI18n();
  if (message.type === "activity") {
    const data = message.payload as ActivityMessage;
    return (
      <Frame n={n} kind={t(`feed.kind.activity.${data.kind}`)}>
        <ActivityBody data={data} />
      </Frame>
    );
  }
  if (message.type !== "next_unwatched") {
    return (
      <Frame n={n}>
        <p className="muted">{t("feed.unknownType")}</p>
      </Frame>
    );
  }
  return (
    <Frame n={n} kind={t("feed.kind.next_unwatched")}>
      <NextUnwatchedBody data={message.payload as NextUnwatched} when={message.created_at} />
    </Frame>
  );
}

/** The app feed of a workspace: newest first, `pageSize` at a time, optionally with "load more". */
export function Feed({ workspaceId, pageSize, paged }: { workspaceId: string; pageSize: number; paged?: boolean }) {
  const { t } = useI18n();
  const [items, setItems] = useState<FeedMessage[] | null>(null);
  const [cursor, setCursor] = useState<string | null>(null);
  const [error, setError] = useState("");

  const load = useCallback(
    (before?: string | null) =>
      api
        .feed(workspaceId, pageSize, before)
        .then((page) => {
          setItems((old) => (before && old ? [...old, ...page.items] : page.items));
          setCursor(page.next_cursor);
          setError("");
        })
        .catch((e) => setError(e instanceof ApiError ? e.message : t("feed.loadError"))),
    [workspaceId, pageSize, t],
  );

  useEffect(() => {
    load();
  }, [load]);

  if (items === null) return error ? <p className="error">{error}</p> : <p className="muted">{t("common.loading")}</p>;
  return (
    <>
      <FilmStrip>
        {items.length === 0 ? (
          <Frame>
            <p className="muted">{t("feed.empty")}</p>
          </Frame>
        ) : (
          items.map((m, i) => <MessageFrame key={m.id} message={m} n={i + 1} />)
        )}
      </FilmStrip>
      {error && <p className="error">{error}</p>}
      {paged && cursor && (
        <p>
          <button className="secondary" onClick={() => load(cursor)}>
            {t("feed.more")}
          </button>
        </p>
      )}
    </>
  );
}
