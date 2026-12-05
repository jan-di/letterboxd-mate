"""Typed shapes of the Letterboxd API responses we use (only the fields we need)."""

from pydantic import BaseModel, ConfigDict, Field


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


class ListSummary(BaseModel):
    model_config = ConfigDict(extra="ignore", populate_by_name=True)

    id: str
    name: str
    film_count: int = Field(default=0, alias="filmCount")
    owner: MemberSummary


class SearchItem(BaseModel):
    """One search result; only the member and list items are read."""

    model_config = ConfigDict(extra="ignore")

    type: str
    score: float = 0
    member: MemberSummary | None = None
    list: ListSummary | None = None


class SearchResponse(BaseModel):
    model_config = ConfigDict(extra="ignore")

    items: list[SearchItem] = []
