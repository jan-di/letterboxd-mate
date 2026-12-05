"""Typed shapes of the Kinoheld GraphQL responses we use (only the fields we need)."""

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
