"""Checks that the configured backend serves the NSPEK testdata correctly."""

import tempfile
from pathlib import Path
from typing import Any

from dash.development.base_component import Component

from ssb_dash_framework import VariableSelectorConfig
from ssb_dash_framework import main_layout
from ssb_dash_framework.modules.nspek import Naeringsspesifikasjon
from ssb_dash_framework.modules.nspek import NspekControls
from ssb_dash_framework.modules.nspek import NspekControlView
from ssb_dash_framework.modules.nspek.nspek_dashboard import VIRKSOMHETSTYPE_LABELS
from ssb_dash_framework.modules.nspek.nspek_dashboard import NspekDashboard
from ssb_dash_framework.modules.nspek.nspek_dashboard import construct_sequence
from ssb_dash_framework.modules.nspek.nspek_dashboard import get_nspek_distribution_data
from ssb_dash_framework.modules.nspek.nspek_dashboard import get_nspek_kpis
from ssb_dash_framework.modules.nspek.nspek_utils import get_nspek_connection
from ssb_dash_framework.modules.nspek.nspek_utils import set_nspek_sqlite_connection
from ssb_dash_framework.setup.variableselector.time_unit import TimeUnit
from ssb_dash_framework.setup.variableselector.time_unit import TimeUnitType
from ssb_dash_framework_testdata.nspek import build_db

EXPECTED_TABLES = {
    "registrering",
    "v_registrering_versjon",
    "v_update_counts",
    "tema_virksomhet",
    "tema_balanse",
    "tema_resultat",
    "tema_resultat_hist",
    "tema_balanse_hist",
    "kommentarfelt_test_2",
    "kontroller",
    "kontrollutslag",
    "ssb_foretak",
    "tema_omloepsmiddel",
    "enhet_opplysninger",
    "mv_registrering_vtype",
}


def test_nspek_sqlite_seeding_and_connection() -> None:
    # 1. Create a temp sqlite file
    with tempfile.NamedTemporaryFile(suffix=".sqlite", delete=False) as tmp:
        db_path = Path(tmp.name)

    try:
        # 2. Seed it
        build_db.seed_sqlite(db_path)

        # 3. Configure the app's NSPEK connection to use SQLite
        set_nspek_sqlite_connection(str(db_path))

        # 4. Check tables are present via get_nspek_connection()
        with get_nspek_connection() as conn:
            available_tables = set(conn.list_tables())
            assert EXPECTED_TABLES <= available_tables

            # 5. Check we can query tables and verify data consistency
            reg_df = conn.table("registrering").execute()
            assert len(reg_df) == 100

            foretak_df = conn.table("ssb_foretak").execute()
            assert set(reg_df["orgnr"]).issubset(set(foretak_df["orgnr"]))
            unused_orgnrs = sorted(
                set(foretak_df["orgnr"]) - set(reg_df["orgnr"]) - {"979443137"}
            )
            assert unused_orgnrs == [
                "999000033",
                "999000034",
                "999000035",
                "999000036",
                "999000037",
            ]

            virk_df = conn.table("tema_virksomhet").execute()
            assert set(reg_df["sekvensnummer"]) == set(virk_df["sekvensnummer"])

            # Verify v_registrering_versjon counts and version numbers per (orgnr, aar)
            ver_df = conn.table("v_registrering_versjon").execute()
            assert len(ver_df) == len(reg_df)
            expected_counts = reg_df.groupby(["orgnr", "aar"])[
                "sekvensnummer"
            ].transform("count")
            merged_ver = reg_df.merge(ver_df, on=["orgnr", "aar", "sekvensnummer"])
            assert (
                merged_ver["antall_versjoner"] == expected_counts.loc[merged_ver.index]
            ).all()

            # Verify tema_balanse / tema_resultat vs _hist and v_update_counts
            bal_df = conn.table("tema_balanse").execute()
            res_df = conn.table("tema_resultat").execute()
            bal_hist_df = conn.table("tema_balanse_hist").execute()
            res_hist_df = conn.table("tema_resultat_hist").execute()
            upd_df = conn.table("v_update_counts").execute()

            bal_latest = (
                bal_hist_df.sort_values("hist_id")
                .groupby(["sekvensnummer", "felt"])
                .last()
                .reset_index()
            )
            bal_cmp = bal_df.merge(
                bal_latest,
                on=["sekvensnummer", "felt"],
                how="outer",
                suffixes=("_cur", "_hist"),
            )
            assert (bal_cmp["belop_cur"] == bal_cmp["belop_hist"]).all()

            res_latest = (
                res_hist_df.sort_values("hist_id")
                .groupby(["sekvensnummer", "felt"])
                .last()
                .reset_index()
            )
            res_cmp = res_df.merge(
                res_latest,
                on=["sekvensnummer", "felt"],
                how="outer",
                suffixes=("_cur", "_hist"),
            )
            assert (res_cmp["belop_cur"] == res_cmp["belop_hist"]).all()

            bal_edits = (
                bal_hist_df[bal_hist_df["process_type"] == "editering"]
                .groupby("sekvensnummer")
                .size()
            )
            res_edits = (
                res_hist_df[res_hist_df["process_type"] == "editering"]
                .groupby("sekvensnummer")
                .size()
            )
            for _, row in upd_df.iterrows():
                seq = row["sekvensnummer"]
                expected_edits = int(bal_edits.get(seq, 0)) + int(res_edits.get(seq, 0))
                assert int(row["antall_endringer"]) == expected_edits

            # Verify kontroller and kontrollutslag consistency with control engine
            kontroller_df = conn.table("kontroller").execute()
            utslag_df = conn.table("kontrollutslag").execute()
            assert len(kontroller_df) == 28
            for aar in [2024, 2025]:
                year_utslag = utslag_df[utslag_df["aar"] == aar]
                assert set(year_utslag["kontrollid"]) == set(
                    kontroller_df[kontroller_df["aar"] == aar]["kontrollid"]
                )
                # Ensure some sequences in each year have no control issues
                year_seqs = set(reg_df[reg_df["aar"] == aar]["sekvensnummer"])
                assert len(year_seqs - set(year_utslag["sekvensnummer"])) > 0

        # 6. Verify mv_registrering_vtype and distribution figure/table
        for aar in [2024, 2025]:
            dist_df = get_nspek_distribution_data(aar)
            assert int(dist_df["antall"].sum()) == 32
            assert set(dist_df["virksomhetstype"].fillna("null")) == set(
                VIRKSOMHETSTYPE_LABELS.keys()
            )
            fig = NspekDashboard.create_distribution_figure(None, dist_df)  # type: ignore[arg-type]
            assert len(fig.data) == len(VIRKSOMHETSTYPE_LABELS)
            assert {trace.name for trace in fig.data} == set(
                VIRKSOMHETSTYPE_LABELS.values()
            )
            table_div = NspekDashboard.create_distribution_table(None, dist_df)  # type: ignore[arg-type]
            assert table_div is not None

        # 7. Verify constructing the 5 unused units assigns negative sequence numbers (-1 to -5)
        for idx, orgnr in enumerate(unused_orgnrs, start=1):
            result = construct_sequence(orgnr=orgnr, aar=2024)
            assert result["status"] == "success"
            assert result["sekvensnummer"] == -idx

        kpis_2024 = get_nspek_kpis(2024)
        assert kpis_2024["antall_konstruerte"] == 5
        assert kpis_2024["antall_ske"] == 50
        assert kpis_2024["antall_totalt"] == 55

        # Empty constructed sequences (without balanse/resultat rows) are not in mv_registrering_vtype
        dist_2024_after = get_nspek_distribution_data(2024)
        assert int(dist_2024_after["antall"].sum()) == 32

        with get_nspek_connection() as conn:
            ver_after_df = conn.table("v_registrering_versjon").execute()
            assert set(
                ver_after_df[ver_after_df["orgnr"].isin(unused_orgnrs)]["sekvensnummer"]
            ) == {-1, -2, -3, -4, -5}

    finally:
        db_path.unlink(missing_ok=True)


def _collect_component_ids(node: Any) -> list[str]:
    ids: list[str] = []
    if isinstance(node, Component):
        comp_id = getattr(node, "id", None)
        if comp_id is not None:
            ids.append(str(comp_id))
        children = getattr(node, "children", None)
        if isinstance(children, (list, tuple)):
            for child in children:
                ids.extend(_collect_component_ids(child))
        elif children is not None:
            ids.extend(_collect_component_ids(children))
    elif isinstance(node, (list, tuple)):
        for item in node:
            ids.extend(_collect_component_ids(item))
    return ids


def test_nspek_multi_window_unique_ids() -> None:
    VariableSelectorConfig(
        time_units=TimeUnit(name="aar", frequency=TimeUnitType.YEAR),
        ident="ident",
        secondary_idents=["foretak", "tema"],
    )

    perioder = ["aar"]
    nspek = Naeringsspesifikasjon(time_units=perioder, db_user=None)
    assert nspek.desktop_window is True
    assert nspek.multi_window is True
    assert nspek.max_windows == 5
    assert len(nspek._pool_module_ids) == 5

    dashboard = NspekDashboard(time_units=perioder)
    control_view = NspekControlView(time_units=perioder, control_class=NspekControls)

    app_layout = main_layout(
        window_list=[nspek],
        tab_list=[dashboard, control_view],
        default_values={
            "aar": "2024",
            "ident": "999000002",
            "foretak": "999000002",
            "tema": "Resultat",
        },
    )

    all_ids = _collect_component_ids(app_layout)
    duplicates = [cid for cid in set(all_ids) if all_ids.count(cid) > 1]
    assert (
        not duplicates
    ), f"Duplicate component IDs found in NSPEK layout: {duplicates}"
    for slot_id in nspek._pool_module_ids:
        assert f"{slot_id}-window" in all_ids
        assert f"{slot_id}-window-mount-signal" in all_ids
        assert f"{slot_id}-lazy-body" in all_ids
        assert f"{slot_id}-lazy-extras" in all_ids

        # Verify lazy content and extra windows have unique IDs when mounted
        nspek.module_id = slot_id
        mounted_ids = _collect_component_ids(
            [nspek.layout(), *nspek.extra_desktop_windows()]
        )
        assert len(mounted_ids) == len(set(mounted_ids))
        assert f"{slot_id}-editeringslogg-window" in mounted_ids
        assert f"{slot_id}-kommentarer-window" in mounted_ids
        assert f"{slot_id}-generell-kommentar-historikk-window" in mounted_ids
    nspek.module_id = nspek.base_module_id
