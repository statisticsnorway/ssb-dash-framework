"""Reusable desktop-window layout components."""

import logging
from typing import Any

from dash import callback
from dash import dcc
from dash import html
from dash.dependencies import Input
from dash.dependencies import Output
from dash.dependencies import State
from dash.development.base_component import Component
from dash.exceptions import PreventUpdate
from dash_iconify import DashIconify

from .alert_handler import create_alert
from .functions import sidebar_button

logger = logging.getLogger(__name__)


def desktop_window(
    module_id: str,
    title: str | Component,
    children: Component | list[Component],
    icon: str | Component = "",
    width: str = "1100px",
    height: str = "700px",
    open_button_id: str | None = None,
    pool_group: str | None = None,
    pool_index: int | None = None,
    max_windows: int | None = None,
    include_open_signal: bool = True,
) -> html.Div:
    """Create a draggable, resizable desktop-style window."""
    if isinstance(title, str):
        title = html.Span(
            title,
            id=f"{module_id}-window-title",
            className="modal-title-text",
        )

    offset = (pool_index or 0) * 30
    data_attrs: dict[str, Any] = {}
    if open_button_id:
        data_attrs["data-open-button-id"] = open_button_id
    if pool_group:
        data_attrs["data-pool-group"] = pool_group
    if pool_index is not None:
        data_attrs["data-pool-index"] = str(pool_index)
    if max_windows is not None:
        data_attrs["data-max-windows"] = str(max_windows)

    open_signal = (
        [
            html.Button(
                id=f"{module_id}-window-open-signal",
                className="desktop-window-open-signal",
                n_clicks=0,
                style={"display": "none"},
            )
        ]
        if include_open_signal
        else []
    )

    return html.Div(
        id=f"{module_id}-window",
        className="desktop-window",
        **data_attrs,
        style={
            "display": "none",
            "left": f"{80 + offset}px",
            "top": f"{40 + offset}px",
            "width": width,
            "height": height,
        },
        children=[
            *open_signal,
            html.Div(
                className="desktop-window-titlebar",
                children=[
                    html.Div(
                        className="desktop-window-title",
                        children=[
                            html.Span(icon, className="modal-title-icon"),
                            title,
                        ],
                    ),
                    html.Div(
                        className="desktop-window-controls",
                        children=[
                            html.Button(
                                "_",
                                id=f"{module_id}-window-minimize",
                                className="desktop-window-control",
                                title="Minimer vindu",
                                n_clicks=0,
                            ),
                            html.Button(
                                children=[
                                    DashIconify(
                                        icon="feather:maximize-2",
                                        width=16,
                                        className="window-maximize-icon",
                                    ),
                                    DashIconify(
                                        icon="feather:minimize-2",
                                        width=16,
                                        className="window-restore-icon",
                                    ),
                                ],
                                id=f"{module_id}-window-maximize",
                                className="desktop-window-control",
                                title="Maksimer vindu",
                                n_clicks=0,
                            ),
                            html.Button(
                                "×",
                                id=f"{module_id}-window-close",
                                className="desktop-window-control",
                                title="Lukk vindu",
                                n_clicks=0,
                            ),
                        ],
                    ),
                ],
            ),
            html.Div(
                className="desktop-window-body dbc dbc-ag-grid",
                children=children,
            ),
            *[
                html.Div(
                    className=(f"desktop-window-resize-handle resize-{edge}"),
                    **{"data-resize-edge": edge},
                )
                for edge in ("n", "s", "e", "w", "ne", "nw", "se", "sw")
            ],
        ],
    )


def init_desktop_window(
    module: Any,
    desktop_window_enabled: bool = False,
    multi_window: bool = False,
    max_windows: int = 5,
) -> None:
    """Validate and initialize desktop window / window-pool attributes on a module."""
    if multi_window and not desktop_window_enabled:
        raise ValueError("Cannot set 'multi_window=True' when 'desktop_window=False'.")
    if max_windows < 1:
        raise ValueError(f"'max_windows' must be at least 1. Received: {max_windows}")

    module.desktop_window = desktop_window_enabled
    module.multi_window = multi_window
    module.max_windows = max_windows if multi_window else 1
    module.base_module_id = module.module_id
    module._pool_module_ids = [
        module.base_module_id,
        *(f"{module.base_module_id}-{i}" for i in range(1, module.max_windows)),
    ]


def register_desktop_window_callbacks(module: Any) -> None:
    """Register module callbacks across all window pool slots and pool limit alert."""
    for slot_id in module._pool_module_ids:
        module.module_id = slot_id
        module.module_callbacks()
    module.module_id = module.base_module_id

    if not module.multi_window:
        return

    for slot_id in module._pool_module_ids:

        def _register_lazy_slot(current_slot_id: str) -> None:
            @callback(
                Output(f"{current_slot_id}-lazy-body", "children"),
                Output(f"{current_slot_id}-lazy-extras", "children"),
                Input(f"{current_slot_id}-window-mount-signal", "n_clicks"),
                State(f"{current_slot_id}-lazy-body", "children"),
                prevent_initial_call=True,
            )
            def _mount_and_open_slot(
                mount_clicks: int | None,
                existing_body: Any,
            ) -> tuple[Any, Any]:
                if not mount_clicks or existing_body:
                    raise PreventUpdate
                prev_id = module.module_id
                module.module_id = current_slot_id
                try:
                    body = [
                        html.Button(
                            id=f"{current_slot_id}-window-open-signal",
                            className="desktop-window-open-signal",
                            n_clicks=1,
                            style={"display": "none"},
                        ),
                        module.layout(),
                    ]
                    extras = module.extra_desktop_windows()
                finally:
                    module.module_id = prev_id
                return body, extras

        _register_lazy_slot(slot_id)

    base_module_id = module.base_module_id
    max_windows = module.max_windows
    label = module.label

    @callback(
        Output("alert_store", "data", allow_duplicate=True),
        Input(f"{base_module_id}-pool-limit-signal", "n_clicks"),
        State("alert_store", "data"),
        prevent_initial_call=True,
    )
    def _pool_limit_alert(
        n_clicks: int | None,
        alert_store: list[dict[str, Any]] | None,
    ) -> list[dict[str, Any]]:
        if not n_clicks:
            raise PreventUpdate
        return [
            create_alert(
                f"Maks antall samtidige vinduer ({max_windows}) for {label} er oppnådd.",
                "warning",
                ephemeral=True,
            ),
            *(alert_store or []),
        ]


def build_desktop_tab_layout(module: Any, tab: Component) -> html.Div:
    """Wrap a tab layout when `desktop_window=True`."""
    if not getattr(module, "_tab_open_signal_registered", False):
        from ..setup.variableselector import VariableSelector

        var_inputs = [
            Input(opt.id, "value")
            for opt in VariableSelector._variableselectoroptions
        ]
        if var_inputs:
            signal_id = f"{module.module_id}-window-open-signal"

            @callback(
                Output(signal_id, "n_clicks"),
                *var_inputs,
                State(signal_id, "n_clicks"),
                prevent_initial_call=True,
            )
            def _sync_tab_on_var_change(*args: Any) -> int:
                current_clicks = args[-1] or 0
                return int(current_clicks) + 1

        module._tab_open_signal_registered = True

    return html.Div(
        children=[
            html.Button(
                id=f"{module.module_id}-window-open-signal",
                className="desktop-window-open-signal",
                n_clicks=1,
                style={"display": "none"},
            ),
            html.Span(
                module.label,
                id=f"{module.module_id}-window-title",
                style={"display": "none"},
            ),
            tab,
            *module.extra_desktop_windows(),
        ]
    )


def build_desktop_window_layout(module: Any) -> html.Div:
    """Build the single or pooled desktop-window layout and sidebar button for a module."""
    if module.multi_window:
        windows: list[Component] = []
        for idx, slot_id in enumerate(module._pool_module_ids):
            module.module_id = slot_id
            windows.append(
                desktop_window(
                    module_id=slot_id,
                    title=module.label,
                    icon=module.icon,
                    children=[
                        html.Button(
                            id=f"{slot_id}-window-mount-signal",
                            className="desktop-window-mount-signal",
                            n_clicks=0,
                            style={"display": "none"},
                        ),
                        dcc.Loading(
                            id=f"{slot_id}-window-loading",
                            type="default",
                            color="#00824D",
                            overlay_style={
                                "visibility": "visible",
                                "filter": "blur(2px)",
                            },
                            parent_style={
                                "display": "flex",
                                "flex": "1 1 auto",
                                "width": "100%",
                                "minHeight": 0,
                            },
                            children=[
                                html.Div(
                                    id=f"{slot_id}-lazy-body",
                                    style={
                                        "display": "flex",
                                        "flex": "1 1 auto",
                                        "width": "100%",
                                        "minHeight": 0,
                                    },
                                ),
                            ],
                        ),
                    ],
                    pool_group=module.base_module_id,
                    pool_index=idx,
                    max_windows=module.max_windows,
                    include_open_signal=False,
                )
            )
            windows.append(html.Div(id=f"{slot_id}-lazy-extras"))
        module.module_id = module.base_module_id
        layout = html.Div(
            children=[
                *windows,
                html.Button(
                    id=f"{module.base_module_id}-pool-limit-signal",
                    n_clicks=0,
                    style={"display": "none"},
                ),
                sidebar_button(
                    module.icon,
                    module.label,
                    f"sidebar-{module.base_module_id}-modal-button",
                ),
            ]
        )
        logger.debug(
            f"Generated {module.module_id} - {module.label} window pool layout"
        )
        return layout

    layout = html.Div(
        children=[
            desktop_window(
                module_id=module.module_id,
                title=module.label,
                icon=module.icon,
                children=module.layout(),
            ),
            *module.extra_desktop_windows(),
            sidebar_button(
                module.icon,
                module.label,
                f"sidebar-{module.module_id}-modal-button",
            ),
        ]
    )
    logger.debug(f"Generated {module.module_id} - {module.label} window layout")
    return layout
