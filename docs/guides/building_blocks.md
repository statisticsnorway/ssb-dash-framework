# Show your own figures and tables with building blocks

**Building blocks** are modules that show your own figures and tables, or put other
modules together. You write a Python function that makes the figure or reads the table.
The building block calls your function, and connects it to the **variable selector**.

Because building blocks need Python functions, you add them in the **app file**
(`app.py`), not in the **app config** (`base.yaml`). See
[How YAML and Python fit together](getting_started.md#how-yaml-and-python-fit-together).

| Building block | What it does |
| --- | --- |
| `FigureDisplay` | Shows a Plotly figure that your function makes. |
| `EditingTable` | Shows a table that your function reads. You can edit the cells, and your own function saves the change. |
| `Canvas` | Shows several modules together in one tab or window. |
| `MultiModule` | Shows one of several modules at a time, with a dropdown to switch between them. |
| `MapDisplay` | Shows a map of municipalities or counties. Only works on Dapla. |

Do these guides first:

- [Getting started: build your first app](getting_started.md)
- [Connect to your data](connecting_to_data.md)

You will learn:

- how a building block calls your function, and in which order it gets the values
- the difference between `inputs` and `states`
- how a figure writes to the variable selector with `output` and `clickdata_func`
- how to show, edit and save a table with an `EditingTable`
- how to put building blocks together with `Canvas` and `MultiModule`
- how to put any module, like the DataEditor, in a Canvas with `module_layout`

## Before you start

This guide uses test data from the repository. Clone the repository and install it:

```console
git clone https://github.com/statisticsnorway/ssb-dash-framework.git
cd ssb-dash-framework
uv sync
```

Make a folder for your app inside the repository folder, for example `my_app`. Run the app
from the repository folder with `uv run python my_app/app.py`.

The test data has the **form** RA-0187 for every month in 2026, from 203 units. It is
stored in two tables:

- `skjemamottak` has one row for each submitted form. `aktiv` is false for a form that has
  been replaced by a newer one.
- `skjemadata` has one row for each field in each form. `feltnavn` is the name of the
  field, and `verdi` is the value, stored as text.

This guide uses three fields: `omsVirksomhetPerioden` (turnover), `omsForrigePerPrefill`
(turnover in the previous period) and `antallAnsatte` (number of employees).

## Step 1: Set up the app

Make a file called `base.yaml` in your app folder:

```yaml
app_settings:
  port: 8070
  stylesheet: lumen
  logging_level: info
  variableselector:
    refnr: refnr
    ident: ident
    time_units:
      name: periode
      frequency: month
```

Then make a file called `app.py` in the same folder:

```python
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
from ssb_dash_framework import EditingTable
from ssb_dash_framework import FigureDisplay
from ssb_dash_framework import MultiModule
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


# 5. Add the building blocks here.

# 6. Build the layout.
app.layout = main_layout(
    window_list=window_list,
    tab_list=tab_list,
    default_values={"periode": "2026-06", "ident": "12222222"},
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
```

This is what each part does:

1. Makes a SQLite file with the test data. You only need this part for this guide.
2. Sets the **connection**, as in [Connect to your data](connecting_to_data.md). In your own
   app, use the `set_..._connection` function that matches where your data is stored.
3. Reads the app config, as in the getting started guide.
4. `read_form_data` reads the three number fields, and makes one row per form, with one
   column per field. The values are stored as text, so it turns them into numbers. All
   the functions in this guide use it.

The imports for the whole guide are already at the top, so you only need to add code
under `# 5. Add the building blocks here.` in the next steps.

Run the app. You see an empty app with the fields `refnr`, `ident` and `periode` in the
variable selector panel.

## Step 2: Show a figure with `FigureDisplay`

Add this under `# 5. Add the building blocks here.`:

```python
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


tab_list.append(
    FigureDisplay(
        label="Turnover and employees",
        figure_func=turnover_and_employees,
        inputs=["periode"],
    )
)
```

Restart the app. The tab shows one point for each unit in June 2026. Change `periode` in
the variable selector, and the figure changes.

`FigureDisplay` has three required arguments:

- `label` is the text on the tab, or on the button for a window.
- `figure_func` is your function. It must return a Plotly figure.
- `inputs` lists the fields in the variable selector that your function needs.

### How the building block calls your function

When the app starts, and every time a field in `inputs` changes, the building block calls
your function. It gives your function one value for each field in `inputs`, in the same
order as in the list.

The values are given by position, not by name. So `inputs=["periode", "ident"]` calls
`my_function(<value of periode>, <value of ident>)`. The names of the parameters in your
function do not need to match the names of the fields, but it is easier to read if they do.

The values are text. If a field has no value yet, your function gets `None` or an empty
text.

## Step 3: Use `states` for values that should not update the figure

Some functions need a value, but should not run again every time that value changes. Put
those fields in `states` instead of `inputs`.

Add this under the code from step 2:

```python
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


window_list.append(
    FigureDisplay(
        label="Turnover over time",
        figure_func=turnover_over_time,
        inputs=["ident"],
        states=["periode"],
    )
)
```

Restart the app, and open *Turnover over time* from the sidebar. The figure shows the
turnover of unit `12222222` over the year, with a dashed line at June.

Now change `periode` to `2026-09`. The dashed line does not move. Then change `ident` to
`12333333`. The figure is drawn again, for the new unit, and the dashed line is at
September.

| | Your function gets the value | Your function runs when the value changes |
| --- | --- | --- |
| `inputs` | Yes | Yes |
| `states` | Yes | No |

Your function gets the values from `inputs` first, and then the values from `states`.
Here that is `turnover_over_time(<ident>, <periode>)`.

## Step 4: Write to the variable selector with `output` and `clickdata_func`

A figure can also **write** a value to the variable selector when you click on it.

Change the `FigureDisplay` from step 2 to this:

```python
tab_list.append(
    FigureDisplay(
        label="Turnover and employees",
        figure_func=turnover_and_employees,
        inputs=["periode"],
        output="ident",
        clickdata_func=lambda clickdata: clickdata["points"][0]["customdata"][0],
    )
)
```

- `output` is the field to write to.
- `clickdata_func` is a function that gets the click from Plotly, and returns the value
  to write.

The click from Plotly is a dictionary. `clickdata["points"][0]` is the point you clicked
on. It has, among other things, its `x` and `y` values, and `customdata`. In
`turnover_and_employees`, `custom_data=["ident"]` puts the `ident` of each unit in
`customdata`. So `clickdata["points"][0]["customdata"][0]` is the `ident` of the point you
clicked on.

Restart the app. Click on a point in the scatter plot, and open *Turnover over time*. The
window shows the unit you clicked on.

A `FigureDisplay` can write to one field.

## Step 5: Show and edit a table with `EditingTable`

An `EditingTable` shows a table that your function reads. You can edit the cells in the
table, and another function that you write saves the change.

Add this under the code from step 3:

```python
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


tab_list.append(
    EditingTable(
        label="Form data",
        inputs=["periode"],
        get_data_func=form_table,
        update_table_func=save_edit,
        output=["ident", "refnr"],
        number_format="d3.format(',.0f')(params.value).replace(/,/g, ' ')",
    )
)
```

Restart the app, and open the *Form data* tab. It shows one row for each unit in June 2026.

### Read the table

`get_data_func` is your function that reads the table. It works like `figure_func`: it
gets the values from `inputs` and `states`, and it runs again when a field in `inputs`
changes. It must return a pandas DataFrame. Every column in the DataFrame becomes a
column in the table.

### Edit and save

Double-click on a cell in the `antallAnsatte` column, type a new value and press `Enter`.
The table calls `update_table_func` with:

1. `edit`, a dictionary that describes the change:
   - `edit["colId"]` is the name of the column.
   - `edit["oldValue"]` and `edit["value"]` are the old and the new value.
   - `edit["data"]` is the whole row, with the new value. Here it is used to find the
     `refnr` of the form.
2. Then the values from `inputs` and `states`, in the same order as for `get_data_func`.
   Here it is `periode`. `save_edit` does not use it, but it must still accept it.

If your function finishes without an error, you see a green message that the value was
updated. If it raises an error, you see a red message that the update failed.

All columns in the table can be edited. So `save_edit` only accepts changes to the number
fields, and raises an error for `ident` and `refnr`. The new text stays in the cell until
the table reads the data again, for example when you change `periode`.

If you leave out `update_table_func`, you can still edit the cells, but the changes are not
saved.

`conn.begin()` gives you a cursor that saves the change when the `with` block ends. The
SQL in `save_edit` is written for SQLite. How you save changes depends on where your data
is stored.

### Write to the variable selector

`output` lists the columns that write to the variable selector. When you click on a cell
in one of these columns, the value of the cell is written to the field with the same
name. Here, a click on an `ident` cell selects that unit, and a click on a `refnr` cell
selects that form.

If a column has another name than the field, add `output_varselector_name`, in the same
order as `output`. For example, `output=["orgnr"]` and `output_varselector_name=["ident"]`
write the value of the column `orgnr` to the field `ident`.

### Other settings

- `number_format` sets how numbers are shown. It is a JavaScript expression, where
  `params.value` is the value of the cell. The default shows one decimal. Here
  `d3.format(',.0f')` shows no decimals, with a space between thousands.
- Other arguments are passed on to the table component
  ([Dash AG Grid](https://dash.plotly.com/dash-ag-grid)). For example,
  `dashGridOptions={"pagination": True}` splits the table into pages.

## Step 6: Show several modules together with `Canvas`

A `Canvas` shows several modules together in one tab or window. You decide the layout
with [Dash HTML components](https://dash.plotly.com/dash-html-components) and
[Dash Bootstrap Components](https://www.dash-bootstrap-components.com/).

In this step, you put the scatter plot, the line chart and the table together in one tab.
Replace the three `tab_list.append(...)` and `window_list.append(...)` calls from step 2
to 5 with this:

```python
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
                html.Div(table.module_layout, style={"height": "45vh"}),
            ]
        ),
    )
)
```

Restart the app. The *Overview* tab shows the two figures next to each other, and the
table under them. Click on a point in the scatter plot, or on an `ident` cell in the table,
and the line chart shows that unit.

- `content` is the layout of the Canvas. Each module has its layout in `module_layout`.
- A module fills the space it gets. Give each part of the layout a height, as with
  `style={"height": "45vh"}` here. Without a height, the table is not visible.
- Each module can only be in one place. Do not add a module to `tab_list` or `window_list`
  if it is in a Canvas.
- The Canvas itself does nothing more than show the layout. The modules in it still talk
  to each other through the variable selector.

## Step 7: Add any module to a Canvas with `module_layout`

A Canvas is not only for building blocks. Every module has its layout in `module_layout`,
so you can put any module in a Canvas. In this step, you add a
[DataEditor](dataeditor.md) to the right of the table, to edit one form at a time.

The DataEditor needs the form name in a variable selector field called `altinnskjema`.
Add it to the `variableselector` block in `base.yaml`:

```yaml
    grouping_variables:
      - altinnskjema
```

Add `DataEditor`, `DataEditorSidebarComment`, `DataEditorSidebarEditingStatus`,
`DataViewCustom`, `EditorSettings` and `StandardDataHandler` to the imports. Then make the
DataEditor before the Canvas from step 6:

```python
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
```

In the Canvas, replace the line with `table.module_layout` with a row that has the table
and the DataEditor next to each other:

```python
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
```

Restart the app. Click on an `ident` cell in the table, and the DataEditor shows the form
for that unit. You can edit the values, set the editing status and write a comment.

- The same works for any module: make it, and put its `module_layout` where you want it in
  the layout.
- `overflowY: auto` adds a scrollbar if the module is taller than the space it gets.
- The DataEditor shows the form in the `refnr` field. To show a form when the app starts,
  add `altinnskjema` and `refnr` to `default_values` in `main_layout`.
- See [Edit form data with the DataEditor](dataeditor.md) for all DataEditor settings.

## Step 8: Switch between modules with `MultiModule`

A `MultiModule` shows one module at a time, with a dropdown at the top to choose which one.
It saves space, when you have several modules you look at now and then.

Add this under the code from step 6 and 7:

```python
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
```

Restart the app, and open *More figures* from the sidebar. Choose a figure in the dropdown.
The `label` of each module is the text in the dropdown.

As with a Canvas, the modules in `module_list` must not also be in `tab_list` or
`window_list`.

This is the finished app. You can also find it in the repository, in
[demo/building_blocks](https://github.com/statisticsnorway/ssb-dash-framework/tree/main/demo/building_blocks).

## MapDisplay

`MapDisplay` shows a map of Norwegian municipalities (`komm_nr`) or counties (`fylke_nr`),
colored by a value from your function. It reads the map shapes from a shared bucket on
Dapla, so it only works on Dapla. See the
[YAML configuration reference](../yaml_reference.md#mapdisplay) for its arguments.

## Troubleshooting

**`... takes 1 positional argument but 2 were given`, or a similar error.**
Your function must accept one value for each field in `inputs` and `states`. An
`update_table_func` also gets the edit first.

**`'...' not in list of options`.**
A field in `inputs`, `states` or `output` is not in the variable selector. Add it to the
`variableselector` block in `base.yaml`, or check the spelling.

**The table or figure in a Canvas is empty or very small.**
Give the part of the layout around it a height, as in step 6.

**Clicking on the figure does nothing.**
Check that you have set both `output` and `clickdata_func`, and that the value that
`clickdata_func` returns is in the click data. For `customdata`, the figure must be made
with `custom_data=[...]`.

## Next steps

- [Edit a parquet file with the ParquetEditor](parqueteditor.md)
- [Edit form data with the DataEditor](dataeditor.md)
