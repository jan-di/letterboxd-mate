"""Typed shapes of the Kinoheld GraphQL responses we use (only the fields we need)."""

from datetime import date, datetime

from pydantic import BaseModel, ConfigDict, Field


class _Model(BaseModel):
    model_config = ConfigDict(extra="ignore", populate_by_name=True)


class _Postcode(_Model):
    postcode: str


class _CityName(_Model):
    name: str


class _Image(_Model):
    is_fallback: bool = Field(alias="isFallback")
    url: str


class Cinema(_Model):
    id: str
    name: str
    street: str
    postcode_obj: _Postcode = Field(alias="postcode")
    city_obj: _CityName = Field(alias="city")
    latitude: float | None = None
    longitude: float | None = None
    # Kilometres from the requested location; only meaningful if a location was given.
    distance: float | None = None
    is_closed: bool = Field(alias="isClosed")
    is_hidden: bool = Field(alias="isHidden")
    hero_image: _Image | None = Field(default=None, alias="heroImage")
    thumbnail_image: _Image | None = Field(default=None, alias="thumbnailImage")

    @property
    def image_url(self) -> str | None:
        """The cinema's own thumbnail, else its own hero image; Kinoheld's generic fallback
        pictures do not count."""
        for image in (self.thumbnail_image, self.hero_image):
            if image is not None and not image.is_fallback:
                return image.url
        return None

    @property
    def postcode(self) -> str:
        return self.postcode_obj.postcode

    @property
    def city(self) -> str:
        return self.city_obj.name


class Place(_Model):
    """A city (or village) with its centre coordinates."""

    id: str
    name: str
    latitude: float
    longitude: float


class Location(BaseModel):
    latitude: float
    longitude: float


class _PaginatorInfo(_Model):
    has_more_pages: bool = Field(alias="hasMorePages")


class CinemaPage(_Model):
    data: list[Cinema]
    paginator_info: _PaginatorInfo = Field(alias="paginatorInfo")


class CinemasResponse(_Model):
    cinemas: CinemaPage


class _PlacePage(_Model):
    data: list[Place]


class PlacesResponse(_Model):
    cities: _PlacePage


# --- program -----------------------------------------------------------------------------
# Raw shapes of `programByMovie` (docs/spec/kinoheld-api.md#program-observed) ...


class _Person(_Model):
    name: str


class _Movie(_Model):
    id: str
    title: str
    title_original: str | None = Field(default=None, alias="titleOriginal")
    production_year: str | None = Field(default=None, alias="productionYear")
    released: date | None = None
    duration: int | None = None
    url_slug: str = Field(alias="urlSlug")
    directors: list[_Person] = []


class _Show(_Model):
    beginning: datetime


class _ShowList(_Model):
    data: list[_Show]


class _CityRef(_Model):
    url_slug: str | None = Field(default=None, alias="urlSlug")


class _CinemaRef(_Model):
    url_slug: str | None = Field(default=None, alias="urlSlug")
    city: _CityRef | None = None


class _ShowGroup(_Model):
    cinema: _CinemaRef | None = None
    shows: _ShowList | None = None


class _ProgramEntry(_Model):
    movie: _Movie
    show_groups: list[_ShowGroup] = Field(default=[], alias="showGroups")


class _ProgramPage(_Model):
    data: list[_ProgramEntry]
    paginator_info: _PaginatorInfo = Field(alias="paginatorInfo")


class ProgramResponse(_Model):
    program_by_movie: _ProgramPage = Field(alias="programByMovie")


# ... and what the client returns. Plain data: it is stored as JSON by the program cache.


class ProgramFilm(BaseModel):
    """A film of a cinema's program, with the data that helps to find it on Letterboxd."""

    id: str
    title: str
    title_original: str | None = None
    year: int | None = None  # production year
    release_year: int | None = None  # of the (German) release
    duration: int | None = None  # minutes
    slug: str
    directors: list[str] = []
    shows: list[datetime] = []  # all showtimes, ascending


class Program(BaseModel):
    cinema_id: str
    cinema_slug: str | None = None
    city_slug: str | None = None
    films: list[ProgramFilm] = []

    def film_url(self, film: ProgramFilm) -> str:
        """The film's page at Kinoheld (at this cinema if its slugs are known)."""
        if self.cinema_slug and self.city_slug:
            return (
                f"https://www.kinoheld.de/kino/{self.city_slug}/{self.cinema_slug}"
                f"/vorstellungen?showGroups={film.slug}"
            )
        return f"https://www.kinoheld.de/film/{film.slug}"
