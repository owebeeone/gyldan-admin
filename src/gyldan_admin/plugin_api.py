"""The two-way contract between the Workbench shell and its plugins.

Modelled on the Gryth plugin contract: a plugin is one typed grip used as a key
into a registry map, and everything else runs through grips and taps.

* A plugin *advertises* tools as data (:class:`ToolDef`). The shell never
  imports a plugin; it lays tools out from that data.
* Each open tab gets its own grip context, held by the shell for as long as the
  tab record exists. ``ToolDef.tab_taps`` supplies the taps for that context.
* Plugins talk to the shell and to each other through grips only. Shell
  intents are function values published as grips (``DESKTOP_*``).
* Importing a plugin module is what registers it. The list of plugins is the
  explicit import list in ``gyldan_admin.plugins``.

Plugin packages depend on this module and ``gyldan_admin.runtime`` only.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Any

from grip_core import create_atom_value_tap

from .runtime import UiCtx, define_grip, home, ui_ctx

__all__ = [
    "AdminPlugin", "TabEnv", "TabRecord", "ToolDef", "ToolLink",
    "DESKTOP_CLOSE_TAB", "DESKTOP_NOTICE", "DESKTOP_OPEN_TOOL", "DESKTOP_PICK_DIRECTORY",
    "DESKTOP_SET_TAB_PARAMS", "DESKTOP_SET_THEME", "DESKTOP_STATUS", "DESKTOP_TABS", "DESKTOP_THEME",
    "PLUGIN_REGISTRY", "add_entry", "all_tools", "intent", "remove_entry",
]

ROLES = ("explorer", "stage", "detail", "pulse")


@dataclass(frozen=True)
class ToolLink:
    """How a tool is invoked. ``params`` is persisted with the tab; ``transient`` is not."""

    tool_id: str
    params: Mapping[str, Any] = field(default_factory=dict)
    transient: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class TabRecord:
    """One open tab in the desktop document. Serializable references only."""

    id: str
    tool_id: str
    area: str
    params: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class TabEnv:
    """What a tool view is rendered with: its tab identity and grip context."""

    tab_id: str
    tool_id: str
    ctx: UiCtx


@dataclass(frozen=True)
class ToolDef:
    label: str
    view: Any  # @pyrolyze component taking one TabEnv
    role: str = "stage"  # docking area: explorer | stage | detail | pulse
    glyph: str = "◆"
    description: str = ""
    # Taps registered on the tab's own context when the tab opens.
    tab_taps: Callable[[str, Mapping[str, Any], Mapping[str, Any]], Sequence[Any]] | None = None
    # Runs on the Qt thread after every reconcile of the view: wire native
    # signals and item models here. Must be idempotent.
    native: Callable[[Any, TabEnv], None] | None = None
    # Tab title from the persisted params.
    title: Callable[[Mapping[str, Any]], str] | None = None
    # "new": every link opens a tab. "match": reuse a tab with equal params.
    # "single": at most one tab. "preview": reuse the tab that is not kept.
    reuse: str = "match"
    # Re-aim an existing tab's taps at a new link (for "preview" and "single").
    retarget: Callable[[Sequence[Any], Mapping[str, Any], Mapping[str, Any]], None] | None = None
    launcher: bool = True


@dataclass(frozen=True)
class AdminPlugin:
    name: str
    tools: Mapping[str, ToolDef] = field(default_factory=dict)
    description: str = ""


PluginRegistry = Mapping[Any, AdminPlugin]

PLUGIN_REGISTRY = define_grip("Plugins.Registry", MappingProxyType({}))
_registry_tap = create_atom_value_tap(PLUGIN_REGISTRY, initial=MappingProxyType({}))
home.register_tap(_registry_tap)


def add_entry(grip: Any, plugin: AdminPlugin) -> None:
    """Advertise ``plugin`` under its identity grip. Re-adding replaces it."""
    _registry_tap.update(lambda prev: MappingProxyType({**prev, grip: plugin}))


def remove_entry(grip: Any) -> None:
    _registry_tap.update(lambda prev: MappingProxyType({k: v for k, v in prev.items() if k is not grip}))


def all_tools(registry: PluginRegistry | None) -> dict[str, ToolDef]:
    """Every advertised tool by id. A later registration wins an id clash."""
    tools: dict[str, ToolDef] = {}
    for plugin in (registry or {}).values():
        tools.update(plugin.tools)
    return tools


# ---- shell intents and shell state, provided by the shell ----------------

DESKTOP_TABS = define_grip("Desktop.Tabs", ())  # tuple[TabRecord, ...]
DESKTOP_OPEN_TOOL = define_grip("Desktop.OpenTool", value_type=object)  # (ToolLink) -> None
DESKTOP_CLOSE_TAB = define_grip("Desktop.CloseTab", value_type=object)  # (tab_id) -> None
DESKTOP_SET_TAB_PARAMS = define_grip("Desktop.SetTabParams", value_type=object)  # (tab_id, params) -> None
DESKTOP_NOTICE = define_grip("Desktop.Notice", value_type=object)  # (text) -> None
DESKTOP_STATUS = define_grip("Desktop.Status", "")  # last notice text
DESKTOP_PICK_DIRECTORY = define_grip("Desktop.PickDirectory", value_type=object)  # (on_chosen) -> None
DESKTOP_THEME = define_grip("Desktop.Theme", "dark")  # dark | light
DESKTOP_SET_THEME = define_grip("Desktop.SetTheme", value_type=object)  # (name) -> None


def intent(grip: Any) -> Callable[..., None]:
    """The shell's current handler for an intent grip; a no-op before the shell is up."""
    handler = ui_ctx().get(grip)
    return handler if callable(handler) else _ignore


def _ignore(*_args: Any, **_kwargs: Any) -> None:
    return None
