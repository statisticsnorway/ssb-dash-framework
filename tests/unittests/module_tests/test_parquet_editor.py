import json
import os
from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from typing import cast

import pandas as pd
import pytest
from dash._callback import GLOBAL_CALLBACK_MAP
from dash.exceptions import PreventUpdate
from ssb_poc_statlog_model.change_data_log import ChangeDataLog

from ssb_dash_framework import ParquetEditor
from ssb_dash_framework import VariableSelectorOption
from ssb_dash_framework import apply_edits
from ssb_dash_framework import export_from_parqueteditor
from ssb_dash_framework import get_export_log_path
from ssb_dash_framework import get_log_path


@pytest.fixture(autouse=True)
def disable_bucket_check(monkeypatch):
    monkeypatch.setattr(
        "ssb_dash_framework.modules.parquet_editor.check_for_bucket_path",
        lambda _: None,
    )


@pytest.fixture
def parquet_with_log(tmp_path):
    bucket_root = tmp_path / "buckets" / "testbucket"
    inndata_dir = bucket_root / "inndata"
    inndata_dir.mkdir(parents=True)

    # Source parquet
    data_source = inndata_dir / "source.parquet"
    df = pd.DataFrame({"id": [1, 2, 3], "value": [10, 40, 80]})
    df.to_parquet(data_source)

    # Create matching process log
    log_path = get_log_path(str(data_source))
    log_path.parent.mkdir(parents=True, exist_ok=True)

    processlog_entry = {
        "statistics_name": "TestStat",
        "data_source": [str(data_source)],
        "data_target": "data_target_placeholder",
        "data_period": "2024",
        "variable_name": "value",
        "change_event": "M",
        "change_event_reason": "REVIEW",
        "change_datetime": "2024-01-01T00:00:00Z",
        "changed_by": "tester",
        "data_change_type": "UPD",
        "change_comment": "test change",
        "change_details": {
            "detail_type": "unit",
            "unit_id": [{"unit_id_variable": "id", "unit_id_value": "1"}],
            "old_value": [{"variable_name": "value", "value": "10"}],
            "new_value": [{"variable_name": "value", "value": "20"}],
        },
    }

    with open(log_path, "w", encoding="utf-8") as f:
        f.write(json.dumps(processlog_entry) + "\n")

    data_target = bucket_root / "utdata" / "exported.parquet"
    return str(data_source), str(data_target), bucket_root


def test_get_log_path():
    cases = {  # Key should be input, values should be expected output.
        "/buckets/produkt/editering-eksempel/inndata/test_p2024_v1.parquet": "/buckets/produkt/editering-eksempel/inndata/temp/parqueteditor/test_p2024_v1-change-data-log.jsonl",
        "/buckets/produkt/editering-eksempel/inndata/temp/test_p2024_v1.parquet": "/buckets/produkt/editering-eksempel/inndata/temp/parqueteditor/temp/test_p2024_v1-change-data-log.jsonl",
        "/buckets/produkt/editering-eksempel/klargjorte-data/temp/subfolder/another_subfolder/editeres_p2024_v1.parquet": "/buckets/produkt/editering-eksempel/klargjorte-data/temp/parqueteditor/temp/subfolder/another_subfolder/editeres_p2024_v1-change-data-log.jsonl",
        "/buckets/produkt/kirkekostra/klargjorte-data/temp/mindre/min-kirkefil_p2024_v1.parquet": "/buckets/produkt/kirkekostra/klargjorte-data/temp/parqueteditor/temp/mindre/min-kirkefil_p2024_v1-change-data-log.jsonl",
    }
    for given_input, expected in cases.items():
        assert str(get_log_path(given_input)) == expected


def test_get_export_log_path():
    cases = {  # Key should be input, values should be expected output.
        "/buckets/produkt/editering-eksempel/inndata/editert_p2024_v1.parquet": "/buckets/produkt/editering-eksempel/logg/prosessdata/inndata/editert_p2024_v1-change-data-log.jsonl",
        "/buckets/produkt/editering-eksempel/inndata/temp/subfolder/editert_p2024_v1.parquet": "/buckets/produkt/editering-eksempel/logg/prosessdata/inndata/temp/subfolder/editert_p2024_v1-change-data-log.jsonl",
        "/buckets/produkt/editering-eksempel/inndata/temp/subfolder/another_subfolder/editert_p2024_v1.parquet": "/buckets/produkt/editering-eksempel/logg/prosessdata/inndata/temp/subfolder/another_subfolder/editert_p2024_v1-change-data-log.jsonl",
        "/buckets/produkt/editering-eksempel/klargjorte-data/editert_p2024_v1.parquet": "/buckets/produkt/editering-eksempel/logg/prosessdata/klargjorte-data/editert_p2024_v1-change-data-log.jsonl",
        "/buckets/produkt/editering-eksempel/klargjorte-data/temp/subfolder/editert_p2024_v1.parquet": "/buckets/produkt/editering-eksempel/logg/prosessdata/klargjorte-data/temp/subfolder/editert_p2024_v1-change-data-log.jsonl",
        "/buckets/produkt/editering-eksempel/klargjorte-data/temp/subfolder/another_subfolder/editert_p2024_v1.parquet": "/buckets/produkt/editering-eksempel/logg/prosessdata/klargjorte-data/temp/subfolder/another_subfolder/editert_p2024_v1-change-data-log.jsonl",
        "/buckets/produkt/kirkekostra/klargjorte-data/temp/mindre/min-kirkefil_p2024_v1.parquet": "/buckets/produkt/kirkekostra/logg/prosessdata/klargjorte-data/temp/mindre/min-kirkefil_p2024_v1-change-data-log.jsonl",
    }
    for given_input, expected in cases.items():
        assert str(get_export_log_path(Path(given_input))) == expected


def test_changelog_creation_success(monkeypatch) -> None:
    os.environ["DAPLA_USER"] = "TEST"
    VariableSelectorOption("aar")
    VariableSelectorOption("orgnr")
    example_change = {
        "rowIndex": 0,
        "rowId": "0",
        "data": {
            "orgnr": "971526920",
            "aar": 2024,
            "ansatte": 150,
            "inntekter": None,
            "utgifter": 200,
        },
        "oldValue": 140,
        "value": 150,
        "colId": "ansatte",
        "timestamp": 1764168184878,
        "reason": "REVIEW",
        "comment": "Tester",
    }  # reason and comment are user generated, the rest come directly from AgGrid

    import tempfile

    tmp_log_dir = tempfile.TemporaryDirectory()
    monkeypatch.setattr(
        "ssb_dash_framework.modules.parquet_editor.get_log_path",
        lambda path: Path(tmp_log_dir.name) / "dummy.jsonl",
    )

    test = ParquetEditor(
        statistics_name="Test",
        id_vars=["aar", "orgnr"],
        data_source="/buckets/eksempelstatistikk/inndata/dummypath.parquet",
        data_period="2024",
    )

    changelog = test._build_process_log_entry(example_change)
    ChangeDataLog.model_validate(changelog)


def test_export_from_parqueteditor_success(parquet_with_log):
    data_source, data_target, _ = parquet_with_log

    export_from_parqueteditor(
        data_source=data_source,
        data_target=data_target,
        force_overwrite=False,
    )

    # ---- parquet exported ----
    assert Path(data_target).exists()
    exported_df = pd.read_parquet(data_target)
    assert exported_df.loc[0, "value"] == 20

    # ---- process log exported ----
    export_log_path = get_export_log_path(Path(data_target))
    assert export_log_path.exists()

    with open(export_log_path, encoding="utf-8") as f:
        lines = [json.loads(line) for line in f]
    assert lines[0]["data_target"] == data_target


def test_export_from_parqueteditor_missing_log(tmp_path):
    bucket_root = tmp_path / "buckets" / "testbucket"
    inndata_dir = bucket_root / "inndata"
    inndata_dir.mkdir(parents=True)

    data_source = inndata_dir / "source.parquet"
    pd.DataFrame({"id": [1], "value": [10]}).to_parquet(data_source)

    data_target = bucket_root / "utdata" / "exported.parquet"

    with pytest.raises(FileNotFoundError):
        export_from_parqueteditor(
            data_source=str(data_source),
            data_target=str(data_target),
        )


def test_export_from_parqueteditor_existing_target(parquet_with_log):
    data_source, data_target, _ = parquet_with_log

    # Create target beforehand
    Path(data_target).parent.mkdir(parents=True, exist_ok=True)
    pd.DataFrame({"x": [1]}).to_parquet(data_target)

    with pytest.raises(FileExistsError):
        export_from_parqueteditor(
            data_source=data_source,
            data_target=data_target,
            force_overwrite=False,
        )


def test_export_from_parqueteditor_existing_processlog(parquet_with_log):
    data_source, data_target, _ = parquet_with_log

    # Pre-create exported process log
    export_log_path = get_export_log_path(Path(data_target))
    export_log_path.parent.mkdir(parents=True, exist_ok=True)
    export_log_path.write_text("existing log")

    with pytest.raises(FileExistsError):
        export_from_parqueteditor(
            data_source=data_source,
            data_target=data_target,
            force_overwrite=False,
        )


def _find_parquet_callback(
    editor: ParquetEditor, component_id: str, prop: str
) -> Callable[..., Any]:
    prefix = f"{editor.module_number}-"
    for key, entry in GLOBAL_CALLBACK_MAP.items():
        if "callback" not in entry or prefix not in key:
            continue
        if {"id": component_id, "property": prop} in entry["inputs"]:
            return cast(Callable[..., Any], entry["callback"].__wrapped__)
    raise LookupError(
        f"No callback in module {editor.module_number} listening to {component_id}.{prop}"
    )


def _make_editor(tmp_path: Path) -> tuple[ParquetEditor, Path]:
    os.environ["DAPLA_USER"] = "tester"
    VariableSelectorOption("id")
    inndata_dir = tmp_path / "buckets" / "testbucket" / "inndata"
    inndata_dir.mkdir(parents=True)
    data_source = inndata_dir / "source.parquet"
    pd.DataFrame({"id": [1, 2], "value": [10, 40]}).to_parquet(data_source)
    editor = ParquetEditor(
        statistics_name="TestStat",
        id_vars=["id"],
        data_source=str(data_source),
        data_period="2024",
    )
    return editor, data_source


def test_cancel_and_close_revert_unconfirmed_edit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    editor, data_source = _make_editor(tmp_path)
    num = editor.module_number

    load_cb = _find_parquet_callback(editor, "var-id", "value")
    capture_cb = _find_parquet_callback(
        editor, f"{num}-parqueteditor-table", "cellValueChanged"
    )
    cancel_cb = _find_parquet_callback(editor, f"{num}-cancel-edit", "n_clicks")
    confirm_cb = _find_parquet_callback(editor, f"{num}-confirm-edit", "n_clicks")

    row_data, _, table_data = load_cb("1")
    assert row_data == table_data
    assert table_data == [{"id": 1, "value": 10}, {"id": 2, "value": 40}]

    # Edit A (10) -> B (20), then close the modal window without confirming
    unconfirmed_edit = {
        "rowIndex": 0,
        "rowId": "0",
        "data": {"id": 1, "value": 20},
        "oldValue": 10,
        "value": 20,
        "colId": "value",
        "timestamp": 1764168184878,
    }
    pending, is_open, _, _ = capture_cb([unconfirmed_edit])
    assert is_open is True

    # Opening the modal must not trigger a revert
    monkeypatch.setattr(
        "ssb_dash_framework.modules.parquet_editor.ctx",
        SimpleNamespace(triggered_id=f"{num}-reason-modal"),
    )
    with pytest.raises(PreventUpdate):
        cancel_cb(None, True, pending, table_data)

    # Dismissing the modal (is_open -> False) reverts rowData to A (10) and clears pending_edit
    is_open_after, restored_rows, cleared_pending = cancel_cb(
        None, False, pending, table_data
    )
    assert is_open_after is False
    assert restored_rows == [{"id": 1, "value": 10}, {"id": 2, "value": 40}]
    assert cleared_pending is None
    assert not editor.log_filepath.exists()

    # Subsequent edit on the same cell starts from restored A (10) -> C (30) and is confirmed
    confirmed_edit = {
        "rowIndex": 0,
        "rowId": "0",
        "data": {"id": 1, "value": 30},
        "oldValue": restored_rows[0]["value"],
        "value": 30,
        "colId": "value",
        "timestamp": 1764168185000,
    }
    pending, _, _, _ = capture_cb([confirmed_edit])
    monkeypatch.setattr(
        "ssb_dash_framework.modules.parquet_editor.ctx",
        SimpleNamespace(triggered_id=f"{num}-confirm-edit"),
    )
    is_open_after, _, updated_table_data, cleared_pending = confirm_cb(
        1, 0, pending, "REVIEW", "Valid change", [], table_data, "1"
    )
    assert is_open_after is False
    assert cleared_pending is None
    assert updated_table_data == [{"id": 1, "value": 30}, {"id": 2, "value": 40}]

    # Modal closing right after confirmation must NOT revert the confirmed change
    monkeypatch.setattr(
        "ssb_dash_framework.modules.parquet_editor.ctx",
        SimpleNamespace(triggered_id=f"{num}-reason-modal"),
    )
    with pytest.raises(PreventUpdate):
        cancel_cb(None, False, cleared_pending, updated_table_data)

    # Clicking Cancel button on a later edit reverts to confirmed C (30), not initial A (10)
    later_edit = {
        "rowIndex": 0,
        "rowId": "0",
        "data": {"id": 1, "value": 99},
        "oldValue": 30,
        "value": 99,
        "colId": "value",
        "timestamp": 1764168186000,
    }
    pending, _, _, _ = capture_cb([later_edit])
    monkeypatch.setattr(
        "ssb_dash_framework.modules.parquet_editor.ctx",
        SimpleNamespace(triggered_id=f"{num}-cancel-edit"),
    )
    is_open_after, restored_rows, cleared_pending = cancel_cb(
        1, True, pending, updated_table_data
    )
    assert is_open_after is False
    assert restored_rows == [{"id": 1, "value": 30}, {"id": 2, "value": 40}]
    assert cleared_pending is None

    # Re-opening / applying edits from the log succeeds without Old value mismatch
    applied_df = apply_edits(data_source)
    assert applied_df.to_dict(orient="records") == [
        {"id": 1, "value": 30},
        {"id": 2, "value": 40},
    ]
