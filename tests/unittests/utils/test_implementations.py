from abc import ABC
from abc import abstractmethod
from typing import Any

import dash_bootstrap_components as dbc
import pytest
from dash import html
from dash.development.base_component import Component

from ssb_dash_framework import DesktopBase
from ssb_dash_framework import TabImplementation
from ssb_dash_framework import WindowImplementation


def test_tab_implementation() -> None:
    class test_module(ABC):
        _id_number = 0

        def __init__(self) -> None:
            self.module_number = test_module._id_number
            self.module_name = "Test"
            self.module_layout = html.Div()
            self.label = "Label"
            self.module_callbacks()

        @abstractmethod
        def layout(self) -> None:
            pass

        def module_callbacks(self) -> str:
            return ""

    class test_module_tab(TabImplementation, test_module):
        def __init__(self) -> None:
            """Initializes the AarsregnskapTab class."""
            test_module.__init__(self)
            TabImplementation.__init__(self)

    instanced_tab_module = test_module_tab()
    if not isinstance(instanced_tab_module.layout(), dbc.Tab):
        raise TypeError(
            f"Layout returned from tab implementation should be type 'dbc.Tab'. Returned: {type(instanced_tab_module.layout())}"
        )


def test_window_implementation() -> None:
    class test_module(ABC):
        _id_number = 0

        def __init__(self) -> None:
            self.module_number = test_module._id_number
            self.module_name = "Test"
            self.module_layout = html.Div()
            self.label = "Label"
            self.module_callbacks()

        @abstractmethod
        def layout(self) -> None:
            pass

        def module_callbacks(self) -> str:
            return ""

    class test_module_window(WindowImplementation, test_module):
        def __init__(self) -> None:
            """Initializes the AarsregnskapTab class."""
            test_module.__init__(self)
            WindowImplementation.__init__(self)

    instanced_window_module = test_module_window()
    if not isinstance(instanced_window_module.layout(), html.Div):
        raise TypeError(
            f"Layout returned from tab implementation should be type 'html.Div'. Returned: {type(instanced_window_module.layout())}"
        )
    if not hasattr(instanced_window_module, "_window_n"):
        raise AttributeError("Missing attribute '_window_n'")
    if not hasattr(instanced_window_module, "icon"):
        raise AttributeError("Missing attribute 'icon'")


def _collect_component_ids(node: Any) -> list[str]:
    ids: list[str] = []
    if isinstance(node, Component):
        comp_id = getattr(node, "id", None)
        if comp_id is not None:
            ids.append(str(comp_id))
        children = getattr(node, "children", None)
        if isinstance(children, (list, tuple)):
            for child in children:
                ids.extend(_collect_component_ids(child))
        elif children is not None:
            ids.extend(_collect_component_ids(children))
    elif isinstance(node, (list, tuple)):
        for item in node:
            ids.extend(_collect_component_ids(item))
    return ids


class _DummyMultiWindowModule(DesktopBase):
    def __init__(
        self,
        desktop_window: bool = False,
        multi_window: bool = False,
        max_windows: int = 5,
    ) -> None:
        self.label = "Dummy"
        super().__init__(
            desktop_window=desktop_window,
            multi_window=multi_window,
            max_windows=max_windows,
        )

    def layout(self) -> html.Div:
        return html.Div(id=f"{self.module_id}-content")

    def module_callbacks(self) -> None:
        pass


def test_module_base_multi_window_validation() -> None:
    with pytest.raises(ValueError, match="multi_window=True"):
        _DummyMultiWindowModule(desktop_window=False, multi_window=True)

    with pytest.raises(ValueError, match="max_windows"):
        _DummyMultiWindowModule(desktop_window=True, multi_window=True, max_windows=0)

    mod = _DummyMultiWindowModule(desktop_window=True, multi_window=True, max_windows=3)
    mod.set_implementation("Window")
    window_layout = mod._internal_layout()
    ids = _collect_component_ids(window_layout)
    assert len(ids) == len(set(ids))
    assert f"{mod.base_module_id}-pool-limit-signal" in ids
    assert f"sidebar-{mod.base_module_id}-modal-button" in ids
    for slot_id in mod._pool_module_ids:
        assert f"{slot_id}-window" in ids
        assert f"{slot_id}-window-open-signal" not in ids
        assert f"{slot_id}-window-mount-signal" in ids
        assert f"{slot_id}-lazy-body" in ids
        assert f"{slot_id}-lazy-extras" in ids
        assert f"{slot_id}-content" not in ids
