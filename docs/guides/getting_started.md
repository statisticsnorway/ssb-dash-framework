# Getting started: build your first app

In this guide you build a small app, step by step. You start with an empty app and end
with an app that shows two figures that work together.

This guide is the starting point for all other guides. The other guides assume that you
have done this one.

You will learn:

- what an **app skeleton** is: an **app config** (a YAML file) and an **app file** (a
  Python file)
- what the **variable selector** is, and how modules use it
- how to add a **module** as a **tab** or as a **window**
- how YAML and Python fit together
- how your app connects to your own data

Words in **bold** are explained in the [glossary](../../GLOSSARY.md).

## Before you start

You need:

- A Jupyter service in Dapla Lab.
- A project with its own Python environment. On Dapla we recommend `ssb-project`. See
  [SSB-project in the Dapla manual](https://manual.dapla.ssb.no/statistikkere/ssb-project.html).
- Python 3.12 or newer.

Open a terminal in your project folder and install the package:

```console
poetry add ssb-dash-framework
```

If your project uses uv instead of Poetry:

```console
uv add ssb-dash-framework
```

Then make a new folder for your app, for example `my_app`. You will put the files from
this guide in that folder.

## What you will build

When you are done, your app looks like this:

![The finished app with the variable selector panel open](images/getting_started_app.png)

The app has four areas:

1. **The sidebar** on the left. It has buttons that open the variable selector, the app
   log, your windows and the theme setting (light or dark).
2. **The tabs** at the top. Each tab is a module.
3. **The content** in the middle. This shows the module in the selected tab.
4. **The variable selector panel** on the right. It opens when you click
   *Vis variabler* ("show variables") in the sidebar.

The app also shows short messages (alerts) at the top of the screen when something happens.
You can see all earlier messages if you click *App-logg* in the sidebar.

Every app made with this package has the same areas. These shared parts are called the
**core components**.

## Step 1: The app skeleton

An **app skeleton** is the smallest app that works. It has the core components, but no
modules yet. It is made of two files:

- `base.yaml`, the **app config**. It holds the settings for the app and for the variable
  selector.
- `app.py`, the **app file**. It reads the app config, builds the app and starts it.

Make a file called `base.yaml` in your app folder:

```yaml
app_settings:
  port: 8070
  stylesheet: lumen
  logging_level: info
  variableselector:
    ident: orgnr
    time_units:
      name: aar
      frequency: year
```

Then make a file called `app.py` in the same folder:

```python
import os
from pathlib import Path

from ssb_dash_framework import AppConfig
from ssb_dash_framework import build_app_from_config
from ssb_dash_framework import config_parser_yaml
from ssb_dash_framework import main_layout

# 1. Read the app config. It sets up the app and the variable selector.
config_path = Path(__file__).parent / "base.yaml"
config = AppConfig(**config_parser_yaml(str(config_path)))
app, tab_list, window_list = build_app_from_config(config)

# 2. Build the layout.
app.layout = main_layout(window_list=window_list, tab_list=tab_list)

# 3. Start the app.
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

1. `config_parser_yaml` reads `base.yaml`, and `AppConfig` checks that the content is
   valid. `build_app_from_config` sets up the variable selector and creates the app. It
   gives you the app and two lists for the modules: `tab_list` and `window_list`. Modules
   in `tab_list` become tabs. Modules in `window_list` become windows. The lists are empty
   for now.
2. `main_layout(...)` puts the core components and your modules together into one page.
3. `app.run(...)` starts the app.

The app finds the address prefix that Jupyter uses on Dapla by itself, so the app works
through Jupyter without any extra settings.

> **Note:** In a notebook, `__file__` does not exist. Write the path to the file instead,
> relative to the folder of the notebook, for example `config_parser_yaml("base.yaml")`.

### Run the app

In the terminal, go to your app folder and run:

```console
poetry run python app.py
```

With uv, run `uv run python app.py`.

The app is now running. It keeps running until you stop it with `Ctrl+C` in the terminal.

To open the app, look at the address of your Jupyter page in the browser. Replace `lab`
and everything after it with `proxy/8070/`. For example:

```text
https://jupyter.example.ssb.no/lab/tree/my_app       <- Jupyter
https://jupyter.example.ssb.no/proxy/8070/           <- your app
```

You should see an app with the sidebar on the left and no tabs. Click *Vis variabler* to
open the variable selector panel. It has two fields: `aar` and `orgnr`.

> **Note:** You can also run the code in a notebook cell instead of a terminal. Then the app opens
> in a new browser tab by itself, so you do not need to find the address. If you run
> the code a second time in the same notebook, you get the error
> `This option title already exists`. Restart the kernel before you run it again.

## Step 2: The variable selector

Modules must not depend on each other. Still, they need to share some values, for
example which unit and which year you are looking at. The **variable selector** holds
these shared values.

- A module can **read** a value. When the value changes, the module updates itself.
- A module can **write** a value. For example, you click on a unit in a table, and the
  module writes the unit's number to the variable selector.

This is the only way modules talk to each other. Because of this you can add or remove
any module without breaking the others.

Each setting in the `variableselector` block in `base.yaml` creates a field in the panel.
The value you give is the name of the field. Modules use this name to find the field.

| Setting | What it is | Example |
| --- | --- | --- |
| `ident` | The main identifier of a unit. | `ident: orgnr` |
| `refnr` | An identifier for one observation, for example one submitted form. | `refnr: refnr` |
| `time_units` | The time period. `name` is the field name. `frequency` is one of `year`, `half-year`, `quarter`, `month`, `week` or `day`. | `time_units: {name: aar, frequency: year}` |
| `secondary_idents` | More identifiers, if you need them. | `secondary_idents: [bedrift]` |
| `grouping_variables` | Other values that modules can share, for example a form name. | `grouping_variables: [skjema]` |

All settings are optional. Only add what the modules in your app need. The guide for each
module tells you which settings it needs.

> **Important:** `build_app_from_config(...)` sets up the variable selector. Add your
> modules in Python after this line. The modules look up their fields when they are
> created.

## Step 3: Add a module

A **module** is a piece of the app that does one job, such as showing a table or a
figure. In this step you add a `FigureDisplay`. It shows a figure made with Plotly.

`FigureDisplay` is a **building block**: it gets its figure from a Python function that you
write. Because of this, you add it in `app.py`, not in `base.yaml`.

Keep `base.yaml` from step 1. Replace the code in `app.py` with this:

```python
import os
from pathlib import Path

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go

from ssb_dash_framework import AppConfig
from ssb_dash_framework import FigureDisplay
from ssb_dash_framework import build_app_from_config
from ssb_dash_framework import config_parser_yaml
from ssb_dash_framework import main_layout

# 1. Read the app config. It sets up the app and the variable selector.
config_path = Path(__file__).parent / "base.yaml"
config = AppConfig(**config_parser_yaml(str(config_path)))
app, tab_list, window_list = build_app_from_config(config)

# 2. Some example data. In your own app you read your own data, see "Use your own data".
data = pd.DataFrame(
    {
        "aar": ["2024", "2024", "2024", "2025", "2025", "2025"],
        "orgnr": ["111111111", "222222222", "333333333"] * 2,
        "omsetning": [120, 80, 150, 130, 95, 140],
    }
)


# 3. A function that makes the figure.
def turnover_per_unit(aar: str) -> go.Figure:
    """Bar chart with the turnover of every unit in the selected year."""
    selected = data[data["aar"] == aar]
    return px.bar(selected, x="orgnr", y="omsetning", title=f"Turnover in {aar}")


# 4. Add a module.
tab_list.append(
    FigureDisplay(
        label="Turnover per unit",
        figure_func=turnover_per_unit,
        inputs=["aar"],
    )
)

# 5. Build the layout.
app.layout = main_layout(
    window_list=window_list,
    tab_list=tab_list,
    default_values={"aar": "2025"},
)

# 6. Start the app.
if __name__ == "__main__":
    app.run(
        debug=False,
        port=config.app_settings.port,
        jupyter_server_url=os.getenv("JUPYTERHUB_HTTP_REFERER", None),
        jupyter_mode="tab",
        threaded=False,
    )
```

What is new:

- `turnover_per_unit` is a normal Python function that returns a figure.
- `FigureDisplay(...)` is the module:
  - `label` is the text on the tab.
  - `figure_func` is the function that makes the figure.
  - `inputs=["aar"]` tells the module to **read** `aar` from the variable selector. Every
    time `aar` changes, the module calls `turnover_per_unit` with the new value.
- `default_values={"aar": "2025"}` gives `aar` a value when the app starts.

Stop the app with `Ctrl+C`, and start it again. You should see a tab called
*Turnover per unit* with a bar chart for 2025. Open the variable selector panel and change
`aar` to `2024`. The figure changes.

### Tab or window?

The same module can be a tab or a window. You decide this by choosing which list to put
it in. Change `tab_list.append(` to `window_list.append(` and restart the app.

Now there are no tabs. Instead, there is a new button called *Turnover per unit* in the
sidebar. Click it to open the module in a window. A window is useful for things you
want to look at now and then, on top of the tab you are working in.

Change it back to `tab_list.append(` before you go on.

## Step 4: Make modules work together

In this step the tab **writes** to the variable selector, and a new window **reads** what
the tab wrote.

Keep `base.yaml`. In `app.py`, replace everything from `# 3. A function that makes the
figure.` down to `# 5. Build the layout.` with this:

```python
# 3. Functions that make the figures.
def turnover_per_unit(aar: str) -> go.Figure:
    """Bar chart with the turnover of every unit in the selected year."""
    selected = data[data["aar"] == aar]
    return px.bar(selected, x="orgnr", y="omsetning", title=f"Turnover in {aar}")


def turnover_over_time(orgnr: str) -> go.Figure:
    """Line chart with the turnover of the selected unit for every year."""
    selected = data[data["orgnr"] == orgnr]
    return px.line(selected, x="aar", y="omsetning", title=f"Turnover for {orgnr}")


# 4. Add modules.
tab_list.append(
    FigureDisplay(
        label="Turnover per unit",
        figure_func=turnover_per_unit,
        inputs=["aar"],
        output="orgnr",
        clickdata_func=lambda clickdata: clickdata["points"][0]["x"],
    )
)

window_list.append(
    FigureDisplay(
        label="Turnover over time",
        figure_func=turnover_over_time,
        inputs=["orgnr"],
    )
)
```

Then give `orgnr` a starting value too:

```python
app.layout = main_layout(
    window_list=window_list,
    tab_list=tab_list,
    default_values={"aar": "2025", "orgnr": "111111111"},
)
```

What is new:

- The tab now also **writes** to the variable selector:
  - `output="orgnr"` tells the module to write to `orgnr` when you click on the figure.
  - `clickdata_func` picks the value to write from the click. Here it is the `orgnr` of
    the bar you clicked.
- The new window **reads** `orgnr`, and shows the turnover of that unit over time.

Restart the app. Click on a bar in the tab, and then open the *Turnover over time* window
from the sidebar. The window shows the unit you clicked on. The two modules work together,
but neither of them knows about the other. They only share the value `orgnr` through the
variable selector.

This is the finished app. You can also find it in the repository, in
[demo/getting_started](https://github.com/statisticsnorway/ssb-dash-framework/tree/main/demo/getting_started).

The guide [Show your own figures and tables with building blocks](building_blocks.md) explains `inputs`,
`output` and `clickdata_func` in more detail.

## How YAML and Python fit together

An app always has both files: the app config (`base.yaml`) and the app file (`app.py`).
You choose where each module goes.

We recommend this:

- **In YAML:** the app settings and the variable selector. YAML is short and easy to read,
  and it looks the same from app to app, so it is easy to share and compare.
- **In Python:** the connection to your data, your own functions, and the modules that
  need them. For example, the building blocks `FigureDisplay` and `EditingTable` need
  Python functions, so they can only be added in Python.

Other modules, like the ParquetEditor and the DataEditor, can be added in either file.

### The same module in YAML and in Python

A module in YAML is a block under `modules`. A module in Python is an object that you add
to `tab_list` or `window_list`. These two are the same:

```yaml
modules:
  tabs:
    - type: ParquetEditor
      statistics_name: Demo
      data_period: "2024"
      data_source: /buckets/produkt/editering-eksempel/inndata/test_p2024_v1.parquet
      id_vars: ["aar", "orgnr"]
```

```python
tab_list.append(
    ParquetEditor(
        statistics_name="Demo",
        data_period="2024",
        data_source="/buckets/produkt/editering-eksempel/inndata/test_p2024_v1.parquet",
        id_vars=["aar", "orgnr"],
    )
)
```

The rules are:

- `type` is the name of the class.
- Every other key in the block is passed as an argument with the same name.
- The list you put the block in decides if the module is a tab or a window: `tabs` or
  `windows` in YAML, `tab_list` or `window_list` in Python.

`build_app_from_config` creates the modules in `base.yaml` and puts them in `tab_list` and
`window_list`. The modules you add in Python come after them.

You can split a large app config into smaller files with `!include path/to/file.yaml`.

For every class you can use in YAML, and all its arguments, see the
[YAML configuration reference](../yaml_reference.md).

## Use your own data

In this guide, the data is a small DataFrame in the code. In a real app you read your own
data, for example from tables in ParquEdit on Dapla.

You do this with a shared **connection**. You set it up once, at the top of `app.py`.
After that, your functions and the modules use `get_connection` to read data:

```python
from ssb_dash_framework import get_connection
from ssb_dash_framework import set_parquedit_connection

# Set up the connection once, right after the imports.
set_parquedit_connection()


# Read the data inside the function that needs it.
def turnover_per_unit(aar: str) -> go.Figure:
    """Bar chart with the turnover of every unit in the selected year."""
    with get_connection() as conn:
        t = conn.table("omsetning")
        selected = t.filter(t.aar == aar).to_pandas()
    return px.bar(selected, x="orgnr", y="omsetning", title=f"Turnover in {aar}")
```

There are ready-made functions for the most common places to store data:

- `set_parquedit_connection()` for ParquEdit tables on Dapla. We recommend this one.
- `set_postgres_connection(...)` for a PostgreSQL database.
- `set_sqlite_connection(...)` for a SQLite file.

The guide [Connect to your data](connecting_to_data.md) explains how to use them, and how
to use `get_connection` correctly.

## Troubleshooting

**The page does not open, or shows "404".**
Check that the address ends with `proxy/8070/`, with the slash at the end.

**`Address already in use` when you start the app.**
Another app already runs on port 8070. Stop it with `Ctrl+C` in its terminal, or restart
the notebook kernel that runs it. You can also choose another port in `base.yaml`, for
example `8071`. Then the address ends with `proxy/8071/`.

**`This option title already exists`.**
The variable selector was set up twice in the same Python session. This often happens in a
notebook. Restart the kernel.

**`No module named '...' found`.**
The `type` in your YAML file does not match a class name. Check the spelling. Upper and
lower case letters matter.

**`... received unexpected kwargs`.**
A key in a YAML block is not an argument of that class. The error message lists the valid
names. Check the spelling.

**Your changes do not show.**
Stop the app with `Ctrl+C` and start it again.

## Next steps

Now you know how an app is built. Next:

- [Connect to your data](connecting_to_data.md)
- [Show your own figures and tables with building blocks](building_blocks.md)
- [Edit a parquet file with the ParquetEditor](parqueteditor.md)
- [Edit form data with the DataEditor](dataeditor.md)
