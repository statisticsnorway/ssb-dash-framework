import plotly.graph_objects as go
import pytest
from dash._callback import GLOBAL_CALLBACK_MAP

from ssb_dash_framework import FigureDisplay
from ssb_dash_framework import MultiModule
from ssb_dash_framework import app_setup
from ssb_dash_framework import main_layout


def _figures() -> list[FigureDisplay]:
    return [
        FigureDisplay(label=f"Figure {i}", figure_func=go.Figure, inputs=[])
        for i in range(2)
    ]


def test_import() -> None:
    assert MultiModule is not None


def test_layout_contains_each_module() -> None:
    figures = _figures()
    module = MultiModule(label="test", module_list=figures)

    contents = module.module_layout.children[1].children
    assert [content.children for content in contents] == [
        figure.module_layout for figure in figures
    ]


@pytest.mark.parametrize("as_type", ["Tab", "Window"])
def test_in_main_layout(as_type: str) -> None:
    app = app_setup(
        port=8070, service_prefix="/", stylesheet="lumen", enable_logging=False
    )
    module = MultiModule(label="test", module_list=_figures())

    tab_list = [module] if as_type == "Tab" else []
    window_list = [module] if as_type == "Window" else []
    app.layout = main_layout(window_list=window_list, tab_list=tab_list)

    assert module.implemented_as == as_type


def test_dropdown_shows_selected_module() -> None:
    module = MultiModule(label="test", module_list=_figures())
    dropdown_id = f"{module.module_number}-multimodule-dropdown"
    show_selected = next(
        entry["callback"].__wrapped__
        for entry in GLOBAL_CALLBACK_MAP.values()
        if {"id": dropdown_id, "property": "value"} in entry["inputs"]
    )

    assert show_selected(1) == [{"display": "none"}, {"display": "block"}]


def test_invalid_module_list() -> None:
    with pytest.raises(ValueError, match="label"):
        MultiModule(label="test", module_list=["not a module"])
