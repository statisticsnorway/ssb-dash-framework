import logging
import os
import zoneinfo
from collections.abc import Callable
from datetime import datetime
from typing import Any

import dash_ag_grid as dag
import pandas as pd
from dash import callback
from dash import html
from dash.dependencies import Input
from dash.dependencies import Output
from dash.exceptions import PreventUpdate
from pydantic import BaseModel
from pydantic import ConfigDict

from ...setup.variableselector import VariableSelector
from ...utils import ModuleBase
from ...utils.alert_handler import AlertHandler

logger = logging.getLogger(__name__)


class EditingTableConfig(BaseModel):
    """Validation model for the arguments of EditingTable."""

    label: str
    inputs: list[str]
    states: list[str]
    get_data_func: Callable[..., Any]
    update_table_func: Callable[..., Any] | None = None
    output: str | list[str] | None = None
    output_varselector_name: str | list[str] | None = None
    number_format: str | None = None

    model_config = ConfigDict(arbitrary_types_allowed=True, extra="allow")


class EditingTable(ModuleBase):
    """A reusable and flexible Dash component for editing tabular data.

    This component renders a Dash AgGrid table where the data is retrieved using a get_data function that takes *inputs and *states as *args.
    Optionally it can output clicked column values to the variable selector or update data using the dash ag grid attribute 'CellValueChanged'
    """

    def __init__(
        self,
        label: str,
        inputs: list[str],
        states: list[str] | None = None,
        get_data_func: Callable[..., Any] | None = None,
        update_table_func: Callable[..., Any] | None = None,
        output: str | list[str] | None = None,
        output_varselector_name: str | list[str] | None = None,
        number_format: str | None = None,
        **kwargs: Any,
    ) -> None:
        """Initialize the EditingTable component.

        Args:
            label: The label for the tab or component, used for display purposes.
            inputs: A list of input variable names that will trigger callbacks.
            states: A list of state variable names used that will not trigger callbacks, but can be provided as args. Defaults to no states.
            get_data_func: Required. A function that returns a pandas dataframe.
            update_table_func: A function for updating data based on edits in the AgGrid.
                Note, the update_table_func is provided with the dict from cellValueChanged[0] from the Dash AgGrid in addition the inputs and states values.
            output: Identifier for the table, used for callbacks. Defaults to None.
            output_varselector_name: Identifier for the variable selector. If list, make sure it is in the same order as output. Defaults to None.
                If `output` is provided but `output_varselector_name` is not, it will default to the value of `output`.
            number_format: A JavaScript expression used as the AgGrid valueFormatter for numeric columns, with the cell value available as `params.value`. Defaults to None.
                If None, it will default to "d3.format(',.1f')(params.value).replace(/,/g, ' ')".
            **kwargs: Additional keyword arguments for the Dash AgGrid component.
                `as_type` and `window_scrollable` are passed on to `ModuleBase` instead.

        Raises:
            TypeError: If `get_data_func` is not provided.
        """
        if get_data_func is None:
            raise TypeError("EditingTable requires a 'get_data_func'.")
        module_kwargs = {
            key: kwargs.pop(key)
            for key in ("as_type", "window_scrollable")
            if key in kwargs
        }
        self.kwargs = kwargs

        self.icon = "📒"
        self.label = label
        self.output = output
        self.output_varselector_name = output_varselector_name or output
        self.user = os.getenv("DAPLA_USER")

        if number_format is None:
            self.number_format = "d3.format(',.1f')(params.value).replace(/,/g, ' ')"
        else:
            self.number_format = number_format

        self.inputs = inputs
        self.states = states if states is not None else []
        self.get_data = get_data_func
        self.update_table_func = update_table_func

        self._is_valid()
        self.tz = zoneinfo.ZoneInfo("Europe/Oslo")

        super().__init__(**module_kwargs)

    def _is_valid(self) -> None:
        """Validate the component's configuration."""
        if not isinstance(self.label, str):
            raise TypeError(f"label {self.label} is not a string")
        if self.output is not None and self.output_varselector_name is not None:
            if isinstance(self.output, str) and not isinstance(
                self.output_varselector_name, str
            ):
                raise TypeError("output_varselector_name type mismatch")
            elif isinstance(self.output, list) and isinstance(
                self.output_varselector_name, list
            ):
                if len(self.output) != len(self.output_varselector_name):
                    raise ValueError(
                        "output and output_varselector_name length mismatch"
                    )

    def _create_layout(self) -> html.Div:
        """Build the component layout.

        Layout includes:
        - Dash AgGrid with editable columns.
        - `dcc.Store` for pending edits.
        - `dcc.Store` for current table data.
        - optionally a modal dialog with:
            - Edit details preview.
            - Textarea for entering reason.
            - Cancel/Confirm buttons.

        Returns:
            html.Div: The container for the component.
        """
        children = [
            dag.AgGrid(
                defaultColDef=self.kwargs.get("defaultColDef", {"editable": True}),
                id=f"{self.module_number}-tabelleditering-table1",
                className="ag-theme-alpine header-style-on-filter editingtable-aggrid-style",
                **{k: v for k, v in self.kwargs.items() if k != "defaultColDef"},
            ),
        ]
        return html.Div(className="editingtable", children=children)

    def layout(self) -> html.Div:
        """Returns the layout for the EditingTable module.

        Because this module can be used as a a component in other modules, it needs to have a layout method that is not abstract.
        For implementations as tab or window, this method should still be overridden.

        Returns:
            html.Div: A Dash HTML Div component representing the layout of the module to be displayed directly.
        """
        return self._create_layout()

    def module_callbacks(self) -> None:
        """Register Dash callbacks for the component.

        Defines callback chains for:
        - Loading data into AgGrid (`load_to_table`).
        - Capturing edits and opening the modal (`capture_edit`).
        - Confirming edits (logging + updating table data) (`confirm_edit`).
        - Cancelling edits (reverting table to saved state) (`cancel_edit`).
        """
        dynamic_states = []
        for _input in self.inputs:
            dynamic_states.append(VariableSelector.get_input(_input))
        for _state in self.states:
            dynamic_states.append(VariableSelector.get_state(_state))

        @callback(  # type: ignore[misc]
            Output(f"{self.module_number}-tabelleditering-table1", "rowData"),
            Output(f"{self.module_number}-tabelleditering-table1", "columnDefs"),
            *dynamic_states,
        )
        def load_to_table(
            *dynamic_states: Any,
        ) -> tuple[list[dict[str, Any]], list[dict[str, str | bool]]]:
            """Loads data to the AgGrid table using supplied get_data_func function.

            Raises exception when it fails.
            """
            try:
                df = self.get_data(*dynamic_states)
                columns = [
                    {
                        "headerName": col,
                        "field": col,
                        "hide": col == "row_id",
                        "editable": col != "uuid",
                        "valueFormatter": (
                            {"function": self.number_format}
                            if pd.api.types.is_numeric_dtype(df[col])
                            else None
                        ),
                    }
                    for col in df.columns
                ]
                row_data = df.to_dict("records")
                return row_data, columns
            except Exception as e:
                logger.error("Error loading data", exc_info=True)
                raise e

        if self.output and self.output_varselector_name:
            logger.debug(
                "Adding callback for returning clicked output to variable selector"
            )
            if isinstance(self.output, str) and isinstance(
                self.output_varselector_name, str
            ):
                output_objects = [
                    VariableSelector.get_output_object(
                        variable=self.output_varselector_name
                    )
                ]
                output_columns = [self.output]
            elif isinstance(self.output, list) and isinstance(
                self.output_varselector_name, list
            ):
                output_objects = [
                    VariableSelector.get_output_object(variable=var)
                    for var in self.output_varselector_name
                ]
                output_columns = self.output
            else:
                logger.error(
                    f"output {self.output} is not a string or list, is type {type(self.output)}"
                )
                raise TypeError(
                    f"output {self.output} is not a string or list, is type {type(self.output)}"
                )
            logger.debug(f"Output object: {output_objects}")

            def make_table_to_varselector_connection(
                output: Output, column: str, output_varselector_name: str
            ) -> None:
                @callback(  # type: ignore[misc]
                    output,
                    Input(
                        f"{self.module_number}-tabelleditering-table1", "cellClicked"
                    ),
                    prevent_initial_call=True,
                )
                def table_to_main_table(clickdata: dict[str, Any]) -> str:
                    logger.debug(
                        f"Args:\n"
                        f"clickdata: {clickdata}\n"
                        f"column: {column}\n"
                        f"output_varselector_name: {output_varselector_name}"
                    )
                    if not clickdata:
                        logger.debug("Raised PreventUpdate")
                        raise PreventUpdate
                    if clickdata["colId"] != column:
                        logger.debug("Raised PreventUpdate")
                        raise PreventUpdate
                    output = clickdata["value"]
                    if output is None or output == "" or isinstance(output, bool):
                        logger.debug(
                            f"{output} can not be transferred, is type {type(output)}"
                        )
                        logger.debug("Raised PreventUpdate")
                        raise PreventUpdate
                    if not isinstance(output, str):
                        output = str(output)
                    logger.debug(f"Transfering {output} to {output_varselector_name}")
                    return output

            for i in range(len(output_objects)):
                make_table_to_varselector_connection(
                    output_objects[i],
                    output_columns[i],
                    (
                        self.output_varselector_name[i]
                        if isinstance(self.output_varselector_name, list)
                        else self.output_varselector_name
                    ),
                )

        logger.debug("Adding functionality for immediate edits.")

        @callback(  # type: ignore[misc]
            Input(f"{self.module_number}-tabelleditering-table1", "cellValueChanged"),
            *dynamic_states,
            prevent_initial_call=True,
        )
        def make_edit(
            edited: list[dict[str, Any]],
            *dynamic_states: Any,
        ) -> None:
            logger.debug(f"Args:\nedited: {edited}\ndynamic_states: {dynamic_states}")
            if not edited:
                raise PreventUpdate
            edit = edited[0]

            aware_timestamp = datetime.now(self.tz)  # timezone-aware
            naive_timestamp = aware_timestamp.replace(tzinfo=None)  # drop tzinfo
            edit["timestamp"] = naive_timestamp

            if self.update_table_func:
                variable = edit["colId"]
                old_value = edit["oldValue"]
                new_value = edit["value"]
                logger.info("Running update_table_func")
                try:
                    self.update_table_func(edit, *dynamic_states)
                    AlertHandler.success(
                        f"{variable} oppdatert fra {old_value} til {new_value}",
                        ephemeral=True,
                    )

                except Exception:
                    logger.error("Error updating table", exc_info=True)
                    AlertHandler.error(
                        f"Oppdatering av {variable} fra {old_value} til {new_value} feilet!"
                    )

            logger.debug("Finished update")
