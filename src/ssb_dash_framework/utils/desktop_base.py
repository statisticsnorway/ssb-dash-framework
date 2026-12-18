"""Contains the base class for modules using the desktop-window implementation."""

import logging

import dash_bootstrap_components as dbc
from dash import html
from dash.development.base_component import Component

from .base_classes import AsType
from .base_classes import ModuleBase
from .desktop_windows import build_desktop_tab_layout
from .desktop_windows import build_desktop_window_layout
from .desktop_windows import init_desktop_window
from .desktop_windows import register_desktop_window_callbacks

logger = logging.getLogger(__name__)


class DesktopBase(ModuleBase):
    """Base class defining the interface for modules using the desktop-window implementation.

    A desktop module is implemented either as a tab or as a draggable, resizable
    desktop window (or pool of desktop windows when `multi_window=True`). The
    implementation can be set with the `as_type` argument when the module is
    instantiated, or be inferred by `main_layout` from whether the module is passed
    in `tab_list` or in `window_list`.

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
        Subclasses must set `label`, and any other attribute needed by `layout`
        and `module_callbacks`, before calling `DesktopBase.__init__`. Ids used inside the
        module layout and its callbacks should be prefixed with `self.module_id` to keep
        them unique across modules and window pool instances.
    """

    desktop_window: bool
    multi_window: bool
    max_windows: int
    base_module_id: str
    _pool_module_ids: list[str]

    def __init__(
        self,
        as_type: AsType | None = None,
        window_scrollable: bool = True,
        desktop_window: bool = True,
        multi_window: bool = False,
        max_windows: int = 5,
    ) -> None:
        """Initialize the desktop module, create its layout and register its callbacks.

        Args:
            as_type: Whether the module is implemented as a "Tab" or as a "Window".
                If None, the implementation is inferred by `main_layout` based on whether
                the module is passed in `tab_list` or in `window_list`.
            window_scrollable: Whether the modal body is scrollable. Only used when implemented as a window.
            desktop_window: Whether to use the desktop-window implementation instead of
                the default Bootstrap modal. Defaults to True.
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
                f"Class {self.__class__.__name__} must set a 'label' attribute before calling DesktopBase.__init__."
            )
        if not hasattr(self, "icon"):
            self.icon = ""

        if not hasattr(self, "module_layout"):
            self.module_layout = self._internal_layout()

        register_desktop_window_callbacks(self)

        if as_type is not None:
            self.set_implementation(as_type)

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

    def _tab_layout(self) -> html.Div | dbc.Tab:
        """Generate the layout for the desktop module as a tab.

        Returns:
            The tab containing the module layout.
        """
        tab = super()._tab_layout()
        if self.desktop_window:
            return build_desktop_tab_layout(self, tab)
        return tab

    def _window_layout(self) -> html.Div:
        """Generate the layout for the module as a desktop window or modal window.

        Returns:
            The layout containing the desktop window(s) and the sidebar button toggling it.
        """
        if self.desktop_window:
            return build_desktop_window_layout(self)
        return super()._window_layout()
