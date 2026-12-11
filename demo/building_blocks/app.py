"""The finished app from the building blocks guide: docs/guides/building_blocks.md."""

import os
import sqlite3
import tempfile
from contextlib import closing
from pathlib import Path
from typing import Any

import dash_bootstrap_components as dbc
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
from dash import html

from ssb_dash_framework import AppConfig
from ssb_dash_framework import Canvas
from ssb_dash_framework import DataEditor
from ssb_dash_framework import DataEditorSidebarComment
from ssb_dash_framework import DataEditorSidebarEditingStatus
from ssb_dash_framework import DataViewCustom
from ssb_dash_framework import EditingTable
from ssb_dash_framework import EditorSettings
from ssb_dash_framework import FigureDisplay
from ssb_dash_framework import MultiModule
from ssb_dash_framework import StandardDataHandler
from ssb_dash_framework import build_app_from_config
from ssb_dash_framework import config_parser_yaml
from ssb_dash_framework import get_connection
from ssb_dash_framework import main_layout
from ssb_dash_framework import set_sqlite_connection
from ssb_dash_framework_testdata.altinn import build_db
from ssb_dash_framework_testdata.altinn import seed_altinn

# 1. Make test data: the 3 fixed units and 200 extra units. Only needed for this guide.
seed_altinn.generate(extra_units=200)
db_path = Path(tempfile.gettempdir()) / "ssb_dash_framework_building_blocks.sqlite"
db_path.unlink(missing_ok=True)
with closing(build_db.build_in_memory_db()) as memory:
    with closing(sqlite3.connect(db_path)) as file:
        memory.backup(file)

# 2. Connect to the data. In your own app, this is the only line you keep from 1 and 2.
set_sqlite_connection(str(db_path))

# 3. Read the app config. It sets up the app and the variable selector.
config_path = Path(__file__).parent / "base.yaml"
config = AppConfig(**config_parser_yaml(str(config_path)))
app, tab_list, window_list = build_app_from_config(config)

# 4. Read the data.
FORM = "RA-0187"
NUMBER_FIELDS = ["omsVirksomhetPerioden", "omsForrigePerPrefill", "antallAnsatte"]


def read_form_data(
    periode: str | None = None, ident: str | None = None
) -> pd.DataFrame:
    """The number fields from the active RA-0187 forms, with one row per form."""
    with get_connection() as conn:
        received = conn.table("skjemamottak")
        active = received.filter(received.skjema == FORM, received.aktiv)
        if periode:
            active = active.filter(active.iso_periode == periode)
        if ident:
            active = active.filter(active.ident == ident)

        data = conn.table("skjemadata")
        long = (
            data.filter(
                data.refnr.isin(active.refnr), data.feltnavn.isin(NUMBER_FIELDS)
            )
            .select("iso_periode", "ident", "refnr", "feltnavn", "verdi")
            .to_pandas()
        )

    wide = long.pivot(
        index=["iso_periode", "ident", "refnr"], columns="feltnavn", values="verdi"
    ).reset_index()
    wide.columns.name = None
    wide[NUMBER_FIELDS] = wide[NUMBER_FIELDS].apply(pd.to_numeric)
    return wide


# 5. The building blocks.


def turnover_and_employees(periode: str) -> go.Figure:
    """Scatter plot with turnover and number of employees for every unit."""
    data = read_form_data(periode=periode)
    return px.scatter(
        data,
        x="antallAnsatte",
        y="omsVirksomhetPerioden",
        hover_name="ident",
        custom_data=["ident"],
        title=f"Turnover and employees in {periode}",
    )


def turnover_over_time(ident: str, periode: str) -> go.Figure:
    """Line chart with the turnover of one unit, with a line at the selected period."""
    data = read_form_data(ident=ident).sort_values("iso_periode")
    figure = px.line(
        data,
        x="iso_periode",
        y="omsVirksomhetPerioden",
        markers=True,
        title=f"Turnover for {ident}",
    )
    figure.add_vline(x=periode, line_dash="dash")
    return figure


def form_table(periode: str) -> pd.DataFrame:
    """One row per unit, with the number fields as columns."""
    return read_form_data(periode=periode).drop(columns="iso_periode")


def save_edit(edit: dict[str, Any], periode: str) -> None:
    """Saves an edited cell to skjemadata."""
    field = edit["colId"]
    if field not in NUMBER_FIELDS:
        raise ValueError(f"The column {field} can not be edited.")
    with get_connection() as conn:
        with conn.begin() as cursor:
            cursor.execute(
                "UPDATE skjemadata SET verdi = ? WHERE refnr = ? AND feltnavn = ?",
                (str(edit["value"]), edit["data"]["refnr"], field),
            )


scatter = FigureDisplay(
    label="Turnover and employees",
    figure_func=turnover_and_employees,
    inputs=["periode"],
    output="ident",
    clickdata_func=lambda clickdata: clickdata["points"][0]["customdata"][0],
)

over_time = FigureDisplay(
    label="Turnover over time",
    figure_func=turnover_over_time,
    inputs=["ident"],
    states=["periode"],
)

table = EditingTable(
    label="Form data",
    inputs=["periode"],
    get_data_func=form_table,
    update_table_func=save_edit,
    output=["ident", "refnr"],
    number_format="d3.format(',.0f')(params.value).replace(/,/g, ' ')",
)

data_editor = DataEditor(
    settings=EditorSettings(
        starting_table="skjemadata",
        form_data_table="skjemadata",
        form_list=[FORM],
        period_col="iso_periode",
        ident_col="ident",
        refnr_col="refnr",
        form_name_col="skjema",
        field_name_col="feltsti",
        field_value_col="verdi",
    ),
    data_handler=StandardDataHandler(),
    sidebar=[DataEditorSidebarEditingStatus(), DataEditorSidebarComment()],
    dataview=[
        DataViewCustom(
            applies_to_forms=[FORM],
            layout=[
                {
                    "type": "microlayout",
                    "inputs": ["refnr", "periode"],
                    "layout": [
                        {
                            "type": "input",
                            "label": "Antall ansatte",
                            "variable": "/antallAnsatte",
                        },
                        {
                            "type": "input",
                            "label": "Omsetning forrige periode",
                            "variable": "/omsForrigePerPrefill",
                        },
                        {
                            "type": "input",
                            "label": "Omsetning i perioden (kr)",
                            "variable": "/omsVirksomhetPerioden",
                        },
                    ],
                }
            ],
        )
    ],
)

tab_list.append(
    Canvas(
        label="Overview",
        content=html.Div(
            [
                dbc.Row(
                    [
                        dbc.Col(scatter.module_layout),
                        dbc.Col(over_time.module_layout),
                    ],
                    style={"height": "45vh"},
                ),
                dbc.Row(
                    [
                        dbc.Col(table.module_layout),
                        dbc.Col(
                            data_editor.module_layout,
                            style={"height": "100%", "overflowY": "auto"},
                        ),
                    ],
                    style={"height": "45vh"},
                ),
            ]
        ),
    )
)


def turnover_distribution(periode: str) -> go.Figure:
    """Histogram with the turnover of all units."""
    data = read_form_data(periode=periode)
    return px.histogram(data, x="omsVirksomhetPerioden", title=f"Turnover in {periode}")


def employees_over_time(ident: str) -> go.Figure:
    """Line chart with the number of employees in one unit."""
    data = read_form_data(ident=ident).sort_values("iso_periode")
    return px.line(
        data,
        x="iso_periode",
        y="antallAnsatte",
        markers=True,
        title=f"Employees in {ident}",
    )


window_list.append(
    MultiModule(
        label="More figures",
        module_list=[
            FigureDisplay(
                label="Turnover distribution",
                figure_func=turnover_distribution,
                inputs=["periode"],
            ),
            FigureDisplay(
                label="Employees over time",
                figure_func=employees_over_time,
                inputs=["ident"],
            ),
        ],
    )
)


# 6. Build the layout. The DataEditor opens the form with the default refnr.
DEFAULT_PERIODE = "2026-06"
DEFAULT_IDENT = "12222222"
default_refnr = read_form_data(periode=DEFAULT_PERIODE, ident=DEFAULT_IDENT)[
    "refnr"
].iloc[0]

app.layout = main_layout(
    window_list=window_list,
    tab_list=tab_list,
    default_values={
        "periode": DEFAULT_PERIODE,
        "ident": DEFAULT_IDENT,
        "altinnskjema": FORM,
        "refnr": default_refnr,
    },
)

# 7. Start the app.
if __name__ == "__main__":
    app.run(
        debug=False,
        port=config.app_settings.port,
        jupyter_server_url=os.getenv("JUPYTERHUB_HTTP_REFERER", None),
        jupyter_mode="tab",
        threaded=False,
    )
