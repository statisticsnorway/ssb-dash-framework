"""Contains the common base class defining the interface shared by all modules."""

import logging
from abc import abstractmethod
from itertools import count
from typing import Any
from typing import Literal
from typing import Self

import dash_bootstrap_components as dbc
from dash import callback
from dash import html
from dash.dependencies import Input
from dash.dependencies import Output
from dash.dependencies import State
from dash.development.base_component import Component
from dash.exceptions import PreventUpdate
from dash_iconify import DashIconify

from ..config.models import YamlLoadable
from .desktop_windows import build_desktop_tab_layout
from .desktop_windows import build_desktop_window_layout
from .desktop_windows import init_desktop_window
from .desktop_windows import register_desktop_window_callbacks
from .functions import sidebar_button

logger = logging.getLogger(__name__)

AsType = Literal["Tab", "Window"]


class ModuleBase(YamlLoadable):
    """Base class defining the interface all modules in the framework must implement.

    A module is implemented either as a tab or as a window (modal). The implementation
    can be set with the `as_type` argument when the module is instantiated, or be
    inferred by `main_layout` from whether the module is passed in `tab_list` or in
    `window_list`. `layout` returns the layout matching the chosen implementation.

    Attributes:
        label: The label shown in the tab or on the sidebar button of the window.
        module_name: The name of the module, defaults to the class name.
        module_number: The value of the class-wide instance counter at the time the module was instantiated.
        module_id: Unique id for the module, combining `module_name` and `module_number`.
        module_layout: The layout of the module itself, without tab/window wrapping.
        implemented_as: Either "Tab", "Window" or None if it has not been decided yet.
        icon: Optional icon shown next to the label.
        desktop_window: Whether the module uses the desktop-window implementation.
        multi_window: Whether a pool of desktop windows is enabled for the module.
        max_windows: Maximum number of simultaneous windows in the pool.
        base_module_id: The initial `module_id` before any pool suffix is applied.

    Note:
        Subclasses must set `label`, and any other attribute needed by `_create_layout`
        and `module_callbacks`, before calling `ModuleBase.__init__`. Ids used inside the
        module layout and its callbacks should be prefixed with `self.module_id` to keep
        them unique across modules.
    """

    _counter: count = count(start=0)

    label: str
    module_name: str
    module_number: int
    module_id: str
    module_layout: html.Div | dbc.Tab
    implemented_as: AsType | None
    icon: str | Component
    desktop_window: bool
    multi_window: bool
    max_windows: int
    base_module_id: str
    _pool_module_ids: list[str]

    def __new__(cls, *args: Any, **kwargs: Any) -> Self:
        """Create a new instance of the module and assign it a unique module_id.

        Note: This happens before the `__init__` method is called so that these attributes are available in the `__init__` method and any other instance methods.
        """
        self = super().__new__(cls)
        self.module_name = cls.__dict__.get("module_name", cls.__name__)
        self.module_number = next(ModuleBase._counter)
        self.module_id = f"{self.module_name}-{self.module_number}"
        return self

    def __init__(
        self,
        as_type: AsType | None = None,
        window_scrollable: bool = True,
        desktop_window: bool = False,
        multi_window: bool = False,
        max_windows: int = 5,
    ) -> None:
        """Initialize the module, create its layout and register its callbacks.

        Args:
            as_type: Whether the module is implemented as a "Tab" or as a "Window".
                If None, the implementation is inferred by `main_layout` based on whether
                the module is passed in `tab_list` or in `window_list`.
            window_scrollable: Whether the modal body is scrollable. Only used when implemented as a window.
            desktop_window: Whether to use the desktop-window implementation instead of
                the default Bootstrap modal. Only applies when as_type is "Window".
            multi_window: Whether to create a pool of desktop windows so multiple instances
                of the module can be opened simultaneously from the sidebar button.
                Requires `desktop_window=True`.
            max_windows: Maximum number of simultaneous windows in the pool when `multi_window=True`.
                Defaults to 5.

        Raises:
            AttributeError: If `label` is not set before calling this method.
        """
        self.implemented_as = None
        self.window_scrollable = window_scrollable
        self.desktop_window = desktop_window
        init_desktop_window(
            self,
            desktop_window_enabled=desktop_window,
            multi_window=multi_window,
            max_windows=max_windows,
        )

        if not hasattr(self, "label"):
            raise AttributeError(
                f"Class {self.__class__.__name__} must set a 'label' attribute before calling ModuleBase.__init__."
            )
        if not hasattr(self, "icon"):
            self.icon = ""

        if not hasattr(self, "module_layout"):
            self.module_layout = self._internal_layout()

        register_desktop_window_callbacks(self)

        if as_type is not None:
            self.set_implementation(as_type)

    def _is_valid(self) -> None:
        """Check if the module has all required attributes set.

        Raises:
            AttributeError: If any required attribute is missing.
            TypeError: If `label` is not a string.
        """
        if not hasattr(self, "label"):
            raise AttributeError(
                f"Class {self.__class__.__name__} must set a 'label' attribute."
            )
        if not isinstance(self.label, str):
            raise TypeError(
                f"Class {self.__class__.__name__} attribute 'label' must be a string. Received: {self.label}"
            )
        if not hasattr(self, "icon"):
            self.icon = ""

    def set_implementation(self, as_type: AsType) -> None:
        """Decide whether the module is implemented as a tab or as a window.

        Called by `main_layout` for modules that were instantiated without `as_type`.

        Args:
            as_type: Whether the module is implemented as a "Tab" or as a "Window".

        Raises:
            ValueError: If `as_type` is not "Tab" or "Window", or if the module is already implemented as the other type.
        """
        if as_type not in ("Tab", "Window"):
            raise ValueError(
                f"'as_type' must be either 'Tab' or 'Window'. Received: '{as_type}'"
            )
        if self.implemented_as == as_type:
            return
        if self.implemented_as is not None:
            raise ValueError(
                f"{self.module_id} is already implemented as '{self.implemented_as}' and cannot also be implemented as '{as_type}'."
            )
        self.module_layout = self.layout()
        self.implemented_as = as_type
        if as_type == "Window" and not self.desktop_window:
            self._window_callbacks()
        logger.debug(f"Implementing {self.module_id} as {as_type}.")

    def extra_desktop_windows(self) -> list[Component]:
        """Return additional desktop windows rendered alongside the main window."""
        return []

    @abstractmethod
    def layout(self) -> html.Div:
        """Create the layout of the module itself, without tab/window wrapping."""
        ...

    @abstractmethod
    def module_callbacks(self) -> None:
        """Define the callbacks belonging to the module itself."""
        ...

    def _internal_layout(self) -> dbc.Tab | html.Div:
        """Generate the layout for the module in the chosen implementation.

        Returns:
            A `dbc.Tab` if implemented as a tab, a `html.Div` containing the modal and its
            sidebar button if implemented as a window, or the module layout itself if the
            module is used as a building block inside another module.
        """
        if self.implemented_as == "Tab":
            logger.debug(f"Generating tab layout for {self.module_id}.")
            return self._tab_layout()
        if self.implemented_as == "Window":
            logger.debug(f"Generating window layout for {self.module_id}.")
            return self._window_layout()
        logger.debug(f"Generating default layout for {self.module_id}.")
        return self.layout()

    def _tab_layout(self) -> html.Div | dbc.Tab:
        """Generate the layout for the module as a tab.

        Returns:
            The tab containing the module layout.
        """
        if self.icon:
            # dcc.Tabs requires every item in a list label to be a component, not a str.
            label_content: list[Component] | str = (
                f"{self.icon} {self.label}"
                if isinstance(self.icon, str)
                else [self.icon, html.Span(self.label, className="ms-2")]
            )
        else:
            label_content = self.label
        tab = dbc.Tab(
            html.Div(
                className="tab-implementation",
                children=self.layout(),
            ),
            label=label_content,
        )
        if self.desktop_window:
            layout = build_desktop_tab_layout(self, tab)
        else:
            layout = tab
        logger.debug(f"Generated {self.module_id} - {self.label} tab layout")
        return layout

    def _window_layout(self) -> html.Div:
        """Generate the layout for the module as a modal window.

        Returns:
            The layout containing the modal and the sidebar button toggling it.
        """
        if self.desktop_window:
            return build_desktop_window_layout(self)

        layout = html.Div(
            children=[
                dbc.Modal(
                    [
                        dbc.ModalHeader(
                            dbc.Row(
                                [
                                    dbc.Col(
                                        [
                                            html.Span(
                                                self.icon,
                                                className="modal-title-icon",
                                            ),
                                            html.Span(
                                                self.label,
                                                className="modal-title-text",
                                            ),
                                        ],
                                        className="window-implementation-modal-title",
                                    ),
                                    dbc.Col(
                                        dbc.Button(
                                            DashIconify(
                                                icon="feather:maximize-2",
                                                width=18,
                                            ),
                                            id=f"{self.module_id}-modal-fullscreen",
                                            className="ssb-modal-icon-button",
                                            title="Maksimer vindu",
                                        ),
                                        width="auto",
                                        className="ms-auto",
                                    ),
                                ],
                                align="center",
                                className="w-100 flex-nowrap",
                            ),
                            close_button=True,
                        ),
                        dbc.ModalBody(
                            html.Div(
                                className="window-implementation-modal-body dbc dbc-ag-grid",
                                children=self.layout(),
                            )
                        ),
                    ],
                    id=f"{self.module_id}-modal",
                    className="ssb-modal",
                    size="xl",
                    fullscreen="xxl-down",
                    scrollable=self.window_scrollable,
                ),
                sidebar_button(
                    self.icon,
                    self.label,
                    f"sidebar-{self.module_id}-modal-button",
                ),
            ]
        )
        logger.debug(f"Generated {self.module_id} - {self.label} window layout")
        return layout

    def _window_callbacks(self) -> None:
        """Define the callbacks needed to open, close and resize the modal window."""

        @callback(  # type: ignore[misc]
            Output(f"{self.module_id}-modal", "is_open"),
            Input(f"sidebar-{self.module_id}-modal-button", "n_clicks"),
            State(f"{self.module_id}-modal", "is_open"),
        )
        def _modal_toggle(n: int, is_open: bool) -> bool:
            """Toggle the state of the modal window.

            Args:
                n: Number of clicks on the toggle button.
                is_open: Current state of the modal (open/closed).

            Returns:
                The new state of the modal (open/closed).
            """
            logger.info("Toggle modal")
            if n:
                return not is_open
            return is_open

        @callback(  # type: ignore[misc]
            Output(f"{self.module_id}-modal", "fullscreen"),
            Output(f"{self.module_id}-modal-fullscreen", "children"),
            Output(f"{self.module_id}-modal-fullscreen", "title"),
            Input(f"{self.module_id}-modal-fullscreen", "n_clicks"),
            State(f"{self.module_id}-modal", "fullscreen"),
        )
        def _toggle_fullscreen_modal(
            n_clicks: int,
            fullscreen_state: str | bool,
        ) -> tuple[str | bool, DashIconify, str]:
            """Toggle the modal between fullscreen and its default size.

            Args:
                n_clicks: Number of clicks on the fullscreen button.
                fullscreen_state: Current fullscreen state of the modal.

            Returns:
                The new fullscreen state, the icon and the title of the button.

            Raises:
                PreventUpdate: If the button has not been clicked.
            """
            if not n_clicks:
                raise PreventUpdate

            if fullscreen_state is True:
                return (
                    "xxl-down",
                    DashIconify(icon="feather:maximize-2", width=18),
                    "Maksimer vindu",
                )

            return (
                True,
                DashIconify(icon="feather:minimize-2", width=18),
                "Minimer vindu",
            )
