"""Typed shapes of the Letterboxd API responses we use (only the fields we need)."""

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from ..markup import safe_html
from .text import plain_text


class ImageSize(BaseModel):
    model_config = ConfigDict(extra="ignore")

    width: int
    height: int
    url: str


class Image(BaseModel):
    model_config = ConfigDict(extra="ignore")

    sizes: list[ImageSize] = []

    def best_url(self, min_width: int = 96) -> str | None:
        """Smallest size that is at least `min_width` wide, else the largest available."""
        if not self.sizes:
            return None
        by_width = sorted(self.sizes, key=lambda s: s.width)
        return next((s.url for s in by_width if s.width >= min_width), by_width[-1].url)


class MemberSummary(BaseModel):
    model_config = ConfigDict(extra="ignore", populate_by_name=True)

    id: str
    username: str
    display_name: str = Field(alias="displayName")
    avatar: Image | None = None

    @property
    def avatar_url(self) -> str | None:
        return self.avatar.best_url() if self.avatar else None


class Link(BaseModel):
    model_config = ConfigDict(extra="ignore")

    type: str = ""
    url: str = ""


class ListSummary(BaseModel):
    model_config = ConfigDict(extra="ignore", populate_by_name=True)

    id: str
    name: str
    film_count: int = Field(default=0, alias="filmCount")
    owner: MemberSummary
    # Changes whenever the list changes (None if the API does not say); kept as text.
    version: str | None = None
    # The list's letterboxd.com page (the API's `links` entry of type `letterboxd`).
    links: list[Link] = []

    @property
    def site_url(self) -> str | None:
        return next((link.url for link in self.links if link.type == "letterboxd"), None)

    @field_validator("version", mode="before")
    @classmethod
    def _version_as_text(cls, v):
        return None if v is None else str(v)


class Director(BaseModel):
    model_config = ConfigDict(extra="ignore")

    name: str


class FilmSummary(BaseModel):
    model_config = ConfigDict(extra="ignore", populate_by_name=True)

    id: str
    name: str
    release_year: int | None = Field(default=None, alias="releaseYear")
    poster: Image | None = None
    directors: list[Director] = []
    # Used to match films by title (docs/spec/kinoheld-api.md#matching-films-to-letterboxd).
    original_name: str | None = Field(default=None, alias="originalName")
    alternative_names: list[str] = Field(default=[], alias="alternativeNames")
    run_time: int | None = Field(default=None, alias="runTime")

    @property
    def poster_url(self) -> str | None:
        """The largest poster size (a good picture for any channel)."""
        if not self.poster or not self.poster.sizes:
            return None
        return max(self.poster.sizes, key=lambda s: s.width).url

    @property
    def url(self) -> str:
        return f"https://boxd.it/{self.id}"


class WatchedFilm(BaseModel):
    """A film a member has watched, with the member's rating (0.5-5) if they rated it."""

    film: FilmSummary
    rating: float | None = None


class Page[T](BaseModel):
    """One page of a paginated response; `next` is the cursor of the next page."""

    model_config = ConfigDict(extra="ignore")

    next: str | None = None
    items: list[T] = []


class SearchItem(BaseModel):
    """One search result; only the member, list and film items are read."""

    model_config = ConfigDict(extra="ignore")

    type: str
    score: float = 0
    member: MemberSummary | None = None
    list: ListSummary | None = None
    film: dict | None = None  # parsed by whoever searches films


class SearchResponse(BaseModel):
    model_config = ConfigDict(extra="ignore")

    items: list[SearchItem] = []


class ReviewText(BaseModel):
    model_config = ConfigDict(extra="ignore", populate_by_name=True)

    text: str  # plain text
    html: str = ""  # the same with safe formatting markup, see markup.safe_html
    contains_spoilers: bool = Field(default=False, alias="containsSpoilers")

    @model_validator(mode="before")
    @classmethod
    def _markup(cls, data):
        if isinstance(data, dict) and isinstance(data.get("text"), str):
            data = {**data, "html": safe_html(data["text"])}
        return data

    @field_validator("text")
    @classmethod
    def _plain(cls, v: str) -> str:
        return plain_text(v)


class Tag(BaseModel):
    model_config = ConfigDict(extra="ignore", populate_by_name=True)

    display_tag: str = Field(alias="displayTag")


class DiaryDetails(BaseModel):
    model_config = ConfigDict(extra="ignore")

    rewatch: bool = False


class LogEntry(BaseModel):
    """A diary entry or a review."""

    model_config = ConfigDict(extra="ignore", populate_by_name=True)

    film: FilmSummary
    rating: float | None = None
    like: bool = False
    diary_details: DiaryDetails | None = Field(default=None, alias="diaryDetails")
    review: ReviewText | None = None
    tags: list[Tag] = Field(default=[], alias="tags2")


class Pronoun(BaseModel):
    """The pronoun a member chose in their profile (the API gives English words)."""

    model_config = ConfigDict(extra="ignore", populate_by_name=True)

    subject: str | None = Field(default=None, alias="subjectPronoun")  # he, she, they
    possessive: str | None = Field(default=None, alias="possessiveAdjective")  # his, her, their


class ActivityMember(BaseModel):
    model_config = ConfigDict(extra="ignore")

    pronoun: Pronoun | None = None


class ActivityItem(BaseModel):
    """One item of a member's activity. Depending on `type` the data is in `diary_entry`,
    `review` or `film` (watchlist, like, rating; `rating` for ratings)."""

    model_config = ConfigDict(extra="ignore", populate_by_name=True)

    type: str
    when_created: datetime = Field(alias="whenCreated")
    member: ActivityMember | None = None
    film: FilmSummary | None = None
    diary_entry: LogEntry | None = Field(default=None, alias="diaryEntry")
    review: LogEntry | None = None
    rating: float | None = None


class Counts(BaseModel):
    model_config = ConfigDict(extra="ignore")

    watches: int = 0
    likes: int = 0
    reviews: int = 0


class HistogramBar(BaseModel):
    model_config = ConfigDict(extra="ignore")

    count: int = 0


class FilmStatistics(BaseModel):
    model_config = ConfigDict(extra="ignore", populate_by_name=True)

    rating: float | None = None
    counts: Counts = Counts()
    histogram: list[HistogramBar] = Field(default=[], alias="ratingsHistogram")
