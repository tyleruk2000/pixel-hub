"""Discover, validate and instantiate built-in and trusted local plugins.

A local plugin is a ``.py`` file or a package directory inside the plugin
directory (``<data_dir>/plugins``) that defines ``PLUGIN = <AppPlugin subclass>``.
Plugins are ordinary Python running with PixelHub's privileges: they are
trusted, not sandboxed. Nothing is ever fetched from the network.

Built-in apps failing validation is a bug and raises. A broken local plugin is
logged, reported in ``AppRegistry.problems`` and skipped. A stored config that
no longer validates (say, after an app upgrade) is reported and the app starts
with its defaults, so one bad value never stops the service.
"""

from __future__ import annotations

import importlib.util
import inspect
import logging
import re
import sys
from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from pydantic import BaseModel, ValidationError

from pixelhub.sdk import AppManifest, AppPlugin

if TYPE_CHECKING:
    from pathlib import Path
    from types import ModuleType

log = logging.getLogger(__name__)

BUILTIN_SOURCE = "builtin"
AVAILABLE_PROVIDERS: frozenset[str] = frozenset()
"""Data providers arrive in Phase 4; until then no plugin may require one."""
PLUGIN_ATTRIBUTE = "PLUGIN"


class PluginError(Exception):
    """A plugin class does not satisfy the app contract."""


class UnknownAppError(LookupError):
    def __init__(self, app_id: str) -> None:
        super().__init__(f"unknown app {app_id!r}")
        self.app_id = app_id


@dataclass(frozen=True, slots=True)
class PluginProblem:
    source: str
    message: str


@dataclass(frozen=True, slots=True)
class InstalledApp:
    plugin: AppPlugin[Any]
    source: str
    """``"builtin"`` or the path of the local plugin."""

    @property
    def manifest(self) -> AppManifest:
        return self.plugin.manifest

    @property
    def module(self) -> str:
        """The plugin's module; log records from it are attributed to this app."""
        return type(self.plugin).__module__

    def config_schema(self) -> dict[str, Any]:
        return self.plugin.config_schema()

    def validate_config(self, raw: Mapping[str, Any]) -> BaseModel:
        """Validate ``raw`` with the app's ``Config``; raises ``pydantic.ValidationError``."""
        return type(self.plugin).Config.model_validate(raw)

    def with_config(self, config: BaseModel) -> InstalledApp:
        """A fresh instance of this app with ``config``; raises whatever the plugin raises."""
        return InstalledApp(type(self.plugin)(config), self.source)


@dataclass(slots=True)
class AppRegistry:
    """User-facing apps (in catalogue order) plus internal system screens.

    System apps (such as the first-run setup screen) can be rendered by the
    engine but are never listed, configured or previewed through the API.
    """

    apps: dict[str, InstalledApp]
    problems: list[PluginProblem] = field(default_factory=list)
    system: dict[str, InstalledApp] = field(default_factory=dict)

    def get(self, app_id: str) -> InstalledApp:
        """A user-facing app."""
        try:
            return self.apps[app_id]
        except KeyError:
            raise UnknownAppError(app_id) from None

    def resolve(self, app_id: str) -> InstalledApp:
        """A user-facing or system app (for the engine)."""
        found = self.apps.get(app_id) or self.system.get(app_id)
        if found is None:
            raise UnknownAppError(app_id)
        return found

    def replace(self, app: InstalledApp) -> None:
        """Swap in a reconfigured instance of an installed app."""
        table = self.system if app.manifest.id in self.system else self.apps
        if app.manifest.id not in table:
            raise UnknownAppError(app.manifest.id)
        table[app.manifest.id] = app

    def all(self) -> Iterator[InstalledApp]:
        yield from self.apps.values()
        yield from self.system.values()

    def __contains__(self, app_id: object) -> bool:
        return app_id in self.apps

    def __iter__(self) -> Iterator[InstalledApp]:
        return iter(self.apps.values())


def validate_plugin_class(candidate: object) -> type[AppPlugin[Any]]:
    """Check that ``candidate`` is a concrete, well-formed ``AppPlugin`` subclass."""
    if not (inspect.isclass(candidate) and issubclass(candidate, AppPlugin)):
        raise PluginError(f"{candidate!r} is not an AppPlugin subclass")
    if inspect.isabstract(candidate):
        missing = ", ".join(sorted(getattr(candidate, "__abstractmethods__", ())))
        raise PluginError(f"{candidate.__name__} does not implement: {missing}")
    manifest = getattr(candidate, "manifest", None)
    if not isinstance(manifest, AppManifest):
        raise PluginError(f"{candidate.__name__}.manifest must be an AppManifest instance")
    config_cls = getattr(candidate, "Config", None)
    if not (inspect.isclass(config_cls) and issubclass(config_cls, BaseModel)):
        raise PluginError(f"{candidate.__name__}.Config must be a pydantic BaseModel subclass")
    unknown = sorted(set(manifest.required_providers) - AVAILABLE_PROVIDERS)
    if unknown:
        raise PluginError(
            f"app {manifest.id!r} requires unavailable providers: {', '.join(unknown)}"
        )
    return candidate


def build_registry(
    builtins: Iterable[type[AppPlugin[Any]]],
    *,
    plugin_dir: Path | None = None,
    configs: Mapping[str, Mapping[str, Any]] | None = None,
    system: Iterable[AppPlugin[Any]] = (),
) -> AppRegistry:
    """Load built-ins and local plugins and create one instance per app.

    ``configs`` holds stored per-app configs keyed by app id; configs for apps
    that are not installed are ignored (they stay stored for when the plugin
    returns). ``system`` adds ready-made internal screens.
    """
    problems: list[PluginProblem] = []
    stored = configs or {}
    candidates: list[tuple[type[AppPlugin[Any]], str]] = [
        (validate_plugin_class(cls), BUILTIN_SOURCE) for cls in builtins
    ]
    if plugin_dir is not None and plugin_dir.is_dir():
        candidates.extend(_discover_local(plugin_dir, problems))

    apps: dict[str, InstalledApp] = {}
    for cls, source in candidates:
        app_id = cls.manifest.id
        if app_id in apps:
            if source == BUILTIN_SOURCE:
                raise PluginError(f"duplicate built-in app id {app_id!r}")
            _report(
                problems, source, f"app id {app_id!r} is already provided by {apps[app_id].source}"
            )
            continue
        config = _stored_config(cls, stored.get(app_id, {}), problems)
        try:
            plugin = cls(config)
        except Exception as exc:
            if source == BUILTIN_SOURCE:
                raise
            _report(problems, source, f"constructing {app_id!r} failed: {exc!r}")
            continue
        apps[app_id] = InstalledApp(plugin, source)

    system_apps = {p.manifest.id: InstalledApp(p, BUILTIN_SOURCE) for p in system}
    clash = sorted(set(system_apps) & set(apps))
    if clash:
        raise PluginError(f"system app ids clash with installed apps: {', '.join(clash)}")
    return AppRegistry(apps, problems, system_apps)


def format_errors(exc: ValidationError) -> str:
    return "; ".join(
        f"{'.'.join(str(part) for part in error['loc']) or '(root)'}: {error['msg']}"
        for error in exc.errors()
    )


def _stored_config(
    cls: type[AppPlugin[Any]], raw: Mapping[str, Any], problems: list[PluginProblem]
) -> BaseModel:
    try:
        return cls.Config.model_validate(raw)
    except ValidationError as exc:
        _report(
            problems,
            "config",
            f"stored config for {cls.manifest.id!r} is invalid ({format_errors(exc)}); "
            "using defaults until it is saved again",
        )
        return cls.Config()


def _report(problems: list[PluginProblem], source: str, message: str) -> None:
    log.error("plugin %s skipped: %s", source, message)
    problems.append(PluginProblem(source, message))


def _discover_local(
    directory: Path, problems: list[PluginProblem]
) -> Iterator[tuple[type[AppPlugin[Any]], str]]:
    for entry in sorted(directory.iterdir()):
        if entry.name.startswith(("_", ".")):
            continue
        is_package = entry.is_dir() and (entry / "__init__.py").is_file()
        if not (is_package or (entry.is_file() and entry.suffix == ".py")):
            continue
        try:
            cls = _load_plugin(entry, is_package=is_package)
        except Exception as exc:  # noqa: BLE001 - arbitrary plugin code; reported, never fatal
            _report(problems, str(entry), f"{type(exc).__name__}: {exc}")
            continue
        yield cls, str(entry)


def _load_plugin(entry: Path, *, is_package: bool) -> type[AppPlugin[Any]]:
    module = _import_plugin(entry, is_package=is_package)
    candidate = getattr(module, PLUGIN_ATTRIBUTE, None)
    if candidate is None:
        raise PluginError(f"module must define {PLUGIN_ATTRIBUTE} = <AppPlugin subclass>")
    return validate_plugin_class(candidate)


def _import_plugin(entry: Path, *, is_package: bool) -> ModuleType:
    stem = re.sub(r"\W", "_", entry.stem)
    name = f"pixelhub_local_plugin_{stem}"
    location = entry / "__init__.py" if is_package else entry
    spec = importlib.util.spec_from_file_location(
        name, location, submodule_search_locations=[str(entry)] if is_package else None
    )
    if spec is None or spec.loader is None:
        raise PluginError(f"cannot import {entry}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    try:
        spec.loader.exec_module(module)
    except BaseException:
        del sys.modules[name]
        raise
    return module
