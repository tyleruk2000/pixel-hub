"""Discover, validate and instantiate built-in and trusted local plugins.

A local plugin is a ``.py`` file or a package directory inside one of
``settings.plugin_dirs`` that defines ``PLUGIN = <AppPlugin subclass>``. Plugins
are ordinary Python running with PixelHub's privileges: they are trusted, not
sandboxed. Nothing is ever fetched from the network.

Built-in apps failing validation is a bug and raises. A broken local plugin is
logged, reported in ``AppRegistry.problems`` and skipped. Invalid user config
for any app raises ``ConfigError`` (configuration fails loudly).
"""

from __future__ import annotations

import importlib.util
import inspect
import logging
import re
import sys
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

from pydantic import BaseModel, ValidationError

from pixelhub.config import ConfigError, format_errors
from pixelhub.sdk import AppManifest, AppPlugin

if TYPE_CHECKING:
    from types import ModuleType

    from pixelhub.config import Settings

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

    def config_schema(self) -> dict[str, Any]:
        return self.plugin.config_schema()


@dataclass(slots=True)
class AppRegistry:
    apps: dict[str, InstalledApp]
    problems: list[PluginProblem] = field(default_factory=list)

    def get(self, app_id: str) -> InstalledApp:
        try:
            return self.apps[app_id]
        except KeyError:
            raise UnknownAppError(app_id) from None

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


def build_registry(settings: Settings, builtins: Iterable[type[AppPlugin[Any]]]) -> AppRegistry:
    """Load built-ins and local plugins, validate configs and create one instance per app."""
    problems: list[PluginProblem] = []
    candidates: list[tuple[type[AppPlugin[Any]], str]] = [
        (validate_plugin_class(cls), BUILTIN_SOURCE) for cls in builtins
    ]
    candidates.extend(_discover_local(settings.plugin_dirs, problems))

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
        config = _validate_config(cls, settings.apps.get(app_id, {}))
        try:
            plugin = cls(config)
        except Exception as exc:
            if source == BUILTIN_SOURCE:
                raise
            _report(problems, source, f"constructing {app_id!r} failed: {exc!r}")
            continue
        apps[app_id] = InstalledApp(plugin, source)

    _check_config_keys(settings, apps, problems)
    if settings.default_app not in apps:
        raise ConfigError(
            f"default_app {settings.default_app!r} is not installed; "
            f"available: {', '.join(sorted(apps))}"
        )
    return AppRegistry(apps, problems)


def _validate_config(cls: type[AppPlugin[Any]], raw: dict[str, Any]) -> BaseModel:
    try:
        return cls.Config.model_validate(raw)
    except ValidationError as exc:
        raise ConfigError(
            f"invalid config for app {cls.manifest.id!r}:\n{format_errors(exc)}"
        ) from exc


def _check_config_keys(
    settings: Settings, apps: dict[str, InstalledApp], problems: list[PluginProblem]
) -> None:
    unknown = sorted(set(settings.apps) - set(apps))
    if not unknown:
        return
    message = f"config given for apps that are not installed: {', '.join(unknown)}"
    if problems:
        # The config may belong to a local plugin that failed to load; that is already reported.
        _report(problems, "config", message)
        return
    raise ConfigError(f"{message}; installed: {', '.join(sorted(apps))}")


def _report(problems: list[PluginProblem], source: str, message: str) -> None:
    log.error("plugin %s skipped: %s", source, message)
    problems.append(PluginProblem(source, message))


def _discover_local(
    plugin_dirs: Iterable[Path], problems: list[PluginProblem]
) -> Iterator[tuple[type[AppPlugin[Any]], str]]:
    for index, directory in enumerate(plugin_dirs):
        if not directory.is_dir():
            _report(problems, str(directory), "plugin directory does not exist")
            continue
        for entry in sorted(directory.iterdir()):
            if entry.name.startswith(("_", ".")):
                continue
            is_package = entry.is_dir() and (entry / "__init__.py").is_file()
            if not (is_package or (entry.is_file() and entry.suffix == ".py")):
                continue
            try:
                cls = _load_plugin(entry, is_package=is_package, index=index)
            except Exception as exc:  # noqa: BLE001 - arbitrary plugin code; reported, never fatal
                _report(problems, str(entry), f"{type(exc).__name__}: {exc}")
                continue
            yield cls, str(entry)


def _load_plugin(entry: Path, *, is_package: bool, index: int) -> type[AppPlugin[Any]]:
    module = _import_plugin(entry, is_package=is_package, index=index)
    candidate = getattr(module, PLUGIN_ATTRIBUTE, None)
    if candidate is None:
        raise PluginError(f"module must define {PLUGIN_ATTRIBUTE} = <AppPlugin subclass>")
    return validate_plugin_class(candidate)


def _import_plugin(entry: Path, *, is_package: bool, index: int) -> ModuleType:
    stem = re.sub(r"\W", "_", entry.stem)
    name = f"pixelhub_local_plugin_{index}_{stem}"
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
