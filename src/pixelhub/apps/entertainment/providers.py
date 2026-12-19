"""Read-only adapters. Guard every host, refuse redirects, discard private fields."""

from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timedelta
from typing import Any, Self
from uuid import UUID

import httpx
from pydantic import JsonValue

from pixelhub.apps.entertainment.model import GAME_DEMO, MEDIA_DEMO, Gaming, Media
from pixelhub.providers.base import Provider
from pixelhub.providers.netguard import (
    USER_AGENT,
    GuardedTransport,
    Resolver,
    read_limited,
    system_resolver,
)

_MAX_BYTES = 1_000_000
_MAX_PROFILES = 100
_MISSING = (400, 403, 404)


def _key(*parts: str | None) -> str:
    return hashlib.sha256(json.dumps(parts).encode()).hexdigest()[:24]


async def _read(
    transport: GuardedTransport, url: httpx.URL, headers: dict[str, str], *, optional: bool = False
) -> object:
    request = httpx.Request(
        "GET", url, headers={"User-Agent": USER_AGENT, "Accept": "application/json", **headers}
    )
    response = await transport.handle_async_request(request)
    try:
        if optional and response.status_code in _MISSING:
            return {}
        if not response.is_success:
            raise ValueError("Request failed")
        return json.loads(await read_limited(response, _MAX_BYTES))
    finally:
        await response.aclose()


def _count_online(players: list[dict[str, Any]], ids: set[str]) -> int | None:
    if not ids:
        return None
    visible = {p["steamid"]: p.get("personastate") for p in players if p.get("steamid") in ids}
    if visible.keys() != ids or not all(isinstance(v, int) for v in visible.values()):
        return None
    return sum(isinstance(v, int) and v > 0 for v in visible.values())


class SteamPlayer(Provider[JsonValue]):
    id = "steam-player"
    source = "Steam"
    refresh_interval = timedelta(minutes=5)
    stale_after = timedelta(minutes=15)
    min_request_interval = timedelta(seconds=10)
    backoff_base = timedelta(minutes=1)

    def __init__(
        self,
        api_key: str,
        player: str,
        friends: str = "",
        *,
        resolver: Resolver = system_resolver,
        inner: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._key = api_key
        self._player = player
        self._friends = friends
        self._resolver = resolver
        self._inner = inner

    @property
    def params(self) -> tuple[str]:
        return (_key(self._key, self._player, self._friends),)

    def simulated(self) -> Self:
        return self

    def sample(self, now: datetime) -> JsonValue:
        del now
        return GAME_DEMO.model_dump(mode="json")

    async def fetch(self, client: httpx.AsyncClient) -> JsonValue:
        del client
        ids = list(
            dict.fromkeys(
                [self._player, *(p.strip() for p in self._friends.split(",") if p.strip())]
            )
        )
        if len(ids) > _MAX_PROFILES or any(not re.fullmatch("[0-9]{17}", p) for p in ids):
            raise ValueError("Check Steam player IDs")
        try:
            async with GuardedTransport(resolver=self._resolver, inner=self._inner) as transport:
                result = await self._activity(transport, ids)
        except Exception:  # noqa: BLE001 - never surface URLs, HTTP headers or response data
            raise ValueError(
                "Steam unavailable. Check credentials and profile visibility."
            ) from None
        return result.model_dump(mode="json")

    async def _activity(self, transport: GuardedTransport, ids: list[str]) -> Gaming:
        async def get(path: str, *, optional: bool = False, **params: str) -> dict[str, Any]:
            url = httpx.URL("https://api.steampowered.com/" + path + "/", params=params)
            raw = await _read(transport, url, {"x-webapi-key": self._key}, optional=optional)
            if not isinstance(raw, dict):
                raise TypeError("Invalid Steam data")
            return raw

        profiles = await get("ISteamUser/GetPlayerSummaries/v2", steamids=",".join(ids))
        players = profiles["response"]["players"]
        player = next(p for p in players if p["steamid"] == self._player)
        current = player.get("gameid")
        recent = await get(
            "IPlayerService/GetRecentlyPlayedGames/v1",
            optional=True,
            steamid=self._player,
            count="10",
        )
        games = recent.get("response", {}).get("games", [])
        game: dict[str, Any] = next(
            (g for g in games if not current or str(g["appid"]) == str(current)), {}
        )
        app_id = current or game.get("appid")
        title = player.get("gameextrainfo") or game.get("name")
        unlocked = total = None
        if app_id and re.fullmatch("[0-9]{1,10}", str(app_id)):
            data = await get(
                "ISteamUserStats/GetPlayerAchievements/v1",
                optional=True,
                steamid=self._player,
                appid=str(app_id),
            )
            stats = data.get("playerstats", {})
            items = stats.get("achievements")
            if stats.get("success") and isinstance(items, list):
                total = len(items)
                unlocked = sum(item["achieved"] == 1 for item in items)
        status = (
            "playing"
            if current
            else "recent"
            if title
            else "online"
            if player.get("personastate")
            else "unknown"
        )
        return Gaming.model_validate(
            {
                "game": title,
                "status": status,
                "minutes": game.get("playtime_forever"),
                "friends_online": _count_online(players, set(ids[1:])),
                "unlocked": unlocked,
                "achievements": total,
            }
        )


def _seconds(raw: object, scale: int) -> float | None:
    return (
        raw / scale
        if isinstance(raw, int | float) and not isinstance(raw, bool) and raw >= 0
        else None
    )


def _plex(raw: object) -> Media:
    if not isinstance(raw, dict):
        raise TypeError("Expected a Plex container")
    rows = raw["MediaContainer"].get("Metadata", [])
    if not rows:
        return Media(status="idle")
    row = rows[0]
    state = row.get("Player", {}).get("state")
    return Media(
        title=row.get("title"),
        series=row.get("grandparentTitle"),
        status=state if state in ("playing", "paused", "buffering") else "unknown",
        position_s=_seconds(row.get("viewOffset"), 1000),
        duration_s=_seconds(row.get("duration"), 1000) or None,
    )


def _jellyfin(raw: object, *, latest: bool) -> Media:
    if not isinstance(raw, list):
        raise TypeError("Expected media list")
    if latest:
        return Media(status="latest", recent=[item["Name"] for item in raw[:3]])
    for session in raw:
        if item := session.get("NowPlayingItem"):
            state = session.get("PlayState") or {}
            return Media(
                title=item.get("Name"),
                series=item.get("SeriesName"),
                status="paused" if state.get("IsPaused") else "playing",
                position_s=_seconds(state.get("PositionTicks"), 10_000_000),
                duration_s=_seconds(item.get("RunTimeTicks"), 10_000_000) or None,
            )
    return Media(status="idle")


class MediaServer(Provider[JsonValue]):
    id = "media-server"
    source = "Media server"
    refresh_interval = timedelta(seconds=30)
    stale_after = timedelta(seconds=90)
    min_request_interval = timedelta(seconds=2)
    backoff_base = timedelta(seconds=30)

    def __init__(
        self,
        kind: str,
        connection: str,
        *,
        user: str | None = None,
        client_id: str = "",
        allow_private: bool = False,
        resolver: Resolver = system_resolver,
        inner: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.kind = kind
        self._connection = connection
        self._user = user
        self._client_id = client_id
        self._private = allow_private
        self._resolver = resolver
        self._inner = inner
        if user:
            self.refresh_interval = timedelta(minutes=5)
            self.stale_after = timedelta(minutes=15)

    @property
    def params(self) -> tuple[str, str, bool]:
        return self.kind, _key(self._connection, self._user, self._client_id), self._private

    def simulated(self) -> Self:
        return self

    def sample(self, now: datetime) -> JsonValue:
        del now
        if self._user:
            return Media(
                status="latest", recent=["Ice Roads", "The Canopy", "Signal Hill"]
            ).model_dump(mode="json")
        return MEDIA_DEMO.model_dump(mode="json")

    def _request(self) -> tuple[httpx.URL, dict[str, str]]:
        origin, _, token = self._connection.partition("|")
        url = httpx.URL(origin)
        if url.scheme != "https" or not url.host or url.userinfo or url.query or url.fragment:
            raise ValueError("Expected an HTTPS base URL")
        if not re.fullmatch(r"[a-zA-Z0-9._~-]+", token):
            raise ValueError("Invalid token")
        base = url.path.rstrip("/")
        if self.kind == "plex":
            return url.copy_with(path=base + "/status/sessions"), {
                "X-Plex-Token": token,
                "X-Plex-Client-Identifier": self._client_id,
                "X-Plex-Product": "PixelHub",
            }
        headers = {"Authorization": f'MediaBrowser Client="PixelHub", Token="{token}"'}
        if self._user:
            return url.copy_with(
                path=base + "/Items/Latest",
                params={"userId": str(UUID(self._user)), "limit": "3", "enableImages": "false"},
            ), headers
        return url.copy_with(path=base + "/Sessions"), headers

    async def fetch(self, client: httpx.AsyncClient) -> JsonValue:
        del client
        try:
            url, headers = self._request()
            async with GuardedTransport(
                allow_private=self._private, resolver=self._resolver, inner=self._inner
            ) as transport:
                raw = await _read(transport, url, headers)
            result = _plex(raw) if self.kind == "plex" else _jellyfin(raw, latest=bool(self._user))
        except Exception:  # noqa: BLE001 - never reveal server, token, identity or response
            raise ValueError(
                "Media server unavailable. Check connection and permissions."
            ) from None
        return result.model_dump(mode="json")
