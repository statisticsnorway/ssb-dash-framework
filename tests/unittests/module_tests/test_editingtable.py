from collections.abc import Callable
from typing import Any
from unittest.mock import patch

import pandas as pd
import pytest
from dash._callback import GLOBAL_CALLBACK_MAP
from dash.exceptions import PreventUpdate

from ssb_dash_framework import EditingTable
from ssb_dash_framework import VariableSelectorConfig


def _find_callback(table: EditingTable, prop: str) -> Callable[..., Any]:
    """Returns the undecorated callback in `table` that listens to the table's `prop`."""
    table_id = f"{table.module_number}-tabelleditering-table1"
    for entry in GLOBAL_CALLBACK_MAP.values():
        if "callback" not in entry:
            continue
        if {"id": table_id, "property": prop} in entry["inputs"]:
            return entry["callback"].__wrapped__
    raise LookupError(f"No callback listening to {table_id}.{prop}")


def test_import() -> None:
    assert EditingTable is not None


def test_base_class() -> None:
    EditingTable(
        label="test",
        inputs=[],
        states=[],
        get_data_func=lambda x: x,
    )


def test_get_update_data_calls() -> None:
    def get_data() -> str:
        return "Success"

    def update_data() -> str:
        return "Successfull update"

    table = EditingTable(  # Test without defining update function.
        label="test",
        inputs=[],
        states=[],
        get_data_func=get_data,
    )

    assert table.get_data() == "Success", "Error when getting data from function."

    table = EditingTable(
        label="test",
        inputs=[],
        states=[],
        get_data_func=get_data,
        update_table_func=update_data,
    )

    assert table.get_data() == "Success", "Error when getting data from function."
    assert table.update_table_func is not None
    assert table.update_table_func() == "Successfull update"


def test_states_defaults_to_empty_list() -> None:
    table = EditingTable(label="test", inputs=[], get_data_func=lambda: None)
    assert table.states == []


def test_get_data_func_is_required() -> None:
    with pytest.raises(TypeError, match="get_data_func"):
        EditingTable(label="test", inputs=[], states=[])


def test_aggrid_kwargs_go_to_the_grid() -> None:
    table = EditingTable(
        label="test",
        inputs=[],
        get_data_func=lambda: None,
        dashGridOptions={"pagination": True},
    )
    assert table.kwargs == {"dashGridOptions": {"pagination": True}}
    assert table.module_layout.children[0].dashGridOptions == {"pagination": True}


@pytest.mark.parametrize("as_type", ["Tab", "Window"])
def test_as_type_goes_to_module_base(as_type: str) -> None:
    table = EditingTable(
        label="test",
        inputs=[],
        get_data_func=lambda: None,
        as_type=as_type,
    )
    assert table.implemented_as == as_type
    assert "as_type" not in table.kwargs


@pytest.mark.parametrize(
    ("value", "expected"),
    [("12222222", "12222222"), (12222222, "12222222"), (1.5, "1.5")],
)
def test_clicked_value_is_written_as_text(value: Any, expected: str) -> None:
    VariableSelectorConfig(ident="ident")
    table = EditingTable(
        label="test",
        inputs=[],
        get_data_func=lambda: None,
        output="ident",
    )
    on_click = _find_callback(table, "cellClicked")

    assert on_click({"colId": "ident", "value": value}) == expected


@pytest.mark.parametrize(
    "clickdata",
    [
        None,
        {"colId": "other", "value": "12222222"},
        {"colId": "ident", "value": None},
        {"colId": "ident", "value": ""},
        {"colId": "ident", "value": True},
    ],
)
def test_clicked_value_is_not_written(clickdata: dict[str, Any] | None) -> None:
    VariableSelectorConfig(ident="ident")
    table = EditingTable(
        label="test",
        inputs=[],
        get_data_func=lambda: None,
        output="ident",
    )
    on_click = _find_callback(table, "cellClicked")

    with pytest.raises(PreventUpdate):
        on_click(clickdata)


def test_successful_update_shows_success_alert() -> None:
    updates: list[dict[str, Any]] = []
    table = EditingTable(
        label="test",
        inputs=[],
        get_data_func=lambda: pd.DataFrame(),
        update_table_func=lambda edit: updates.append(edit),
    )
    on_edit = _find_callback(table, "cellValueChanged")

    with patch(
        "ssb_dash_framework.modules.building_blocks.tables.AlertHandler"
    ) as alerts:
        on_edit([{"colId": "verdi", "oldValue": "1", "value": "2"}])

    assert len(updates) == 1
    alerts.success.assert_called_once()
    assert alerts.success.call_args.kwargs["ephemeral"] is True
    alerts.error.assert_not_called()


def test_failed_update_shows_error_alert() -> None:
    def failing_update(edit: dict[str, Any]) -> None:
        raise ValueError("Nope")

    table = EditingTable(
        label="test",
        inputs=[],
        get_data_func=lambda: pd.DataFrame(),
        update_table_func=failing_update,
    )
    on_edit = _find_callback(table, "cellValueChanged")

    with patch(
        "ssb_dash_framework.modules.building_blocks.tables.AlertHandler"
    ) as alerts:
        on_edit([{"colId": "verdi", "oldValue": "1", "value": "2"}])

    alerts.error.assert_called_once()
    alerts.success.assert_not_called()
