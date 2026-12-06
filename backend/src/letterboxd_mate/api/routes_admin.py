"""Admin area, read-only (docs/spec/admin.md)."""

from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, HTTPException, Query, status

from ..services import admin as service
from ..services import auth as auth_service
from ..services import tasks as task_service
from .deps import DB, AdminUser, SettingsDep
from .schemas import (
    ERRORS,
    AdminUserOut,
    CachedEntriesOut,
    CachedEntryOut,
    CachedKinoheldCinemaOut,
    CachedKinoheldCinemasOut,
    CachedLetterboxdListOut,
    CachedLetterboxdListsOut,
    CachedLetterboxdUserOut,
    CachedLetterboxdUsersOut,
    CacheKindOut,
    ErrorOut,
    InviteCreatedOut,
    InviteCreateIn,
    TasksOut,
    TaskStatus,
    TaskSummaryOut,
    WorkerOut,
)

router = APIRouter(
    prefix="/api/admin",
    tags=["admin"],
    responses={
        **ERRORS,
        403: {"model": ErrorOut, "description": "Not an admin, or missing CSRF header"},
    },
)


@router.get("/cache", response_model=list[CacheKindOut])
async def cache_kinds(admin: AdminUser, db: DB):
    return [
        CacheKindOut(
            kind=k.kind,
            label=k.label,
            count=await service.count(db, k),
            ttl_seconds=int(k.ttl.total_seconds()),
        )
        for k in service.KINDS
    ]


@router.get(
    "/cache/letterboxd-users",
    response_model=CachedLetterboxdUsersOut,
)
async def cached_letterboxd_users(
    admin: AdminUser,
    db: DB,
    q: str = Query("", max_length=100),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
):
    kind = service.get_kind("letterboxd-users")
    if kind is None:  # pragma: no cover
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Unknown cache kind")
    total, rows = await service.list_letterboxd_users(db, q=q, limit=limit, offset=offset)
    now = datetime.now(UTC)
    return CachedLetterboxdUsersOut(
        total=total,
        items=[
            CachedLetterboxdUserOut(
                id=u.id,
                username=u.username,
                display_name=u.display_name,
                avatar_url=u.avatar_url,
                fetched_at=u.fetched_at,
                stale=now - u.fetched_at >= kind.ttl,
                set_count=n,
            )
            for u, n in rows
        ],
    )


@router.get("/cache/kinoheld-cinemas", response_model=CachedKinoheldCinemasOut)
async def cached_kinoheld_cinemas(
    admin: AdminUser,
    db: DB,
    q: str = Query("", max_length=100),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
):
    kind = service.get_kind("kinoheld-cinemas")
    if kind is None:  # pragma: no cover
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Unknown cache kind")
    total, rows = await service.list_kinoheld_cinemas(db, q=q, limit=limit, offset=offset)
    now = datetime.now(UTC)
    return CachedKinoheldCinemasOut(
        total=total,
        items=[
            CachedKinoheldCinemaOut(
                id=c.id,
                name=c.name,
                street=c.street,
                postcode=c.postcode,
                city=c.city,
                image_url=c.image_url,
                fetched_at=c.fetched_at,
                stale=now - c.fetched_at >= kind.ttl,
                set_count=n,
            )
            for c, n in rows
        ],
    )


@router.get("/cache/letterboxd-lists", response_model=CachedLetterboxdListsOut)
async def cached_letterboxd_lists(
    admin: AdminUser,
    db: DB,
    q: str = Query("", max_length=100),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
):
    kind = service.get_kind("letterboxd-lists")
    if kind is None:  # pragma: no cover
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Unknown cache kind")
    total, rows = await service.list_letterboxd_lists(db, q=q, limit=limit, offset=offset)
    now = datetime.now(UTC)
    return CachedLetterboxdListsOut(
        total=total,
        items=[
            CachedLetterboxdListOut(
                id=x.id,
                name=x.name,
                owner_username=x.owner_username,
                owner_display_name=x.owner_display_name,
                film_count=x.film_count,
                fetched_at=x.fetched_at,
                stale=now - x.fetched_at >= kind.ttl,
                set_count=n,
            )
            for x, n in rows
        ],
    )


async def _generic(kind_id: str, lister, db, q: str, limit: int, offset: int) -> CachedEntriesOut:
    total, rows = await lister(db, q=q, limit=limit, offset=offset)
    return CachedEntriesOut(
        total=total,
        items=[
            CachedEntryOut(key=k, summary=s, fetched_at=f, stale=stale, set_count=n)
            for k, s, f, stale, n in rows
        ],
    )


@router.get("/cache/letterboxd-films", response_model=CachedEntriesOut)
async def cached_letterboxd_films(
    admin: AdminUser,
    db: DB,
    q: str = Query("", max_length=100),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
):
    return await _generic("letterboxd-films", service.list_letterboxd_films, db, q, limit, offset)


@router.get("/cache/letterboxd-film-stats", response_model=CachedEntriesOut)
async def cached_letterboxd_film_stats(
    admin: AdminUser,
    db: DB,
    q: str = Query("", max_length=100),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
):
    return await _generic(
        "letterboxd-film-stats", service.list_letterboxd_film_stats, db, q, limit, offset
    )


@router.get("/cache/letterboxd-activity", response_model=CachedEntriesOut)
async def cached_letterboxd_activity(
    admin: AdminUser,
    db: DB,
    q: str = Query("", max_length=100),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
):
    return await _generic(
        "letterboxd-activity", service.list_letterboxd_activity, db, q, limit, offset
    )


@router.get("/cache/letterboxd-rankings", response_model=CachedEntriesOut)
async def cached_letterboxd_rankings(
    admin: AdminUser,
    db: DB,
    q: str = Query("", max_length=100),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
):
    return await _generic(
        "letterboxd-rankings", service.list_letterboxd_rankings, db, q, limit, offset
    )


@router.get("/cache/letterboxd-unwatched", response_model=CachedEntriesOut)
async def cached_letterboxd_unwatched(
    admin: AdminUser,
    db: DB,
    q: str = Query("", max_length=100),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
):
    return await _generic(
        "letterboxd-unwatched", service.list_letterboxd_unwatched, db, q, limit, offset
    )


@router.get("/cache/letterboxd-watchlists", response_model=CachedEntriesOut)
async def cached_letterboxd_watchlists(
    admin: AdminUser,
    db: DB,
    q: str = Query("", max_length=100),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
):
    return await _generic(
        "letterboxd-watchlists", service.list_letterboxd_watchlists, db, q, limit, offset
    )


@router.get("/cache/letterboxd-watched", response_model=CachedEntriesOut)
async def cached_letterboxd_watched(
    admin: AdminUser,
    db: DB,
    q: str = Query("", max_length=100),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
):
    return await _generic(
        "letterboxd-watched", service.list_letterboxd_watched, db, q, limit, offset
    )


@router.get("/cache/kinoheld-programs", response_model=CachedEntriesOut)
async def cached_kinoheld_programs(
    admin: AdminUser,
    db: DB,
    q: str = Query("", max_length=100),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
):
    return await _generic("kinoheld-programs", service.list_kinoheld_programs, db, q, limit, offset)


@router.get("/cache/kinoheld-matches", response_model=CachedEntriesOut)
async def cached_kinoheld_matches(
    admin: AdminUser,
    db: DB,
    q: str = Query("", max_length=100),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
):
    return await _generic("kinoheld-matches", service.list_kinoheld_matches, db, q, limit, offset)


@router.get("/tasks/summary", response_model=TaskSummaryOut)
async def task_summary(admin: AdminUser, db: DB):
    beat, alive = await task_service.worker_state(db)
    return TaskSummaryOut(
        counts=await task_service.status_counts(db),
        queues=await task_service.queue_names(db),
        worker=WorkerOut(
            alive=alive,
            started_at=beat.started_at,
            last_seen=beat.last_seen,
            current_task=beat.current_task,
        )
        if beat
        else None,
    )


@router.get("/tasks", response_model=TasksOut)
async def tasks(
    admin: AdminUser,
    db: DB,
    status: TaskStatus | None = None,
    queue: str | None = Query(None, max_length=50),
    type: str = Query("", max_length=100),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
):
    total, rows = await task_service.list_tasks(
        db, status=status, queue=queue, type=type, limit=limit, offset=offset
    )
    return TasksOut(total=total, items=rows)


@router.get("/users", response_model=list[AdminUserOut])
async def users(admin: AdminUser, db: DB):
    return await auth_service.list_users(db)


@router.post("/invites", response_model=InviteCreatedOut, status_code=status.HTTP_201_CREATED)
async def create_invite(body: InviteCreateIn, admin: AdminUser, db: DB, settings: SettingsDep):
    ttl = timedelta(hours=body.hours or settings.invite_ttl_hours)
    token = await auth_service.create_invite(db, ttl, body.note, is_admin=body.is_admin)
    await db.commit()
    return InviteCreatedOut(
        url=f"{settings.public_url.rstrip('/')}/register?token={token}",
        expires_at=datetime.now(UTC) + ttl,
        is_admin=body.is_admin,
    )
