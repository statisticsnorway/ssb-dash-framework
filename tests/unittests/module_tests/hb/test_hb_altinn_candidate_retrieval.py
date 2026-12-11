import pandas as pd
import pytest

from ssb_dash_framework.modules.hb.altinn_candidate_retrieval import (
    AltinnHBCandidateRetriever,
)


@pytest.mark.backends("sqlite")
def test_candidate_retriever_scopes_and_joins_selected_altinn_answers(
    db_backend: str,
) -> None:
    candidate_retriever = AltinnHBCandidateRetriever(
        configured_hb_form="RA-0187",
        hb_variable_to_feltsti={
            "selected_turnover": "/omsVirksomhetPerioden",
            "previous_turnover": "/omsForrigePerPrefill",
        },
    )

    candidate_records = candidate_retriever.retrieve_candidate_records(
        selected_hb_variable="selected_turnover",
        hb_comparison_periods=("2026-01", "2026-02"),
    )

    assert list(candidate_records.columns) == [
        "iso_periode",
        "skjema",
        "ident",
        "refnr",
        "feltsti",
        "feltnavn",
        "verdi",
        "dybde",
        "indeks",
    ]
    assert set(candidate_records["skjema"]) == {"RA-0187"}
    assert set(candidate_records["iso_periode"]) == {"2026-01", "2026-02"}
    assert set(candidate_records["feltsti"]) == {"/omsVirksomhetPerioden"}
    assert set(candidate_records["feltnavn"]) == {"omsVirksomhetPerioden"}
    assert candidate_records["refnr"].is_unique
    assert candidate_records.set_index("refnr")["verdi"].to_dict() == {
        "16c4acd51e66": "7778",
        "7c9b80ca17b7": "8436",
        "3fc844365862": "5216",
        "790bb5c36ec1": "3781",
        "1c63c55ef186": "8513",
        "4cde2791eef8": "5338",
        "0b9a79d6dedb": "4063",
    }


@pytest.mark.backends("sqlite")
def test_candidate_retriever_uses_selected_variable_feltsti_mapping(
    db_backend: str,
) -> None:
    candidate_retriever = AltinnHBCandidateRetriever(
        configured_hb_form="RA-0187",
        hb_variable_to_feltsti={
            "selected_turnover": "/omsVirksomhetPerioden",
            "previous_turnover": "/omsForrigePerPrefill",
        },
    )

    candidate_records = candidate_retriever.retrieve_candidate_records(
        selected_hb_variable="previous_turnover",
        hb_comparison_periods=("2026-01", "2026-02"),
    )

    assert isinstance(candidate_records, pd.DataFrame)
    assert set(candidate_records["feltsti"]) == {"/omsForrigePerPrefill"}
    assert candidate_records.set_index("refnr")["verdi"].to_dict() == {
        "16c4acd51e66": "8861",
        "7c9b80ca17b7": "8861",
        "3fc844365862": "5685",
        "790bb5c36ec1": "3777",
        "1c63c55ef186": "8436",
        "4cde2791eef8": "5216",
        "0b9a79d6dedb": "3781",
    }


@pytest.mark.parametrize(
    "hb_comparison_periods",
    [("2024", " "), ("2024", "2024")],
)
def test_candidate_retriever_rejects_invalid_comparison_period_pairs(
    hb_comparison_periods: tuple[str, str],
) -> None:
    candidate_retriever = AltinnHBCandidateRetriever(
        configured_hb_form="RA-0187",
        hb_variable_to_feltsti={"turnover": "/turnover"},
    )

    with pytest.raises(
        ValueError,
        match="hb_comparison_periods must contain two distinct non-empty",
    ):
        candidate_retriever.retrieve_candidate_records(
            selected_hb_variable="turnover",
            hb_comparison_periods=hb_comparison_periods,
        )
