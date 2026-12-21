"""RSS 2.0, RSS 1.0 (RDF) and Atom feeds, parsed with the standard library only.

Parsing is defused: the document goes straight to ``pyexpat`` with handlers
that refuse any DTD entity declaration and every external entity reference, so
"billion laughs", quadratic blow-up and XXE payloads are rejected before any
expansion happens. Names are reduced to their local part (namespaces ignored),
the body is capped at ``MAX_BYTES`` and nesting at ``MAX_DEPTH``. Titles and
summaries lose any HTML markup.
"""

from __future__ import annotations

import email.utils
import html
import re
from collections.abc import Hashable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING
from xml.parsers import expat

from pixelhub.integrations.custom.http import source_label, url_digest
from pixelhub.providers import Provider
from pixelhub.providers.netguard import Resolver, guarded_client, read_limited, system_resolver
from pixelhub.sdk.sources import CUSTOM_RSS

if TYPE_CHECKING:
    import httpx
    from pydantic import JsonValue

    from pixelhub.integrations.settings import RssSource

MAX_BYTES = 1_000_000
MAX_DEPTH = 32
MAX_TEXT = 2_000
SUMMARY_CHARS = 200
TITLE_CHARS = 160
FEED_TYPES = (
    "application/rss+xml",
    "application/atom+xml",
    "application/rdf+xml",
    "application/xml",
    "text/xml",
)


class FeedError(ValueError):
    """Not a feed this parser accepts (malformed, a DTD with entities, unknown root)."""


@dataclass(slots=True)
class _Node:
    name: str
    attrs: dict[str, str]
    children: list[_Node] = field(default_factory=list)
    text: list[str] = field(default_factory=list)

    def child(self, name: str) -> _Node | None:
        return next((c for c in self.children if c.name == name), None)

    def all(self, name: str) -> list[_Node]:
        return [c for c in self.children if c.name == name]

    def value(self) -> str:
        return "".join(self.text).strip()


def _local(name: str) -> str:
    return name.rsplit("}", 1)[-1].rsplit(":", 1)[-1]


def _refuse(*_args: object) -> None:
    raise FeedError("feeds with DTD entity declarations are refused")


def parse_xml(data: bytes) -> _Node:
    """A small element tree from ``data``; raises ``FeedError`` for anything unsafe."""
    if len(data) > MAX_BYTES:
        raise FeedError(f"the feed is larger than {MAX_BYTES} bytes")
    parser = expat.ParserCreate(namespace_separator="}")
    parser.SetParamEntityParsing(expat.XML_PARAM_ENTITY_PARSING_NEVER)
    parser.EntityDeclHandler = _refuse
    parser.UnparsedEntityDeclHandler = _refuse
    parser.ExternalEntityRefHandler = _refuse  # type: ignore[assignment]
    stack: list[_Node] = []
    root: list[_Node] = []

    def start(name: str, attrs: dict[str, str]) -> None:
        if len(stack) >= MAX_DEPTH:
            raise FeedError("the feed is nested too deeply")
        node = _Node(_local(name), {_local(k): v for k, v in attrs.items()})
        if stack:
            stack[-1].children.append(node)
        else:
            root.append(node)
        stack.append(node)

    def data_(text: str) -> None:
        if stack and sum(map(len, stack[-1].text)) < MAX_TEXT:
            stack[-1].text.append(text)

    def end(_name: str) -> None:
        node = stack.pop()
        if stack and node.text:  # mixed content: a child's text joins its parent's
            data_(node.value())

    parser.StartElementHandler = start
    parser.EndElementHandler = end
    parser.CharacterDataHandler = data_
    try:
        parser.Parse(data, True)  # noqa: FBT003 - positional-only
    except expat.ExpatError as exc:
        raise FeedError(f"not well-formed XML: {expat.ErrorString(exc.code)}") from None
    if not root:
        raise FeedError("empty document")
    return root[0]


_TAGS = re.compile(r"<[^>]*>")
_SPACE = re.compile(r"\s+")


def plain(text: str, limit: int) -> str:
    """HTML to one line of plain text, at most ``limit`` characters."""
    text = _SPACE.sub(" ", html.unescape(_TAGS.sub(" ", text))).strip()
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def _when(text: str) -> str | None:
    text = text.strip()
    if not text:
        return None
    try:
        when = email.utils.parsedate_to_datetime(text)
    except (TypeError, ValueError):
        try:
            when = datetime.fromisoformat(text.replace("Z", "+00:00"))
        except ValueError:
            return None
    if when.tzinfo is None:
        when = when.replace(tzinfo=UTC)
    return when.astimezone(UTC).isoformat()


def _item(node: _Node, *, atom: bool) -> dict[str, JsonValue]:
    title = node.child("title")
    if atom:
        links = node.all("link")
        alternate = next(
            (ln for ln in links if ln.attrs.get("rel", "alternate") == "alternate"), None
        )
        link = alternate or (links[0] if links else None)
        href = link.attrs.get("href", "") if link else ""
        when = node.child("published") or node.child("updated")
        summary = node.child("summary") or node.child("content")
    else:
        link_node = node.child("link")
        href = link_node.value() if link_node else ""
        when = node.child("pubDate") or node.child("date")
        summary = node.child("description")
    return {
        "title": plain(title.value(), TITLE_CHARS) if title else "",
        "link": href if href.startswith(("http://", "https://")) else "",
        "published": _when(when.value()) if when else None,
        "summary": plain(summary.value(), SUMMARY_CHARS) if summary else "",
    }


def parse_feed(data: bytes, max_items: int = 30) -> dict[str, JsonValue]:
    """``{"title", "items": [{"title", "link", "published", "summary"}]}``."""
    root = parse_xml(data)
    if root.name == "rss":
        channel = root.child("channel")
        if channel is None:
            raise FeedError("RSS without a channel")
        title_node, items, atom = channel.child("title"), channel.all("item"), False
    elif root.name == "RDF":
        channel = root.child("channel")
        title_node = channel.child("title") if channel else None
        items, atom = root.all("item"), False
    elif root.name == "feed":
        title_node, items, atom = root.child("title"), root.all("entry"), True
    else:
        raise FeedError(f"<{root.name}> is not an RSS or Atom feed")
    parsed = [_item(node, atom=atom) for node in items[:max_items]]
    return {
        "title": plain(title_node.value(), TITLE_CHARS) if title_node else "",
        "items": [item for item in parsed if item["title"]],
    }


@dataclass(frozen=True, slots=True)
class SimulatedFeed:
    name: str

    def sample(self, now: datetime) -> JsonValue:
        n = int(now.timestamp() // 600)
        return {
            "title": self.name,
            "items": [
                {
                    "title": f"Simulated headline {n - i}: nothing has happened",
                    "link": "",
                    "published": (now - timedelta(minutes=10 * i)).isoformat(),
                    "summary": "",
                }
                for i in range(5)
            ],
        }


class RssFeed(Provider["JsonValue"]):
    id = CUSTOM_RSS
    backoff_base = timedelta(minutes=1)
    backoff_max = timedelta(hours=1)

    def __init__(
        self,
        source: RssSource,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
        resolver: Resolver = system_resolver,
    ) -> None:
        self.source_id = source.id
        self.name = source.name
        self.url = source.url
        self.allow_private = source.allow_private
        self.max_items = source.max_items
        self.refresh_interval = timedelta(seconds=source.interval_s)
        self.stale_after = self.refresh_interval * 4
        self.source = source_label(source.url)
        self._transport = transport
        self._resolver = resolver

    @property
    def params(self) -> tuple[Hashable, ...]:
        return (self.source_id, url_digest(self.url), self.allow_private, self.max_items)

    async def fetch(self, client: httpx.AsyncClient) -> JsonValue:
        del client
        async with (
            guarded_client(
                allow_private=self.allow_private, inner=self._transport, resolver=self._resolver
            ) as guarded,
            guarded.stream("GET", self.url, headers={"Accept": ", ".join(FEED_TYPES)}) as response,
        ):
            response.raise_for_status()
            media = response.headers.get("content-type", "").split(";", 1)[0].strip().lower()
            if media not in FEED_TYPES:
                raise FeedError(f"unexpected content type {media or 'none'!r}")
            body = await read_limited(response, MAX_BYTES)
        return parse_feed(body, self.max_items)

    def simulated(self) -> SimulatedFeed:
        return SimulatedFeed(self.name)
