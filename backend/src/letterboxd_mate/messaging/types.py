"""Message types (docs/spec/channels.md#message-types).

A message is typed data, not text: it carries everything a channel needs to present it (names,
links, image URLs) and no language or formatting. Changing a payload incompatibly means a new
`VERSION`; stored messages keep the version they were written with.
"""

from datetime import date, datetime
from typing import ClassVar, Literal

from pydantic import BaseModel


class MessageData(BaseModel):
    TYPE: ClassVar[str]
    VERSION: ClassVar[int]


class UserRef(BaseModel):
    id: str
    username: str
    display_name: str
    avatar_url: str | None = None


class FilmRef(BaseModel):
    id: str
    name: str
    year: int | None = None
    poster_url: str | None = None
    url: str


class SourceRef(BaseModel):
    kind: Literal["list", "dynamic_list"]
    url: str
    name: str | None = None  # lists only
    sort: str | None = None  # dynamic lists only: our sort id (actions.md)
    limit: int | None = None  # dynamic lists only


class ActivityFilm(FilmRef):
    """A film with what messages show about it: directors and, if they could be fetched, the
    statistics (also used by `next_unwatched`)."""

    directors: list[str] = []
    rating: float | None = None
    watches: int | None = None
    likes: int | None = None
    reviews: int | None = None
    histogram: list[int] | None = None


class NextUnwatched(MessageData):
    """A Letterboxd user's next unwatched film of a source changed (or was seen for the first
    time). `film` and `rank` are absent if the user has watched everything."""

    TYPE: ClassVar[str] = "next_unwatched"
    VERSION: ClassVar[int] = 1

    user: UserRef
    source: SourceRef
    film: ActivityFilm | None = None
    rank: int | None = None


class ReviewRef(BaseModel):
    text: str  # plain text
    # The text with safe formatting markup (markup.safe_html); absent in older messages.
    html: str | None = None
    spoilers: bool = False


class RankRef(BaseModel):
    source: SourceRef
    rank: int


class PronounRef(BaseModel):
    """The user's Letterboxd pronoun (English words), for texts like "added to <his> diary"."""

    subject: str | None = None  # he, she, they
    possessive: str | None = None  # his, her, their


class Activity(MessageData):
    """Something a Letterboxd user did (docs/spec/channels.md#message-types)."""

    TYPE: ClassVar[str] = "activity"
    VERSION: ClassVar[int] = 1

    kind: Literal["diary", "review", "watchlist", "like", "rating"]
    when: datetime
    user: UserRef
    pronoun: PronounRef | None = None
    film: ActivityFilm
    rating: float | None = None  # the user's stars
    liked: bool = False
    rewatch: bool = False
    tags: list[str] = []
    review: ReviewRef | None = None
    ranks: list[RankRef] = []


class CinemaShowing(BaseModel):
    """A cinema that shows a film: when the next showtime is, on which days it runs."""

    name: str
    city: str
    url: str  # the film's page at Kinoheld
    next_show: datetime  # with the cinema's UTC offset
    dates: list[date] = []  # days with showtimes, in the cinema's local time, ascending
    show_count: int | None = None  # upcoming showtimes of the film in this cinema (None: unknown)
    new: bool = False  # not part of the previous announcement of this film for the user


class CinemaMatch(MessageData):
    """A film on a Letterboxd user's watchlist, or one they watched, plays in a cinema
    (docs/spec/channels.md)."""

    TYPE: ClassVar[str] = "cinema_match"
    VERSION: ClassVar[int] = 1

    when: datetime
    user: UserRef
    film: ActivityFilm
    cinemas: list[CinemaShowing]
    source: Literal["watchlist", "watched"] = "watchlist"  # older messages: watchlist
    rating: float | None = None  # watched: the user's stars (0.5-5), if rated


class ActionFailed(MessageData):
    """An action's run failed after one that worked (or the first run failed)."""

    TYPE: ClassVar[str] = "action_failed"
    VERSION: ClassVar[int] = 1

    action_type: Literal["cinema_program", "activity", "track_list", "track_dynamic_list"]
    name: str | None = None  # the cinema's or the list's name
    sort: str | None = None  # dynamic lists only, as in SourceRef
    limit: int | None = None
    error: str


TYPES: dict[str, type[MessageData]] = {
    m.TYPE: m for m in (NextUnwatched, Activity, CinemaMatch, ActionFailed)
}
