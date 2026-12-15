"""HTTP adaptation for exact selected-clan editor summaries."""
from aiohttp import web
from .providers import tag


def overview_clan_tag(request):
    value = getattr(request, "query", {}).get("clan_tag")
    if value is None:
        return None
    try:
        return tag(value)
    except ValueError:
        raise web.HTTPBadRequest(text="Select a valid clan.") from None
