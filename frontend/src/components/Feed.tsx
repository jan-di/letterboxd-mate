import { useCallback, useEffect, useState } from "react";
import { api, ApiError, type ActionFailed, type ActivityMessage, type CinemaMatch, type FeedMessage, type NextUnwatched } from "../api";
import { useI18n } from "../i18n";
import { FilmStrip, Frame } from "./FilmStrip";
import { Eye, Heart, Repeat, ReviewText } from "./icons";
import { Poster } from "./Poster";
import { SafeHtml } from "./SafeHtml";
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
      {film && <FilmBlock film={film} rank={rank} />}
      {film && hasStats(film) && (
        <div className="act-data">
          <FilmStats film={film} />
        </div>
      )}
    </>
  );
}

/** Offset of an ISO time as minutes ("+01:00" is 60; "Z" is 0). */
const offsetMinutes = (iso: string) => {
  const m = /([+-])(\d\d):(\d\d)$/.exec(iso);
  return m ? (m[1] === "-" ? -1 : 1) * (Number(m[2]) * 60 + Number(m[3])) : 0;
};
const dayNumber = (date: string) => Date.parse(`${date}T00:00:00Z`) / 86_400_000;

/** One `cinema_match` message: the film, and per cinema the next showtime and the weekdays. */
function CinemaMatchBody({ data, when }: { data: CinemaMatch; when: string }) {
  const { t, lang } = useI18n();
  const { film, user, cinemas } = data;
  const day = (date: string) =>
    new Intl.DateTimeFormat(lang, { weekday: "short", day: "numeric", month: "short", timeZone: "UTC" }).format(
      new Date(`${date}T12:00:00Z`),
    );
  const weekday = (date: string) =>
    new Intl.DateTimeFormat(lang, { weekday: "short", timeZone: "UTC" }).format(new Date(`${date}T12:00:00Z`));
  // The next showtime as the cinema's calendar sees it (the offset is the cinema's own).
  const showtime = (c: CinemaMatch["cinemas"][number]) => {
    const date = c.next_show.slice(0, 10);
    const today = new Date(Date.parse(data.when) + offsetMinutes(c.next_show) * 60_000).toISOString().slice(0, 10);
    const days = dayNumber(date) - dayNumber(today);
    const away = days < 0 ? "" : days === 0 ? t("feed.today") : days === 1 ? t("feed.tomorrow") : t("feed.inDays", { n: days });
    const later = c.dates.filter((d) => dayNumber(d) - dayNumber(date) > 0 && dayNumber(d) - dayNumber(date) < 7);
    return (
      <>
        {day(date)}, {c.next_show.slice(11, 16)}
        {away && <span className="muted"> ({away})</span>}
        {later.length > 0 && <span className="muted"> · {t("feed.also", { days: later.map(weekday).join(", ") })}</span>}
        {c.show_count ? <span className="muted"> ({t("feed.showtimes", { n: c.show_count })})</span> : null}
      </>
    );
  };
  const mixed = cinemas.some((c) => c.new) && !cinemas.every((c) => c.new);
  return (
    <>
      <div className="act-who">
        <span className="act-sentence">
          <UserChip user={user} />{" "}
          <span className="muted">
            {data.source === "watched"
              ? t("feed.cinemaWatched", { rating: data.rating ? ` (${"★".repeat(Math.floor(data.rating))}${data.rating % 1 ? "½" : ""})` : "" })
              : t("feed.cinemaMatch")}
          </span>
        </span>
        <span className="muted act-time">
          <RelativeTime iso={when} />
        </span>
      </div>
      <FilmBlock film={film} />
      <div className="act-data">
        <FilmStats film={film} />
        <ul className="showings">
          {cinemas.map((c, i) => (
            <li key={i}>
              <a href={c.url} target="_blank" rel="noreferrer">
                {c.name}
              </a>
              <span className="muted"> · {c.city}</span>
              {mixed && c.new && <span className="chip new-tag">{t("feed.new")}</span>}
              <br />
              <span>▶ {showtime(c)}</span>
            </li>
          ))}
        </ul>
      </div>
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

type Film = ActivityMessage["film"];

/** The standard film block of the feed: poster, title (linked, with year) and first director. */
function FilmBlock({ film, rank }: { film: Film; rank?: number }) {
  const directors = film.directors ?? []; // (messages stored before directors were added)
  return (
    <div className="feed-film">
      <Poster url={film.poster_url} film={film.name} />
      <div className="feed-text">
        <p className="feed-title">
          {rank !== undefined && (
            <>
              <span className="rank">#{rank}</span>{" "}
            </>
          )}
          <a href={film.url} target="_blank" rel="noreferrer">
            {film.name}
          </a>
          {film.year ? <span className="muted"> ({film.year})</span> : null}
        </p>
        {directors.length > 0 && (
          <p className="muted">
            {directors[0]}
            {directors.length > 1 ? ` +${directors.length - 1}` : ""}
          </p>
        )}
      </div>
    </div>
  );
}

const hasStats = (film: Film) => film.rating !== undefined || film.watches !== undefined;

/** The film's statistics: ratings histogram with the average, and the counts. Nothing if unknown. */
function FilmStats({ film }: { film: Film }) {
  const { t, formatNumber } = useI18n();
  const compact = (n: number) => formatNumber(n, { notation: "compact", maximumFractionDigits: 1 });
  const max = Math.max(1, ...(film.histogram ?? []));
  return (
    <>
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
    </>
  );
}

/** A review: with its formatting if the message has it (older ones only have the plain text). */
function ReviewBody({
  review,
  inline,
}: {
  review: NonNullable<ActivityMessage["review"]>;
  inline?: boolean; // inside the spoiler box, which has the frame already
}) {
  return (
    <p className={inline ? undefined : "review"}>
      {review.html !== undefined ? <SafeHtml html={review.html} /> : review.text}
    </p>
  );
}

/** One `activity` message: what a Letterboxd user did, with film statistics and list ranks. */
function ActivityBody({ data }: { data: ActivityMessage }) {
  const { t } = useI18n();
  const { film, user } = data;
  const rating = data.rating !== undefined ? stars(data.rating) : "";
  // "added to his diary": diary and watchlist name the user's possessive pronoun.
  const subject = data.pronoun?.subject === "he" || data.pronoun?.subject === "she" ? data.pronoun.subject : "they";
  const activityText = () =>
    data.kind === "diary" || data.kind === "watchlist"
      ? t(`feed.activity.${data.kind}`, { his: t(`feed.his.${subject}.${data.kind}`) })
      : t(`feed.activity.${data.kind}`);
  const hasTake = rating || data.liked || data.rewatch || data.tags.length > 0 || data.review;
  const hasData = hasStats(film) || data.ranks.length > 0;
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
      <FilmBlock film={film} />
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
                <ReviewBody review={data.review} inline />
              </details>
            ) : (
              <ReviewBody review={data.review} />
            ))}
        </div>
      )}
      {hasData && (
        <div className="act-data">
          <FilmStats film={film} />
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
  if (message.type === "cinema_match") {
    return (
      <Frame n={n} kind={t("feed.kind.cinema_match")}>
        <CinemaMatchBody data={message.payload as CinemaMatch} when={message.created_at} />
      </Frame>
    );
  }
  if (message.type === "action_failed") {
    const data = message.payload as ActionFailed;
    const detail = data.name ?? (data.sort ? t("dynamic.summary", { order: t(`sort.${data.sort}`), limit: data.limit ?? "?" }) : "");
    return (
      <Frame n={n} kind={t("feed.kind.action_failed")}>
        <p>
          <strong>{t(`actions.type.${data.action_type}`)}</strong>
          {detail && `: ${detail}`}
        </p>
        <p className="error">{data.error}</p>
        <p className="muted">
          <RelativeTime iso={message.created_at} />
        </p>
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

/** The app feed of a set: newest first, `pageSize` at a time, optionally with "load more". */
export function Feed({ setId, pageSize, paged }: { setId: string; pageSize: number; paged?: boolean }) {
  const { t } = useI18n();
  const [items, setItems] = useState<FeedMessage[] | null>(null);
  const [cursor, setCursor] = useState<string | null>(null);
  const [error, setError] = useState("");

  const load = useCallback(
    (before?: string | null) =>
      api
        .feed(setId, pageSize, before)
        .then((page) => {
          setItems((old) => (before && old ? [...old, ...page.items] : page.items));
          setCursor(page.next_cursor);
          setError("");
        })
        .catch((e) => setError(e instanceof ApiError ? e.message : t("feed.loadError"))),
    [setId, pageSize, t],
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
