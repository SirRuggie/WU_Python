"""Staff-only, explicit reads of extra members in Lazy hosting clans."""

import asyncio
from aiohttp import web
from utils.declaration_extras import extras_for
from .clan_weights import observations


def _snapshot(db, sid, source):
    from .app import (
        _season,
        _latest_publication,
        _rule_rows,
        _roster_rows,
        _revision,
    )

    _season(db, sid)
    if source == "published":
        publication = _latest_publication(db, sid)
        if not publication:
            raise web.HTTPConflict(text="No published roster is available")
        accounts = [
            dict(row)
            for row in db.execute(
                "SELECT tag,assigned_clan_tag,assigned_clan_name FROM publication_accounts WHERE publication_id=?",
                (publication["id"],),
            )
        ]
        clans = _rule_rows(db, sid)
        basis = publication["version"]
    else:
        accounts = _roster_rows(db, sid)
        clans = _rule_rows(db, sid)
        basis = _revision(db, sid)
    return accounts, clans, basis


def snapshot(request, source):
    from .app import _sid

    with request.app["store"].read() as db:
        return _snapshot(db, _sid(request), source)


async def check(request):
    from .app import _require, _sid

    _require(request, "editor")
    source = request.query.get("source", "published")
    if source not in ("published", "draft"):
        raise web.HTTPBadRequest(text="Select the shown roster source")
    from utils.roster_player_marks import marks

    sid = _sid(request)
    store = request.app["store"]

    def read_basis(db):
        # Bind marks and both roster versions to the same committed snapshot.
        accounts, clans, basis = _snapshot(db, sid, source)
        current_accounts, _, current_revision = _snapshot(db, sid, "draft")
        return accounts, clans, basis, current_accounts, current_revision, marks(db)

    accounts, clans, basis, current_accounts, current_revision, roster_marks = (
        await store.run_read(read_basis)
    )
    expected = request.query.get("basis")
    if expected is not None and expected != str(basis):
        raise web.HTTPConflict(text="Roster changed. Refresh before checking members.")
    assigned = {row.get("assigned_clan_tag") for row in accounts}
    lazy = [
        clan
        for clan in clans
        if clan.get("pool") == "lazy"
        and (clan.get("capacity") is not None or clan["tag"] in assigned)
    ]
    if len(lazy) > 100:
        raise web.HTTPServiceUnavailable(
            text="Too many hosting clans to check together"
        )
    names = {clan["tag"]: clan["name"] for clan in clans}
    cache = observations(request.app)
    force = request.query.get("refresh") == "1"
    gate = asyncio.Semaphore(2)
    deadline = asyncio.get_running_loop().time() + 30

    async def one(clan, index):
        # One page-load/manual request only; no timers, scheduling or polling.
        timed_out = False
        try:
            async with asyncio.timeout_at(deadline):
                await asyncio.sleep(index * 0.15)
                async with gate:
                    saved = await cache.refresh_roster(clan["tag"], force=force)
        except TimeoutError:
            saved = cache.roster(clan["tag"])
            timed_out = True
        current = saved["status"] == "current" and not timed_out
        try:
            extras = (
                extras_for(
                    clan["tag"],
                    saved["value"]["members"],
                    accounts,
                    names,
                    current_accounts=current_accounts,
                    roster_marks=roster_marks,
                )
                if current
                else None
            )
        except (KeyError, TypeError, ValueError):
            current = False
            extras = None

        def classified(category):
            return (
                extras_for(
                    clan["tag"],
                    saved["value"]["members"],
                    accounts,
                    names,
                    current_accounts=current_accounts,
                    roster_marks=roster_marks,
                    category=category,
                )
                if current
                else None
            )

        low_th, fillers = classified("low_th"), classified("fillers")
        unpublished = (
            list(
                {
                    row["tag"]: row
                    for row in [*(extras or []), *(low_th or []), *(fillers or [])]
                    if row.get("not_published_yet")
                }.values()
            )
            if current
            else None
        )
        extras = (
            [row for row in extras if not row.get("not_published_yet")]
            if extras is not None
            else None
        )
        return {
            "low_th": low_th,
            "fillers": fillers,
            "unpublished": unpublished,
            "unpublished_count": len(unpublished) if unpublished is not None else None,
            "tag": clan["tag"],
            "name": clan["name"],
            "status": "current" if current else "unavailable",
            "capacity": clan.get("capacity"),
            "checked_at": saved.get("checked_at"),
            "count": len(extras) if extras is not None else None,
            "extras": extras,
        }

    rows = await asyncio.gather(*(one(clan, index) for index, clan in enumerate(lazy)))
    from .declaration_identities import decorate

    await decorate(request, rows)
    if (
        snapshot(request, source)[2] != basis
        or snapshot(request, "draft")[2] != current_revision
    ):
        raise web.HTTPConflict(
            text="Roster changed while members were checked. Refresh again."
        )
    return web.json_response(
        {"source": source, "basis": basis, "revision": current_revision, "clans": rows}
    )


def routes():
    return [web.get("/api/cwl/seasons/{season_id}/declaration-extras", check)]
