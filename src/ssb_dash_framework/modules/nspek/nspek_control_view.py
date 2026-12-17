import logging
from typing import Any

import dash_ag_grid as dag
import dash_bootstrap_components as dbc

# import ibis
from dash import callback
from dash import callback_context as ctx
from dash import dcc
from dash import html
from dash.dependencies import Input
from dash.dependencies import Output
from dash.dependencies import State
from dash.exceptions import PreventUpdate
from dash_iconify import DashIconify

from ssb_dash_framework import ControlFrameworkBase

# from eimerdb import EimerDBInstance
from ...setup.variableselector import VariableSelector
from ...utils import DesktopBase
from ...utils.alert_handler import create_alert

logger = logging.getLogger(__name__)

default_col_def = {
    "filter": True,
    "resizable": True,
    "sortable": True,
    # "floatingFilter": True,
    "editable": False,
}


class NspekControlView(DesktopBase):
    """Nspek variant av ControlView - tett på original implementasjon,
    men med control_class og uten hard dependency på altinnskjema.
    """

    def __init__(
        self,
        time_units: list[str],
        control_class: type[ControlFrameworkBase],
        outputs: list[str] | None = None,
    ) -> None:

        logger.warning(
            f"{self.__class__.__name__} is under development and may change in future releases."
        )

        if outputs is None:
            outputs = ["ident", "foretak", "aar"]

        self.icon = DashIconify(icon="feather:activity", width=24)
        self.label = "NSPEK Kontroll"

        self.control_class = control_class
        self.outputs = outputs
        # self._is_valid()
        self.variableselector = VariableSelector(
            selected_inputs=time_units,
            selected_states=[],
        )
        self.time_units = [
            self.variableselector.get_option(x).id.removeprefix("var-")
            for x in time_units
        ]
        super().__init__(desktop_window=True)

    def layout(self) -> html.Div:
        """Generates the layout for the ControlView module.

        Returns:
            layout: A Div element containing two tables, kontroller and kontrollutslag.
        """
        return html.Div(
            style={
                "width": "100%",
                "minWidth": "0",
                # "maxWidth": "1600px",
            },
            children=[
                dbc.Row(
                    [
                        dbc.Col(
                            dbc.Button(
                                "Oppdater visning",
                                id=f"{self.module_id}-kontroll-refresh",
                                className="ssb-btn primary-btn",
                            ),
                            width="auto",
                        ),
                        dbc.Col(
                            dbc.Button(
                                "Kjør kontroller (kan ta tid)",
                                id=f"{self.module_id}-kontroll-run-button",
                                className="ssb-btn primary-btn",
                            ),
                            width="auto",
                            style={"display": "none"},
                        ),
                    ],
                    className="g-2 mb-2",
                ),
                dbc.Row(
                    dcc.Loading(
                        id=f"{self.module_id}-kontroller-loading",
                        type="default",
                        color="#00824D",
                        overlay_style={
                            "visibility": "visible",
                            "filter": "blur(2px)",
                        },
                        children=[
                            dbc.Col(
                                dag.AgGrid(
                                    id=f"{self.module_id}-kontroller",
                                    defaultColDef=default_col_def,
                                    className="ag-theme-alpine ag-theme-ssb mb-2 header-style-on-filter",
                                    dashGridOptions={
                                        "rowSelection": "single",
                                        "rowHeight": 30,
                                        "loading": False,
                                    },
                                    style={"height": "290px"},
                                ),
                                style={"flexShrink": 0},
                                width=12,
                            ),
                        ],
                    ),
                ),
                html.Hr(),
                dbc.Row(
                    dcc.Loading(
                        id=f"{self.module_id}-kontrollutslag-loading",
                        type="default",
                        color="#00824D",
                        overlay_style={
                            "visibility": "visible",
                            "filter": "blur(2px)",
                        },
                        children=[
                            dbc.Col(
                                dag.AgGrid(
                                    id=f"{self.module_id}-kontrollutslag",
                                    defaultColDef=default_col_def,
                                    className="ag-theme-alpine ag-theme-ssb mb-2 header-style-on-filter",
                                    dashGridOptions={
                                        "pagination": True,
                                        "rowSelection": "single",
                                        "rowHeight": 30,
                                        "loading": False,
                                    },
                                    style={"height": "700px"},
                                ),
                                width=12,
                            ),
                        ],
                    ),
                ),
            ],
        )

    def _create_column_defs(self, df, hide_control_fields=False):
        wide = {
            "skildring": 4,
            "navn": 2,
        }

        fixed = {
            "aar": 100,
            "ident": 140,
            "tema": 100,
            "sist_kjoert": 140,
            "aktiv": 100,
            "utslag": 80,
            "verdi": 200,
            "kontrollid": 220,
            "org_form": 120,
            "sn2025_1": 120,
            "sektor_2014": 120,
        }

        centered = {
            "utslag",
        }

        hidden = {
            "foretak",
            "utslag",
            "sekvensnummer",
            "sn07_1",
            "undersektor_2014",
        }

        if hide_control_fields:
            hidden.update({"aar", "kontrollid"})

        headers = {
            "aar": "År",
            "tema": "Tema",
            "kontrollid": "Kontroll",
            "skildring": "Beskrivelse",
            "sist_kjoert": "Sist kjørt",
            "sekvensnummer": "Sekvens",
            "ident": "Orgnr",
            "navn": "Navn",
            "utslag": "Utslag",
            "aktiv": "Aktiv",
            "verdi": "Avvik",
            "org_form": "Orgform",
            "sn2025_1": "SN2025",
            "sn07_1": "SN2007",
            "sektor_2014": "Sektor",
            "undersektor_2014": "Undersektor",
        }

        columns = []

        for col in df.columns:
            col_def = {
                "headerName": headers.get(col, col),
                "field": col,
                "hide": col in hidden,
            }

            if col in fixed:
                col_def["width"] = fixed[col]
            else:
                col_def["flex"] = wide.get(col, 1)
                col_def["minWidth"] = 100

            if col in centered:
                col_def["cellStyle"] = {"textAlign": "center"}
                col_def["headerClass"] = "ag-center-header"

            if col == "verdi":
                col_def["type"] = "numericColumn"
                col_def["cellStyle"] = {"textAlign": "right"}
                col_def["valueFormatter"] = {
                    "function": "params.value == null ? '' : d3.format(',.0f')(params.value).replace(/,/g, ' ')"
                }

            if col == "aktiv":
                col_def["cellDataType"] = "boolean"

            columns.append(col_def)

            visible_columns = [
                col for col in columns if not col.get("hide", False)
            ]

            if visible_columns:
                visible_columns[0]["checkboxSelection"] = True
                visible_columns[0]["headerCheckboxSelection"] = True

        return columns

    def module_callbacks(self) -> None:

        @callback(
            Output("alert_store", "data", allow_duplicate=True),
            Input(f"{self.module_id}-kontroll-run-button", "n_clicks"),
            State("alert_store", "data"),
            prevent_initial_call=True,
        )
        def alert_user_of_controls(
            click: int | None, alert_store: list[dict[str, Any]]
        ) -> list[dict[str, Any]]:
            return [
                create_alert(
                    "Kjører kontroller, dette kan ta litt tid, du får beskjed når den er ferdig. Ikke klikk på knappen igjen.",
                    "info",
                    ephemeral=True,
                ),
                *alert_store,
            ]

        @callback(
            Output(f"{self.module_id}-kontroller", "rowData"),
            Output(f"{self.module_id}-kontroller", "columnDefs"),
            Output(f"{self.module_id}-kontroller", "selectedRows"),
            Output("alert_store", "data", allow_duplicate=True),
            Input(f"{self.module_id}-kontroll-refresh", "n_clicks"),
            Input(f"{self.module_id}-kontroll-run-button", "n_clicks"),
            State(f"{self.module_id}-kontroller", "selectedRows"),
            State("alert_store", "data"),
            *self.variableselector.get_state(self.time_units),
            prevent_initial_call="initial_duplicate",
        )
        def get_kontroller_overview(refresh, run, selected_rows, store, *args):

            control_class = self.control_class

            subset = dict(zip(self.time_units, args, strict=False))
            subset["aar"] = int(subset["aar"])

            instance = control_class(
                time_units=self.time_units,
                applies_to_subset=subset,
            )

            if ctx.triggered_id == f"{self.module_id}-kontroll-run-button":
                if hasattr(instance, "run_all_controls"):
                    instance.run_all_controls()

            df = instance.get_current_kontroller()

            if df is None or df.empty:
                return [], [], [], store

            columns = self._create_column_defs(df)

            if selected_rows:
                selected = selected_rows
            else:
                selected = [df.iloc[0].to_dict()]

            return (
                df.to_dict("records"),
                columns,
                selected,
                [create_alert("Oppdatert", "info", ephemeral=True), *store],
            )

        @callback(
            Output(f"{self.module_id}-kontrollutslag", "rowData"),
            Output(f"{self.module_id}-kontrollutslag", "columnDefs"),
            Output(f"{self.module_id}-kontrollutslag", "filterModel"),
            self.variableselector.get_output_object("tema"),
            Input(f"{self.module_id}-kontroller", "selectedRows"),
            State(f"{self.module_id}-kontrollutslag", "filterModel"),
            prevent_initial_call=True,
        )
        def get_kontrollutslag(selected, current_filter_model):
            if not selected:
                raise PreventUpdate

            control_class = self.control_class

            aar = int(selected[0]["aar"])
            kontrollid = selected[0]["kontrollid"]
            tema = str(selected[0]["tema"])

            instance = control_class(
                time_units=self.time_units,
                applies_to_subset={"aar": aar},
            )

            df = instance.get_current_kontrollutslag(
                aar=aar,
                specific_control=kontrollid,
            )

            if df is None or df.empty:
                return [], [], {}, tema

            df["foretak"] = df["ident"]

            if "aktiv" in df.columns:
                df["aktiv"] = df["aktiv"].astype(bool)

            columns = self._create_column_defs(df, hide_control_fields=True)

            if not current_filter_model:
                filter_model = {
                    "aktiv": {
                        "filterType": "boolean",
                        "type": "true",
                    }
                }
            else:
                filter_model = current_filter_model

            return (
                df.to_dict("records"),
                columns,
                filter_model,
                tema,
            )

        @callback(
            *[
                self.variableselector.get_output_object(output)
                for output in self.outputs
            ],
            Input(f"{self.module_id}-kontrollutslag", "selectedRows"),
            prevent_initial_call="initial_duplicate",
        )
        def output_to_varselector(
            selected_row: list[dict[Any, Any]],
        ) -> Any | tuple[Any]:
            logger.debug(f"Selected row:\n{selected_row}")
            if selected_row is None or not selected_row:
                logger.debug("Raising PreventUpdate due to selected_row being None")
                raise PreventUpdate
            if len(selected_row) > 1:
                raise ValueError(
                    "Too many rows selected, logic won't work with more than one row."
                )
            if len(self.outputs) == 1:
                return str(selected_row[0][self.outputs[0]])

            elif len(self.outputs) > 1:
                return tuple(str(selected_row[0][output]) for output in self.outputs)
            else:
                raise ValueError(
                    f"Something is wrong with 'self.outputs'. Should be a list with at least one string inside of it. Is currently: {self.outputs}"
                )
