"""Read-only ClashPerk links. Credentials stay in env; JWTs only in memory."""
import asyncio
import os
import time
from urllib.parse import quote

import aiohttp

BASE_URL = "https://api.clashperk.com/v1"
_token = ""
_expires = 0.0
_key = ""
_lock = asyncio.Lock()
_changed_users: dict[str, float] = {}


def _expire_changed_users(now: float) -> None:
    for user_id, expires in list(_changed_users.items()):
        if expires <= now:
            del _changed_users[user_id]


def mark_user_changed(user_id: int | str) -> None:
    """Bypass the user endpoint's cache for 60 seconds after a possible write."""
    now = time.monotonic()
    _expire_changed_users(now)
    _changed_users[str(user_id)] = now + 60


async def get_access_token(session, *, rejected=None):
    """Return a shared, memory-only token for read-only ClashPerk providers."""
    global _token, _expires, _key
    key = os.getenv("CLASHPERK_PASSKEY", "").strip()
    if not key:
        return None
    async with _lock:
        if _key == key and _token and time.monotonic() < _expires and _token != rejected:
            return _token
        async with session.post(BASE_URL + "/auth/login", json={"passKey": key}, allow_redirects=False) as response:
            if response.status != 200 and response.status != 201:
                return None
            data = await response.json()
        token = data.get("accessToken") if isinstance(data, dict) else None
        if not isinstance(token, str) or not token:
            return None
        _token, _key, _expires = token, key, time.monotonic() + 6600
        return token


async def lookup(*, discord_ids=None, player_tags=None):
    """Return records, [] for confirmed empty, or None for unavailable.

    Exactly one lookup direction per request. A failed batch invalidates the
    whole response; it must never masquerade as an authoritative short list.
    """
    field, values = ("userIds", discord_ids) if discord_ids is not None else ("playerTags", player_tags)
    if discord_ids is not None and player_tags is not None:
        raise ValueError("Choose one lookup direction")
    values = list(dict.fromkeys(values or []))
    if not values:
        return []
    try:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=15)) as session:
            token = await get_access_token(session)
            if not token:
                return None
            records = []
            for start in range(0, len(values), 100):
                _expire_changed_users(time.monotonic())
                method, url = "QUERY", BASE_URL + "/links/query"
                body = {"json": {field: values[start:start + 100]}}
                if (
                    field == "userIds" and len(values) == 1
                    and str(values[0]) not in _changed_users
                ):
                    method = "GET"
                    url = BASE_URL + "/links/users/" + quote(str(values[0]), safe="")
                    body = {}
                for attempt in range(2):
                    async with session.request(
                        method, url, **body,
                        headers={"Authorization": "Bearer " + token},
                        allow_redirects=False,
                    ) as response:
                        if response.status == 401 and attempt == 0:
                            token = await get_access_token(session, rejected=token)
                            if not token:
                                return None
                            continue
                        if response.status != 200:
                            return None
                        payload = await response.json()
                        if not isinstance(payload, list) or any(not isinstance(row, dict) for row in payload):
                            return None
                        records.extend(payload)
                        break
            return records
    except (aiohttp.ClientError, asyncio.TimeoutError, ValueError, TypeError):
        return None
