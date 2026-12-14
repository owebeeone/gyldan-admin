"""Input to the shared Workbench panels, supplied by either desktop."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from .graph import define_grip

if TYPE_CHECKING:
    from .runtime import UiCtx


@dataclass(frozen=True)
class ToolLink:
    """How a tool is invoked. ``params`` is persisted with the tab; ``transient`` is not."""

    tool_id: str
    params: Mapping[str, Any] = field(default_factory=dict)
    transient: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class TabRecord:
    """One open tab in the desktop document. Serializable references only."""

    id: str | int
    tool_id: str
    area: str
    params: Mapping[str, Any] = field(default_factory=dict)


DESKTOP_THEME = define_grip("Desktop.Theme", "dark")


@dataclass(frozen=True)
class TabEnv:
    """What a tool view is rendered with: its tab identity and grip context."""

    tab_id: str | int
    tool_id: str
    ctx: UiCtx
    appearance: Any = DESKTOP_THEME
    drafts: dict = field(default_factory=dict, compare=False)


DESKTOP_TABS = define_grip("Desktop.Tabs", ())  # tuple[TabRecord, ...]
DESKTOP_OPEN_TOOL = define_grip("Desktop.OpenTool", value_type=object)  # (ToolLink) -> None
DESKTOP_SET_TAB_PARAMS = define_grip("Desktop.SetTabParams", value_type=object)  # (tab_id, params) -> None
DESKTOP_PICK_DIRECTORY = define_grip("Desktop.PickDirectory", value_type=object)  # (on_chosen) -> None
