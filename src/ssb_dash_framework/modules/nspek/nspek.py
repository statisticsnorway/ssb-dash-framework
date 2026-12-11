import logging
import os
import re
import time
from pathlib import Path
from typing import ClassVar

import dash_bootstrap_components as dbc
import ibis
import pandas as pd
from dash import callback
from dash import clientside_callback
from dash import ctx
from dash import dcc
from dash import html
from dash import no_update
from dash.dependencies import Input
from dash.dependencies import Output
from dash.dependencies import State
from dash.exceptions import PreventUpdate
from dash_ag_grid import AgGrid
from dash_iconify import DashIconify
from ibis import _
from pandas.core.frame import DataFrame


from ...setup.variableselector import VariableSelector
from ...utils import ModuleBase
from ...utils.alert_handler import create_alert
from ...utils.desktop_windows import desktop_window as create_desktop_window
from .nspek_control_engine import run_all_controls_for_sekvensnummer
from .nspek_control_engine import run_controls_changed_fields_for_sekvensnummer
from .nspek_controls import NspekControls
from .nspek_utils import get_nspek_connection
from .nspek_utils import set_nspek_connection


ibis.options.interactive = True
logger = logging.getLogger(__name__)

WRITE_ENABLED_DB_USERS = {
    "nspek-developers@dapla-group-sa-p-ye.iam",
    "strukt-naering-developers@dapla-group-sa-p-ye.iam",
    "forskteknar-narin-developers@dapla-group-sa-p-ye.iam",
    "speshelse-developers@dapla-group-sa-p-ye.iam",
    "finmark-developers@dapla-group-sa-p-ye.iam",
    "uh-tjenester-developers@dapla-group-sa-p-ye.iam",
    "off-fin-developers@dapla-group-sa-p-ye.iam",
    "skatt-naering-developers@dapla-group-sa-p-ye.iam",
}

virksomhetsinfo_variabler = [
    "virksomhetstype",
    "regeltypeForAarsregnskap",
    "regnskapspliktstype",
    "start",
    "slutt",
]

BALANSE_STRUCTURE = {
    "eiendeler": {
        "anleggsmidler": (1000, 1399),
        "omløpsmidler": (1400, 1999),
    },
    "egenkapital_og_gjeld": {
        "egenkapital": (2000, 2099),
        "langsiktig gjeld": (2100, 2299),
        "kortsiktig gjeld": (2300, 2999),
    },
}

RESULTAT_STRUCTURE = {
    "driftsinntekter": {
        "salgsinntekter": (3000, 3399),
        "andre driftsinntekter": (3400, 3999),
    },
    "driftskostnader": {
        "varekostnader": (4000, 4999),
        "lønn og kostnader til ansatte": (5000, 5999),
        "andre driftskostnader": (6000, 7999),
    },
    "finansposter og skattekostnad": {
        "finansinntekter": (8000, 8099),
        "finanskostnader": (8100, 8299),
        "resultatkomponent for IFRS foretak": (8900, 8999),
        "skattekostnader": (8300, 8899),
    },
}

NEGATIVE_ACCOUNTS = {
    "2010",
    "2080",
    "3300",
    "4995",
    "6751",
    "6998",
    "7099",
    "8322",
    "8324",
}


def get_post_number(post: pd.Series) -> pd.Series:
    """Returnerer den numeriske delen av postidentifikatoren."""
    return pd.to_numeric(
        post.astype(str).str.extract(
            r"^(\d+(?:\.\d+)?)",
            expand=False,
        ),
        errors="coerce",
    )


def add_ui_sums(df: pd.DataFrame, structure: dict) -> pd.DataFrame:
    """Adds UI sum rows used for display aggregation in AG Grid.

    Example use: add_ui_sums(df, RESULTAT_STRUCTURE)
    """
    df = df.copy()

    if "post" not in df.columns or "verdi" not in df.columns:
        return df

    df["post"] = df["post"].astype(str)

    post_numeric = get_post_number(df["post"])

    df_numeric = df.loc[post_numeric.notna()].copy()
    df_numeric["post_int"] = post_numeric.loc[post_numeric.notna()].astype(int)

    def apply_sign(row):
        return -1 if row["post"] in NEGATIVE_ACCOUNTS else 1

    df_numeric["sign"] = df_numeric.apply(apply_sign, axis=1)

    ui_sum_rows = {}

    for _, subgroups in structure.items():
        for label, (start, end) in subgroups.items():
            subset = df_numeric[df_numeric["post_int"].between(start, end)]

            if subset.empty:
                continue

            value = (subset["verdi"].fillna(0) * subset["sign"]).sum()

            ui_sum_rows[f"UI_SUM_{start}_{end}"] = {
                "beskrivelse": f"SUM forslag for {label}",
                "post": f"UI_SUM_{start}_{end}",
                "verdi": value,
                "verdi_compare": None,
                "diff": None,
                "sekvensnummer": None,
                "is_ui_sum": True,
            }

    if structure is RESULTAT_STRUCTURE:
        driftsinntekter = (
            ui_sum_rows["UI_SUM_3000_3399"]["verdi"]
            + ui_sum_rows["UI_SUM_3400_3999"]["verdi"]
        )

        driftskostnader = (
            ui_sum_rows["UI_SUM_4000_4999"]["verdi"]
            + ui_sum_rows["UI_SUM_5000_5999"]["verdi"]
            + ui_sum_rows["UI_SUM_6000_7999"]["verdi"]
        )

        finansposter_og_skattekostnad = (
            ui_sum_rows["UI_SUM_8000_8099"]["verdi"]
            - ui_sum_rows["UI_SUM_8100_8299"]["verdi"]
            - ui_sum_rows["UI_SUM_8300_8899"]["verdi"]
        )

        ui_sum_rows["UI_SUM_3000_3999"] = {
            "beskrivelse": "SUM forslag for driftsinntekter",
            "post": "UI_SUM_3000_3999",
            "verdi": driftsinntekter,
            "verdi_compare": None,
            "diff": None,
            "sekvensnummer": None,
            "is_ui_sum": True,
        }

        ui_sum_rows["UI_SUM_4000_7999"] = {
            "beskrivelse": "SUM forslag for driftskostnader",
            "post": "UI_SUM_4000_7999",
            "verdi": driftskostnader,
            "verdi_compare": None,
            "diff": None,
            "sekvensnummer": None,
            "is_ui_sum": True,
        }

        ui_sum_rows["UI_SUM_8000_8899"] = {
            "beskrivelse": "SUM forslag for finansposter og skattekostnad",
            "post": "UI_SUM_8000_8899",
            "verdi": finansposter_og_skattekostnad,
            "verdi_compare": None,
            "diff": None,
            "sekvensnummer": None,
            "is_ui_sum": True,
        }

        aarsresultat = (
            ui_sum_rows["UI_SUM_3000_3999"]["verdi"]
            - ui_sum_rows["UI_SUM_4000_7999"]["verdi"]
            + ui_sum_rows["UI_SUM_8000_8099"]["verdi"]
            - ui_sum_rows["UI_SUM_8100_8299"]["verdi"]
            - ui_sum_rows["UI_SUM_8300_8899"]["verdi"]
        )

        ui_sum_rows["UI_SUM_3000_8899"] = {
            "beskrivelse": "SUM forslag for årsresultat",
            "post": "UI_SUM_3000_8999",
            "verdi": aarsresultat,
            "verdi_compare": None,
            "diff": None,
            "sekvensnummer": None,
            "is_ui_sum": True,
        }

        totalresultat = (
            ui_sum_rows["UI_SUM_3000_3999"]["verdi"]
            - ui_sum_rows["UI_SUM_4000_7999"]["verdi"]
            + ui_sum_rows["UI_SUM_8000_8099"]["verdi"]
            - ui_sum_rows["UI_SUM_8100_8299"]["verdi"]
            - ui_sum_rows["UI_SUM_8300_8899"]["verdi"]
            + ui_sum_rows["UI_SUM_8900_8999"]["verdi"]
        )

        ui_sum_rows["UI_SUM_3000_8999"] = {
            "beskrivelse": "SUM forslag for totalresultat",
            "post": "UI_SUM_3000_8999",
            "verdi": totalresultat,
            "verdi_compare": None,
            "diff": None,
            "sekvensnummer": None,
            "is_ui_sum": True,
        }

    if structure is BALANSE_STRUCTURE:
        eiendeler = (
            ui_sum_rows["UI_SUM_1000_1399"]["verdi"]
            + ui_sum_rows["UI_SUM_1400_1999"]["verdi"]
        )

        egenkapital_og_gjeld = (
            ui_sum_rows["UI_SUM_2000_2099"]["verdi"]
            + ui_sum_rows["UI_SUM_2100_2299"]["verdi"]
            + ui_sum_rows["UI_SUM_2300_2999"]["verdi"]
        )

        ui_sum_rows["UI_SUM_1000_1999"] = {
            "beskrivelse": "SUM forslag for eiendeler",
            "post": "UI_SUM_1000_1999",
            "verdi": eiendeler,
            "verdi_compare": None,
            "diff": None,
            "sekvensnummer": None,
            "is_ui_sum": True,
        }

        ui_sum_rows["UI_SUM_2000_2999"] = {
            "beskrivelse": "SUM forslag for egenkapital og gjeld",
            "post": "UI_SUM_2000_2999",
            "verdi": egenkapital_og_gjeld,
            "verdi_compare": None,
            "diff": None,
            "sekvensnummer": None,
            "is_ui_sum": True,
        }

    insert_after_map = {
        "UI_SUM_1000_1399": "sumBalanseverdiForAnleggsmiddel",
        "UI_SUM_1400_1999": "sumBalanseverdiForOmloepsmiddel",
        "UI_SUM_1000_1999": "sumBalanseverdiForEiendel",
        "UI_SUM_2000_2099": "sumEgenkapital",
        "UI_SUM_2100_2299": "sumLangsiktigGjeld",
        "UI_SUM_2300_2999": "sumKortsiktigGjeld",
        "UI_SUM_2000_2999": "sumGjeldOgEgenkapital",
        # "UI_SUM_3000_3399": "3300",
        # "UI_SUM_3400_3999": "3911",
        # "UI_SUM_4000_4999": "4995",
        # "UI_SUM_5000_5999": "5950",
        # "UI_SUM_6000_7999": "7913",
        "UI_SUM_3000_3999": "sumDriftsinntekt",
        "UI_SUM_4000_7999": "sumDriftskostnad",
        "UI_SUM_8000_8099": "sumFinansinntekt",
        "UI_SUM_8100_8299": "sumFinanskostnad",
        "UI_SUM_8300_8899": "sumSkattekostnad",
        # "": "sumSkattekostnad",
        # "UI_SUM_8000_8899": "sumSkattekostnad",
        "UI_SUM_3000_8899": "aarsresultat",
        "UI_SUM_8900_8999": "sumResultatkomponentForIFRSForetak",
        "UI_SUM_3000_8999": "totalresultat",
    }

    new_rows = []

    for _, row in df.iterrows():
        new_rows.append(row.to_dict())

        post = row["post"]

        for ui_key, anchor_post in insert_after_map.items():
            if post == anchor_post and ui_key in ui_sum_rows:
                new_rows.append(ui_sum_rows[ui_key])

    for row in new_rows:
        if row.get("is_ui_sum") and row.get("verdi") == 0:
            row["verdi"] = None

    return pd.DataFrame(new_rows)


PETROLEUM_ORGNR = {
    "913905881",
    "914807077",
    "915419062",
    "916358857",
    "918110127",
    "918175334",
    "918500863",
    "918980946",
    "919160675",
    "921166753",
    "924186720",
    "927066440",
    "953133210",
    "975871932",
    "985224323",
    "988217867",
    "988400025",
    "989795848",
    "990888213",
    "991317155",
    "993787787",
    "995152142",
    "996739910",
    "996888177",
    "997015231",
    "998726441",
    "913561473",
    "914048990",
    "919886080",
    "977095239",
}

PETROLEUM_POSTS = {
    "1101",
    "1102",
    "1103",
    "1104",
    "1470",
    "2185",
    "2470",
    "3001",
    "3002",
    "3003",
    "3004",
    "3005",
    "3006",
    "3007",
    "3008",
    "3886",
    "4001",
    "4002",
    "4003",
    "4004",
    "4007",
    "4008",
    "6001",
    "6002",
    "6004",
    "6051",
    "6052",
    "6053",
    "6054",
    "6110",
    "6120",
    "6130",
    "6140",
    "6350",
    "6750",
    "6751",
    "6752",
    "7501",
    "7502",
    "7503",
    "7650",
    "7651",
    "7701",
    "7886",
    "8054",
    "8059",
    "8075",
    "8120",
    "8154",
    "8159",
    "8175",
}


IFRS_RESULTAT_POSTS = {
    "8901.1",
    "8901.2",
    "8901.3",
    "8901.4",
    "8901.5",
    "8902.1",
    "8902.2",
    "8902.3",
    "8902.4",
    "8909.1",
    "8909.2",
}


def apply_ifrs_filter(df: pd.DataFrame, toggle_ifrs: list[str] | None) -> pd.DataFrame:
    """Filters IFRS-related resultatkomponent rows (IFRS_RESULTAT_POSTS, section header, and UI sum) based on user toggle in UI checkbox.

    Example use: apply_ifrs_filter(df, ["show_ifrs"])
    """
    if "show_ifrs" in (toggle_ifrs or []):
        return df

    hide_posts = IFRS_RESULTAT_POSTS
    is_ifrs_post = df["post"].astype(str).isin(hide_posts)

    return df[~(is_ifrs_post)].copy()


def apply_petroleum_filter(
    df: pd.DataFrame, orgnr: str, toggle_petroleum: list[str]
) -> pd.DataFrame:
    """Filters petroleum-related rows (PETROLEUM_POSTS) based on orgnr (PETROLEUM_ORGNR) and user toggle i UI checkbox.

    Example use: apply_petroleum_filter(df, "979443137", ["show_petroleum"])
    """
    if "show_petroleum" in (toggle_petroleum or []):
        return df

    return df[~df["post"].astype(str).isin(PETROLEUM_POSTS)].copy()


def apply_blank_filter(df: pd.DataFrame, toggle_blank: list[str]) -> pd.DataFrame:
    """Removes or retains rows with blank values and header/subheader row depending on UI toggle state in checkbox.

    Example use: apply_blank_filter(df, ["show_blank"])
    """
    if "show_blank" in (toggle_blank or []):
        return df

    if "verdi_compare" not in df.columns:
        df["verdi_compare"] = pd.NA

    keep_rows = (
        df["verdi"].notna()
        | df["verdi_compare"].notna()
        | df["beskrivelse"].isin(
            [
                "",
                "Eiendeler",
                "Anleggsmidler",
                "Omløpsmidler",
                "Egenkapital og gjeld",
                "Egenkapital",
                "Langsiktig gjeld",
                "Kortsiktig gjeld",
                "Driftsinntekter",
                "Salgsinntekter",
                "Andre driftsinntekter ",
                "Driftskostnader",
                "Varekostnader",
                "Lønn og kostnader til ansatte",
                "Andre driftskostnader",
                "Finansposter og skattekostnad",
                "Finansinntekter",
                "Finanskostnader",
                "Skattekostnader",
                "Resultatkomponent for IFRS foretak",
            ]
        )
        | df["beskrivelse"].str.startswith("SUM", na=False)
    )

    return df.loc[keep_rows].copy()


TYPE_REGNSKAP_TABLE = {
    "registrering": {
        "database": "nspek_core",
        "table": "registrering",
    },
    "v_registrering_versjon": {
        "database": "nspek_core",
        "table": "v_registrering_versjon",
    },
    "virksomhet": {
        "database": "virksomhet",
        "table": "tema_virksomhet",
    },
    "balanseregnskap": {
        "database": "balanseregnskap",
        "table": "tema_balanse",
    },
    "resultatregnskap": {
        "database": "resultatregnskap",
        "table": "tema_resultat",
    },
    "omloepsmidler": {
        "database": "omloepsmidler",
        "table": "tema_omloepsmiddel",
    },
    "enhet_opplysninger": {
        "database": "nspek_core",
        "table": "enhet_opplysninger",
    },
}


def get_versions(conn, ident: str, aar: str) -> pd.DataFrame:
    """Fetch and return pandas dataframe containing all sekvensnummer sorted by versjon_nr from nspek_core view v_registrering_versjon.

    Example use: get_versions(conn, "979443137", "2024")
    """
    config = TYPE_REGNSKAP_TABLE["v_registrering_versjon"]

    t = conn.table(config["table"], database=config["database"])

    df = (
        t.filter((_.orgnr == ident) & (_.aar == int(aar)))
        .order_by(_.versjon_nr)
        .select(_.sekvensnummer, _.versjon_nr, _.antall_versjoner, _.dato_mottatt)
        .execute()
    )

    df["label"] = (
        "v"
        + df["versjon_nr"].astype(str)
        # + " – "
        # + pd.to_datetime(df["dato_mottatt"], format="ISO8601", utc=True).dt.strftime("%Y-%m-%d %H:%M")
    )

    return df


def get_virksomhetsinfo(
    conn, variables_to_fetch: list, ident: str, aar: str, sekvensnummer: int
) -> pd.DataFrame:
    """Fetch and return pandas dataframe containing virksomhetsinfo from nspek files for specified variables for a unit.

    Example use: get_virksomhetsinfo(conn, virksomhetsinfo_variabler, "979443137", "2024", 2291859)
    """
    config = TYPE_REGNSKAP_TABLE["virksomhet"]

    t = conn.table(config["table"], database=config["database"])
    t = t.filter(_.sekvensnummer == sekvensnummer)
    filtered = t.filter(t["felt"].isin(variables_to_fetch)).select(
        ["felt", "char_verdi"]
    )
    df = filtered.execute()

    return df


def get_skjoennslignet(conn, sekvensnummer: int) -> pd.DataFrame:
    """Fetch and return pandas dataframe containing virksomhetsinfo from nspek files for specified variables for a unit.

    Example use: get_skjoennslignet(self.conn, 2291859)
    """
    config = TYPE_REGNSKAP_TABLE["enhet_opplysninger"]

    t = conn.table(config["table"], database=config["database"])
    t = t.filter(_.sekvensnummer == sekvensnummer)
    filtered = t.filter(_.opplysning == "skjoennslignet").select(["opplysning"])
    df = filtered.execute()

    return df


def get_konstruert(conn, sekvensnummer: int) -> pd.DataFrame:
    """Fetch and return registration rows constructed for the specified sequence.

    Example use: get_konstruert(self.conn, 2291859)
    """
    config = TYPE_REGNSKAP_TABLE["registrering"]

    t = conn.table(
        config["table"],
        database=config["database"],
    )
    filtered = t.filter((t.sekvensnummer == sekvensnummer) & (t.kilde == "K")).select(
        ["kilde"]
    )
    df = filtered.execute()

    return df


def get_bof_database_path() -> Path:
    """Find the available BOF database."""
    import os

    database_paths = [
        Path("/buckets/shared/vof/oracle-hns/ssb_foretak.db"),
        Path("/buckets/delt-oracle-hns/ssb_foretak.db"),
    ]
    if "SSB_FORETAK_DB_PATH" in os.environ:
        database_paths.insert(0, Path(os.environ["SSB_FORETAK_DB_PATH"]))

    for database_path in database_paths:
        if database_path.exists():
            return database_path

    raise FileNotFoundError(
        "Fant ikke ssb_foretak.db. Sjekket følgende filbaner: "
        f"{', '.join(str(path) for path in database_paths)}"
    )


def orgnr_exists_in_bof(orgnr: str) -> bool:
    """Checks if organisation exists in BOF registry.

    Example use: orgnr_exists_in_bof("979443137")
    """
    try:
        db_path = get_bof_database_path()

        conn = ibis.sqlite.connect(str(db_path))
        t = conn.table("ssb_foretak")

        df = t.filter(_.orgnr == orgnr).limit(1).execute()

        return not df.empty

    except Exception as e:
        logger.error(f"BOF lookup feilet: {e}")
        return True


def get_bofinfo(ident: str, aar: str) -> pd.DataFrame:
    """Fetch and return BOF info for a given orgnr."""
    year = str(aar)

    bof_base_paths = [
        "/buckets/shared/vof",
        "/buckets/delt-situttak",
    ]

    parquet_paths = []

    for base_path in bof_base_paths:
        if base_path == "/buckets/shared/vof":
            parquet_base = (
                f"{base_path}/situttak/vof-aarsfil_data/klargjorte-data/parquet"
            )
        else:
            parquet_base = f"{base_path}/vof-aarsfil_data/klargjorte-data/parquet"

        parquet_paths.extend(
            [
                f"{parquet_base}/vof-aarsfil_p{year}_v1.parquet",
                f"{parquet_base}/vof-aarsfil-forelopig_p{year}_v1.parquet",
            ]
        )

    rename_map = {
        "org_nr": "orgnr",
        "navn": "navn",
        "org_form": "org_form",
        "sn2025_1": "sn2025_1",
        "nace1_sn07": "sn07_1",
        "reg_type": "sf_type",
        "fkommune": "f_kommunenr",
        "status": "statuskode",
        "syss": "sysselsatte",
        "sektor_2014": "sektor_2014",
        "undersektor_2014": "undersektor_2014",
    }

    expected_columns = [
        "orgnr",
        "navn",
        "org_form",
        "sn2025_1",
        "sn07_1",
        "sf_type",
        "f_kommunenr",
        "statuskode",
        "sysselsatte",
        "sektor_2014",
        "undersektor_2014",
    ]

    for path in parquet_paths:
        if not Path(path).exists():
            continue

        try:
            conn = ibis.duckdb.connect()
            t = conn.read_parquet(path)

            df = t.filter(_.org_nr == str(ident)).execute()

            if df.empty:
                continue

            df = df.rename(columns=rename_map)

            for col in expected_columns:
                if col not in df.columns:
                    df[col] = ""

            return df[expected_columns]

        except Exception:
            logger.exception("Failed reading parquet %s", path)

    # SQLite fallback paths
    sqlite_paths = []
    try:
        db_path = get_bof_database_path()
        sqlite_paths.append(db_path)
    except Exception:
        pass

    for p in [
        Path("/buckets/shared/vof/oracle-hns/ssb_foretak.db"),
        Path("/buckets/delt-oracle-hns/ssb_foretak.db"),
    ]:
        if p not in sqlite_paths:
            sqlite_paths.append(p)

    for sqlite_path in sqlite_paths:
        if not sqlite_path.exists():
            continue

        try:
            conn = ibis.sqlite.connect(str(sqlite_path))
            t = conn.table("ssb_foretak")

            df = t.filter(_.orgnr == ident).execute()

            if df.empty:
                continue

            for col in expected_columns:
                if col not in df.columns:
                    df[col] = ""

            return df[expected_columns]

        except Exception:
            logger.exception(
                "Failed reading sqlite fallback %s",
                sqlite_path,
            )

    # Application database fallback (useful for dev/testing with sqlite seed)
    try:
        with get_nspek_connection() as conn:
            if "ssb_foretak" in conn.list_tables():
                t = conn.table("ssb_foretak")
                df = t.filter(_.orgnr == ident).execute()

                if not df.empty:
                    for col in expected_columns:
                        if col not in df.columns:
                            df[col] = ""
                    return df[expected_columns]
    except Exception:
        logger.exception("Failed reading from application database fallback")

    return pd.DataFrame(columns=expected_columns)


def get_value(series) -> str:
    """Return first value or empty string if no match."""
    return "" if series.empty else str(series.iloc[0])


def post_description_data(regnskapstype: str) -> DataFrame:
    """Returns a pandas dataframe with the npspek posts and their names.

    Example use: post_description_data("balanseregnskap")
    """
    base_path = Path(__file__).parent

    if regnskapstype == "balanseregnskap":
        poster = "nspek_balanseposter"
    elif regnskapstype == "resultatregnskap":
        poster = "nspek_resultatposter"
    elif regnskapstype == "omloepsmidler":
        poster = "nspek_omloepsmidler"

    post_file_path = base_path / f"{poster}.csv"

    df = pd.read_csv(
        f"{post_file_path}", dtype={"felt": "string"}, keep_default_na=False
    )

    return df[["tekst", "felt"]]


def feltkommentar_ikon_column():
    return {
        "field": "har_feltkommentar",
        "headerName": "",
        "width": 60,
        "sortable": False,
        "filter": False,
        "resizable": False,
        "pinned": "right",
        "tooltipField": "feltkommentar_tooltip",
        "cellRenderer": "feltkommentarIcon",
    }


def build_column_defs(
    sekvens_compare=None,
    can_write=True,
):

    columns = ["beskrivelse", "post", "verdi", "verdi_compare", "diff", "sekvensnummer"]

    if not sekvens_compare:
        columns = [c for c in columns if c not in ["verdi_compare", "diff"]]

    header_rows: list[str] = [
        "Eiendeler",
        "SUM Eiendeler",
        "SUM forslag for eiendeler",
        "Egenkapital og gjeld",
        "SUM Egenkapital og gjeld",
        "SUM forslag for egenkapital og gjeld",
        "Driftsinntekter",
        "SUM Driftsinntekter",
        "SUM forslag for driftsinntekter",
        "Driftskostnader",
        "SUM Driftskostnader",
        "SUM forslag for driftskostnader",
        "Finansposter og skattekostnad",
        "SUM Finansposter og skattekostnad",
        "SUM forslag for finansposter og skattekostnad",
        "SUM Årsresultat",
        "SUM forslag for årsresultat",
        "Resultatkomponent for IFRS foretak",
        "SUM Resultatkomponent for IFRS foretak",
        "SUM forslag for resultatkomponent for IFRS foretak",
        "SUM Totalresultat",
        "SUM forslag for totalresultat",
    ]

    subheader_rows: list[str] = [
        "Anleggsmidler",
        "SUM Anleggsmidler",
        "SUM forslag for anleggsmidler",
        "SUM Omløpsmidler",
        "Omløpsmidler",
        "SUM forslag for omløpsmidler",
        "Egenkapital",
        "SUM Egenkapital",
        "SUM forslag for egenkapital",
        "Langsiktig gjeld",
        "SUM Langsiktig gjeld",
        "SUM forslag for langsiktig gjeld",
        "Kortsiktig gjeld",
        "SUM Kortsiktig gjeld",
        "SUM forslag for kortsiktig gjeld",
        "Salgsinntekter",
        "SUM Salgsinntekter",
        "SUM forslag for salgsinntekter",
        "Andre driftsinntekter ",
        "SUM Andre driftsinntekter",
        "SUM forslag for andre driftsinntekter",
        "Varekostnader",
        "SUM Varekostnader",
        "SUM forslag for varekostnader",
        "Lønn og kostnader til ansatte",
        "SUM Lønn og kostnader til ansatte",
        "SUM forslag for lønn og kostnader til ansatte",
        "Andre driftskostnader",
        "SUM Andre driftskostnader",
        "SUM forslag for andre driftskostnader",
        "Finansinntekter",
        "SUM Finansinntekter",
        "SUM forslag for finansinntekter",
        "Finanskostnader",
        "SUM Finanskostnader",
        "SUM forslag for finanskostnader",
        "Skattekostnader",
        "SUM Skattekostnader",
        "SUM forslag for skattekostnader",
    ]

    column_defs = [
        {
            "field": col,
            "headerName": col,
            "sortable": False,
            "resizable": True,
            "filter": True,
            "hide": col == "sekvensnummer",
            "editable": col == "verdi" and can_write,
            "width": (430 if col == "beskrivelse" else 90 if col == "post" else None),
            "flex": (None if col in ["beskrivelse", "post"] else 2),
            "valueFormatter": {
                "function": (
                    "params.value == null ? '' : params.value.toLocaleString('no-NO')"
                    if col in ["verdi", "verdi_compare", "diff"]
                    else None
                )
            },
            "cellStyle": {
                "styleConditions": [
                    {
                        "condition": "params.colDef.field === 'diff' && params.value > 0",
                        "style": {
                            # "backgroundColor": "#e8f5e9",
                            "color": "#1A9D49",
                            "fontWeight": "bold",
                            "textAlign": "right",
                            "paddingRight": "10px",
                        },
                    },
                    {
                        "condition": "params.colDef.field === 'diff' && params.value < 0",
                        "style": {
                            # "backgroundColor": "#ffebee",
                            "color": "#DC3400",
                            "fontWeight": "bold",
                            "textAlign": "right",
                            "paddingRight": "10px",
                        },
                    },
                    {
                        "condition": "['verdi','verdi_compare','diff'].includes(params.colDef.field)",
                        "style": {"textAlign": "right", "paddingRight": "10px"},
                    },
                    {
                        "condition": "params.data.beskrivelse && params.data.beskrivelse.startsWith('SUM') && ['verdi','verdi_compare','diff'].includes(params.colDef.field)",
                        "style": {
                            "fontWeight": "bold",
                            "textAlign": "right",
                            "paddingRight": "10px",
                        },
                    },
                    {
                        "condition": f"params.data && {header_rows}.includes(params.data.beskrivelse)",
                        "style": {"fontWeight": "bold"},
                    },
                    {
                        "condition": f"params.data && {subheader_rows}.includes(params.data.beskrivelse) && params.colDef.field === 'beskrivelse'",
                        "style": {"fontWeight": "bold", "paddingLeft": "30px"},
                    },
                    {
                        "condition": f"params.data && {subheader_rows}.includes(params.data.beskrivelse) && params.colDef.field === 'post'",
                        "style": {"fontWeight": "bold"},
                    },
                    {
                        "condition": "params.colDef.field === 'beskrivelse'",
                        "style": {"paddingLeft": "50px"},
                    },
                ],
                "defaultStyle": {},
            },
        }
        for col in columns
    ]

    column_defs.append(feltkommentar_ikon_column())

    return column_defs


def build_varelager_column_defs(
    sekvensnummer: int,
    sekvens_compare: int | None = None,
    compare_label: str | None = None,
):
    """Bygger kolonnedefinisjoner for varelager-gridet."""

    def numeric_column(field: str, header: str) -> dict:
        return {
            "field": field,
            "headerName": header,
            "flex": 2,
            "sortable": False,
            "resizable": True,
            "filter": True,
            "editable": False,
            "type": "numericColumn",
            "valueFormatter": {
                "function": (
                    "params.value == null ? '' : params.value.toLocaleString('no-NO')"
                )
            },
            "cellStyle": {
                "textAlign": "right",
                "paddingRight": "10px",
            },
        }

    columns = [
        {
            "field": "beskrivelse",
            "headerName": "Beskrivelse",
            "width": 320,
            "sortable": False,
            "resizable": True,
        },
    ]

    if sekvens_compare is None:
        columns.extend(
            [
                numeric_column(
                    "skattemessig_verdi",
                    "Skattemessig verdi",
                ),
                numeric_column(
                    "regnskapsmessig_verdi",
                    "Regnskapsmessig verdi",
                ),
            ]
        )

    else:
        columns.extend(
            [
                {
                    "headerName": "Gjeldende versjon",
                    "children": [
                        numeric_column(
                            "skattemessig_verdi",
                            "Skatt",
                        ),
                        numeric_column(
                            "regnskapsmessig_verdi",
                            "Regnskap",
                        ),
                    ],
                },
                {
                    "headerName": (
                        f"Sammenlignet med {compare_label.split()[0]}"
                        if compare_label
                        else f"Sammenlignet med {sekvens_compare}"
                    ),
                    "children": [
                        numeric_column(
                            "skattemessig_verdi_compare",
                            "Skatt",
                        ),
                        numeric_column(
                            "regnskapsmessig_verdi_compare",
                            "Regnskap",
                        ),
                    ],
                },
                {
                    "headerName": "Endring",
                    "children": [
                        numeric_column(
                            "diff_skattemessig",
                            "Skatt",
                        ),
                        numeric_column(
                            "diff_regnskapsmessig",
                            "Regnskap",
                        ),
                    ],
                },
            ]
        )

    return columns


def build_regnskap_dataframe(
    regnskapstype: str,
    structure,
    aar: str,
    orgnr_foretak: str,
    toggle_blank: list[str],
    sekvensnummer: int,
    sekvens_compare: int | None,
    toggle_petroleum: list[str],
    toggle_ifrs: list[str] | None = None,
) -> pd.DataFrame:
    """Henter og bygger dataframe for balanseregnskap eller resultatregnskap."""
    post_descriptions = post_description_data(regnskapstype)

    with get_nspek_connection() as conn:
        ident_data = fetch_data_by_orgnr(
            conn,
            regnskapstype,
            orgnr_foretak,
            aar,
            sekvensnummer,
        )

        comments = get_latest_field_comments(
            conn,
            orgnr_foretak,
        )

        if sekvens_compare:
            df_compare = fetch_data_by_orgnr(
                conn,
                regnskapstype,
                orgnr_foretak,
                aar,
                sekvens_compare,
            )
        else:
            df_compare = None

    # Sørg for samme datatype før merge
    post_descriptions = post_descriptions.copy()
    ident_data = ident_data.copy()

    post_descriptions["felt"] = post_descriptions["felt"].astype(str)

    ident_data["felt"] = ident_data["felt"].astype(str)

    # Bygg hoveddata
    df_main = post_descriptions.merge(
        ident_data,
        how="left",
        on="felt",
    )

    df_main["sekvensnummer"] = sekvensnummer

    df_main = df_main.rename(
        columns={
            "tekst": "beskrivelse",
            "felt": "post",
            "belop": "verdi",
        }
    )

    # Legg til sammenligningsdata
    if df_compare is not None:
        df_compare = df_compare.copy()

        df_compare["felt"] = df_compare["felt"].astype(str)

        df_compare = df_compare.rename(
            columns={
                "tekst": "beskrivelse",
                "felt": "post",
                "belop": "verdi_compare",
            }
        )

        df = df_main.merge(
            df_compare,
            on="post",
            how="left",
        )

        verdi = df["verdi"]
        verdi_compare = df["verdi_compare"]

        df["diff"] = (verdi.fillna(0) - verdi_compare.fillna(0)).where(
            ~(verdi.isna() & verdi_compare.isna())
        )

    else:
        df = df_main

    # Legg til UI-summer og filtre
    df = add_ui_sums(
        df,
        structure,
    )

    df = apply_blank_filter(
        df,
        toggle_blank,
    )

    df = apply_petroleum_filter(
        df,
        orgnr_foretak,
        toggle_petroleum,
    )

    if regnskapstype == "resultatregnskap":
        df = apply_ifrs_filter(
            df,
            toggle_ifrs,
        )

    # --------------------------------------------------
    # Feltkommentarer
    # --------------------------------------------------

    valid_comment_row = df["post"].fillna("").astype(str).ne("") & ~df[
        "is_ui_sum"
    ].astype("boolean").fillna(False)

    # Ikon kun på gyldige kommentarrader
    df["feltkommentar_ikon"] = valid_comment_row.map(lambda x: "💬" if x else "")

    # Selve kommentaren
    df["feltkommentar_tekst"] = df["post"].map(
        lambda x: comments.get(
            x,
            {},
        ).get(
            "kommentar",
            "",
        )
    )

    # Har raden en aktiv kommentar?
    df["har_feltkommentar"] = valid_comment_row & df["post"].isin(comments)

    # Tooltip
    df["feltkommentar_tooltip"] = df.apply(
        lambda r: (
            r["feltkommentar_tekst"]
            if r["har_feltkommentar"]
            else (
                "Klikk for å legge til feltkommentar"
                if valid_comment_row.loc[r.name]
                else ""
            )
        ),
        axis=1,
    )

    # Vis kun gyldige poster i gridet
    df["edit_post"] = df["post"]

    df["post"] = df["post"].where(
        df["post"].astype(str).str.fullmatch(r"\d+(?:\.\d+)?(?:_[A-Za-z0-9]+)?"),
        "",
    )

    return df


def fetch_varelager_values(
    orgnr_foretak: str,
    sekvensnummer: int,
) -> pd.DataFrame:
    """Henter og bygger skattemessige og regnskapsmessige varelagerverdier."""
    post_descriptions = post_description_data("omloepsmidler")
    post_descriptions["felt"] = post_descriptions["felt"].astype(str)

    with get_nspek_connection() as conn:
        ident_data = fetch_data_by_orgnr(
            conn,
            "omloepsmidler",
            orgnr_foretak,
            "",
            sekvensnummer,
            columns=["rad_sti", "felt", "belop", "char_verdi"],
        )

    if ident_data.empty:
        return pd.DataFrame(
            columns=[
                "felt",
                "skattemessig_verdi",
                "regnskapsmessig_verdi",
            ]
        )

    verdityper = (
        ident_data.loc[
            ident_data["felt"].eq("verditype"),
            ["rad_sti", "char_verdi"],
        ]
        .drop_duplicates(subset="rad_sti")
        .set_index("rad_sti")["char_verdi"]
    )

    belopsdata = ident_data.loc[
        ident_data["belop"].notna()
        & ident_data["felt"].isin(post_descriptions["felt"]),
        ["rad_sti", "felt", "belop"],
    ].copy()

    belopsdata["verditype"] = (
        belopsdata["rad_sti"].map(verdityper).fillna("skattemessigVerdi")
    )

    belopsdata["verditype"] = belopsdata["verditype"].replace(
        {
            "regnskapsmessigVerdi": "regnskapsmessig_verdi",
            "skattemessigVerdi": "skattemessig_verdi",
        }
    )

    belopsdata = belopsdata.dropna(subset=["verditype"])

    if belopsdata.empty:
        return pd.DataFrame(
            columns=[
                "felt",
                "skattemessig_verdi",
                "regnskapsmessig_verdi",
            ]
        )

    df_values = belopsdata.pivot(
        index="felt",
        columns="verditype",
        values="belop",
    ).reset_index()

    for column in ["skattemessig_verdi", "regnskapsmessig_verdi"]:
        if column not in df_values.columns:
            df_values[column] = None

    return df_values[
        [
            "felt",
            "skattemessig_verdi",
            "regnskapsmessig_verdi",
        ]
    ]


def build_varelager_dataframe(
    orgnr_foretak: str,
    sekvensnummer: int,
    sekvens_compare: int | None = None,
) -> pd.DataFrame:
    """Henter og bygger dataframe for varelager/omløpsmidler."""
    post_descriptions = post_description_data("omloepsmidler").copy()
    post_descriptions["felt"] = post_descriptions["felt"].astype(str)

    # Valgt sekvens
    df_main = fetch_varelager_values(
        orgnr_foretak,
        sekvensnummer,
    )

    df = post_descriptions.merge(
        df_main,
        on="felt",
        how="left",
    )

    df["sekvensnummer"] = sekvensnummer

    # Sammenligningssekvens
    if sekvens_compare is not None:
        df_compare = fetch_varelager_values(
            orgnr_foretak,
            sekvens_compare,
        )

        df_compare = df_compare.rename(
            columns={
                "skattemessig_verdi": "skattemessig_verdi_compare",
                "regnskapsmessig_verdi": "regnskapsmessig_verdi_compare",
            }
        )

        df = df.merge(
            df_compare,
            on="felt",
            how="left",
        )

        df["sekvensnummer_compare"] = sekvens_compare

        # Differanse skattemessig verdi
        verdi = df["skattemessig_verdi"]
        verdi_compare = df["skattemessig_verdi_compare"]

        df["diff_skattemessig"] = (verdi.fillna(0) - verdi_compare.fillna(0)).where(
            ~(verdi.isna() & verdi_compare.isna())
        )

        # Differanse regnskapsmessig verdi
        verdi = df["regnskapsmessig_verdi"]
        verdi_compare = df["regnskapsmessig_verdi_compare"]

        df["diff_regnskapsmessig"] = (verdi.fillna(0) - verdi_compare.fillna(0)).where(
            ~(verdi.isna() & verdi_compare.isna())
        )

    df = df.rename(columns={"tekst": "beskrivelse"})

    return df


def fetch_data_by_orgnr(
    conn,
    regnskapstype: str,
    ident: str,
    aar: str,
    sekvensnummer: int,
    columns: list[str] | None = None,
) -> pd.DataFrame:
    """Returns a pandas dataframe with all nspek values found in the specified regnskapstype for a unit/orgnr.

    Example use: fetch_data_by_orgnr(conn, "resultatregnskap", "932598957", "2024", 2291859)
    """
    config = TYPE_REGNSKAP_TABLE[regnskapstype]

    if columns is None:
        columns = ["felt", "belop"]

    t = conn.table(config["table"], database=config["database"])
    t = t.filter(_.sekvensnummer == sekvensnummer)
    filtered = t.select(columns)
    df = filtered.to_pandas()

    if "belop" in df.columns:
        df["belop"] = pd.to_numeric(df["belop"], errors="coerce")

    return df


def get_latest_field_comments(conn, orgnr: str) -> dict:
    """Returns a dictonary with latest aktiv comment for each variabel sorted by opprett descending.

    Example use: get_latest_field_comments(conn, "932598957")
    """
    query = f"""
        SELECT DISTINCT ON (variabel)
            variabel,
            kommentar,
            opprettet,
            opprettet_av
        FROM nspek_core.kommentarfelt_test_2
        WHERE orgnr = '{orgnr}'
        AND nivaa = 'variabel'
        AND aktiv = true
        ORDER BY variabel, opprettet DESC
    """

    cursor = conn.raw_sql(query)
    rows = cursor.fetchall()
    columns = [col[0] for col in cursor.description]

    df = pd.DataFrame(rows, columns=columns)

    if df.empty:
        return {}

    latest = {}

    for _, row in df.iterrows():
        felt = str(row["variabel"])

        latest[felt] = {
            "kommentar": row["kommentar"] or "",
            "endret_dato": (
                pd.to_datetime(row["opprettet"], format="ISO8601", utc=True).strftime(
                    "%Y-%m-%d %H:%M"
                )
                if pd.notna(row["opprettet"])
                else ""
            ),
            "opprettet_av": row["opprettet_av"] or "",
        }

    return latest


def trigger_refresh(current_data, key, extra_data=None):
    """Triggers refresh for a specific UI domain key."""
    new_data = dict(current_data or {})
    new_data.update(
        {
            "status": key,
            "ts": time.time_ns(),
        }
    )

    if extra_data:
        new_data.update(extra_data)

    return new_data


def clean_whitespace(value: str) -> str:
    """Cleans user input by stripping whitespace.

    Example use: clean_whitespace(" 123 ") returns "123"
    """
    if value is None:
        return ""
    value = str(value).strip()
    return re.sub(r"\s+", "", value)


def validate_orgnr(orgnr: str) -> tuple[bool, str]:
    """Validates organisation number format.

    Example use: validate_orgnr("979443137")
    """
    if not orgnr:
        return False, "Organisasjonsnummer mangler"

    if not orgnr.isdigit():
        return False, "Organisasjonsnummer må kun inneholde tall"

    if len(orgnr) != 9:
        return False, "Organisasjonsnummer må være 9 siffer"

    return True, ""


def orgnr_exists_in_bof(orgnr: str) -> bool:
    """Checks if organisation exists in BOF registry.

    Example use: orgnr_exists_in_bof("979443137")
    """
    try:
        db_path = get_bof_database_path()
        conn = ibis.sqlite.connect(str(db_path))
        t = conn.table("ssb_foretak")

        df = t.filter(_.orgnr == orgnr).limit(1).execute()

        return not df.empty

    except Exception as e:
        logger.error(f"BOF lookup feilet: {e}")
        return True


def validate_aar(aar: str) -> tuple[bool, str]:
    """Validates year format and range.

    Example use: validate_aar("2024")
    """
    if not aar:
        return False, "År mangler"

    try:
        aar_int = int(aar)
    except ValueError:
        return False, "År må være et tall"

    if aar_int < 2024 or aar_int > 2025:
        return False, "Årgangen finnes ikke i NSPEK enda."

    return True, ""


def has_data(conn, orgnr: str, aar: str) -> bool:
    """Checks if NSPEK data exists for given organisation and year.

    Example use: has_data(conn, "979443137", "2024")
    """
    config = TYPE_REGNSKAP_TABLE["v_registrering_versjon"]

    t = conn.table(config["table"], database=config["database"])

    df = t.filter((_.orgnr == orgnr) & (_.aar == int(aar))).limit(1).execute()

    return not df.empty


def has_ifrs_values(
    conn,
    sekvensnummer: int,
    sekvens_compare: int | None = None,
) -> bool:
    """Checks if any of the IFRS_RESULTAT_POSTS have a value for the given sekvensnummer."""
    config = TYPE_REGNSKAP_TABLE["resultatregnskap"]
    t = conn.table(config["table"], database=config["database"])

    sekvens_list = [int(sekvensnummer)]
    if sekvens_compare is not None:
        sekvens_list.append(int(sekvens_compare))

    df = (
        t.filter(
            _.sekvensnummer.isin(sekvens_list)
            & _.felt.cast("string").isin(IFRS_RESULTAT_POSTS)
            & _.belop.notnull()
        )
        .select(_.felt)
        .limit(1)
        .execute()
    )

    return not df.empty


def get_default_version(df):
    """Returnerer sekvensnummer for siste editerte versjon,
    ellers siste innkomne.
    """
    df = df.copy()

    if not df.empty and "antall_endringer" in df.columns:
        df_with_changes = df[df["antall_endringer"] > 0]

        if not df_with_changes.empty:
            return df_with_changes.sort_values("dato_mottatt", ascending=False).iloc[0][
                "sekvensnummer"
            ]

    return df.sort_values(
        by=["dato_mottatt", "sekvensnummer"],
        ascending=[False, False],
    ).iloc[0]["sekvensnummer"]


def add_update_counts(conn, df):
    if df.empty:
        return df

    sekvens_liste = df["sekvensnummer"].tolist()

    t = conn.table(
        "v_update_counts",
        database="nspek_core",
    )

    df_updates = (
        t.filter(_.sekvensnummer.isin(sekvens_liste))
        .select(
            _.sekvensnummer,
            _.antall_endringer,
        )
        .execute()
    )

    df = df.merge(
        df_updates,
        on="sekvensnummer",
        how="left",
    )

    df["antall_endringer"] = df["antall_endringer"].fillna(0)

    return df


def get_constructed_sequences(
    conn,
    sekvensnummer: list[int],
) -> set[int]:
    """Returnerer sekvensnummer som inneholder konstruerte rader."""
    if not sekvensnummer:
        return set()

    config = TYPE_REGNSKAP_TABLE["registrering"]

    t = conn.table(
        config["table"],
        database=config["database"],
    )

    df = (
        t.filter(_.sekvensnummer.isin(sekvensnummer) & (_.kilde == "K"))
        .select(_.sekvensnummer)
        .distinct()
        .execute()
    )

    return set(df["sekvensnummer"].tolist())


def get_available_years(conn, ident: str) -> list[int]:
    """Return unique years available for the given orgnr from v_registrering_versjon."""
    config = TYPE_REGNSKAP_TABLE["v_registrering_versjon"]
    t = conn.table(config["table"], database=config["database"])

    df = t.filter(_.orgnr == ident).select(_.aar).distinct().execute()

    if df.empty:
        return []

    return sorted(df["aar"].dropna().astype(int).unique().tolist())


MAX_ALLOWED_VALUE = 999_999_999_999


def validate_numeric_input(value: str) -> tuple[bool, str | None]:
    """Validates integer input for nspek grid cells and check for extreme values.

    Example use: validate_numeric_input("1200")
    """
    if value is None or value == "":
        return False, "Verdi kan ikke være tom"

    value = clean_whitespace(str(value))

    # Normaliser Unicode minus til vanlig ASCII-minus
    value = value.replace("−", "-")

    try:
        int(value)
    except ValueError:
        return False, "Kun heltall er tillatt"

    if abs(int(value)) > MAX_ALLOWED_VALUE:
        return False, f"Verdien er for stor (maks {MAX_ALLOWED_VALUE})"

    return True, None


def is_negative(value: str) -> bool:
    """Checks whether a numeric string is negative.

    Example use: is_negative("-10")
    """
    try:
        return int(value) < 0
    except Exception:
        return False


def save_regnskap_value(
    conn, regnskapstype: str, sekvensnummer: int, post: str, value: str
):
    """Inserts or updates nspek regnskap values.

    Example use:
    save_regnskap_value(conn, "balanseregnskap", 123, "A1", "1000")
    """
    config = TYPE_REGNSKAP_TABLE[regnskapstype]

    query = f"""
        INSERT INTO {config["database"]}.{config["table"]}
        (sekvensnummer, felt, belop)
        VALUES ({sekvensnummer}, '{post}', '{value}')
        ON CONFLICT (sekvensnummer, felt)
        DO UPDATE SET belop = EXCLUDED.belop
    """

    conn.raw_sql(query)


def handle_regnskap_edit(
    edited,
    alert_store,
    refresh_data,
    regnskapstype: str,
    refresh_key: str,
    can_write: bool = True,
):
    """Central handler for nspek grid edits (balanse + resultat).

    Example use:
    handle_regnskap_edit(..., "balanseregnskap", "balanse")
    """
    if not can_write:
        raise PreventUpdate

    alert_store = alert_store or []

    row = edited[0]["data"]

    if row.get("is_ui_sum"):
        raise PreventUpdate

    post = row.get("edit_post") or row.get("post")

    if not str(post).strip():
        raise PreventUpdate

    ident = row["sekvensnummer"]
    sekvensnummer = row["sekvensnummer"]

    value = clean_whitespace(edited[0]["value"])
    value = value.replace("−", "-")

    old_value = edited[0]["oldValue"]

    ok, error = validate_numeric_input(value)

    if not ok:
        alert_store = [
            create_alert(error, "warning", ephemeral=True),
            *alert_store,
        ]
        return alert_store, refresh_data, False, None, no_update

    if is_negative(value):
        pending = {
            "regnskapstype": regnskapstype,
            "sekvensnummer": sekvensnummer,
            "post": post,
            "value": value,
            "old_value": old_value,
            "ident": ident,
            "refresh_key": refresh_key,
        }

        message = (
            f"Du forsøker å lagre en negativ verdi {value} for post {post}. "
            f"Dette skal kun skje unntaksvis. Er du sikker?"
        )

        return (
            alert_store,
            refresh_data,
            True,
            pending,
            message,
        )

    try:
        with get_nspek_connection() as conn:
            user = os.getenv("DAPLA_USER", "")[:3]

            conn.raw_sql(f"SET nspek_app.user_id = '{user}'")
            conn.raw_sql("SET nspek_app.process_type = 'editering'")

            save_regnskap_value(conn, regnskapstype, sekvensnummer, post, value)

            run_controls_changed_fields_for_sekvensnummer(
                conn, sekvensnummer, changed_fields=[post]
            )

        alert_store = [
            create_alert(
                f"{post} oppdatert fra {old_value} til {value}",
                "success",
                ephemeral=True,
            ),
            *alert_store,
        ]

    except Exception as e:
        logger.error(e, exc_info=True)

        alert_store = [
            create_alert(
                f"Feil: {str(e)[:80]}",
                "warning",
                ephemeral=True,
            ),
            *alert_store,
        ]

    refresh_data = trigger_refresh(refresh_data, refresh_key)

    return alert_store, refresh_data, False, None, no_update


class Naeringsspesifikasjon(ModuleBase):
    """The Naeringsspesifikasjon module lets you view the nspek/naeringsspesifikasjon for a specified foretak (var-ident)."""

    _required_variables: ClassVar[list[str]] = (
        [  # Used for validating that the variable selector has the required variables set. These are hard-coded in the module_callbacks.
            "foretak",
        ]
    )

    def __init__(self, time_units: list[str], db_user: str | None = None) -> None:
        """Explanation of module."""
        self.db_user = (
            db_user if db_user else "strukt-naering-developers@dapla-group-sa-p-ye.iam"
        )
        self.can_write = self.db_user in WRITE_ENABLED_DB_USERS
        set_nspek_connection(self.db_user)
        self.icon = DashIconify(icon="feather:book", width=24)
        self.label = "NSPEK"

        self.variableselector = VariableSelector(
            selected_inputs=time_units, selected_states=[]
        )
        self.time_units = [
            self.variableselector.get_option(x).id.removeprefix("var-")
            for x in time_units
        ]
        logger.debug("TIME UNITS %s", self.time_units)

        super().__init__(desktop_window=True)

    def _is_valid(self) -> None:
        for var in Naeringsspesifikasjon._required_variables:
            try:
                self.variableselector.get_option(f"var-{var}", search_target="id")
            except ValueError as e:
                raise ValueError(
                    f"Naeringsspesifikasjon requires the variable selector option '{var}' to be set."
                ) from e

    def create_info_card(self, title: str, component_id: str, var_type: str):
        card_info = html.Div(
            className="ssb-input",
            children=[
                html.Label(title),
                html.Div(
                    className="input-wrapper",
                    children=[
                        dbc.Input(
                            id=component_id,
                            type=var_type,
                        )
                    ],
                ),
            ],
        )
        return card_info

    def create_dropdown_card(self, title: str, component_id: str):
        dropdown_card = html.Div(
            children=[
                html.Label(title, className="input-label"),
                dcc.Dropdown(
                    id=component_id,
                    className="ssb-dropdown",
                    placeholder="-- Velg --",
                    clearable=True,
                    searchable=False,
                ),
            ],
            className="ssb-dropdown-card",
        )
        return dropdown_card

    def create_checkbox(
        self, component_id: str, label: str, value: str, checked: bool = False
    ):
        checkbox = html.Div(
            className="ssb-checkbox d-flex align-items-center",
            children=[
                dcc.Checklist(
                    id=component_id,
                    options=[{"label": "", "value": value}],
                    value=[value] if checked else [],
                ),
                html.Label(
                    label,
                    className="mb-1 ms-2",
                ),
            ],
        )
        return checkbox

    def create_dialog(
        self,
        variant: str,
        title: str,
        message: str,
        close_button_id: str = "close-version-warning",
    ):
        dialog = html.Div(
            className=f"ssb-dialog {variant} mt-2 mb-1",
            children=[
                html.Div(
                    DashIconify(
                        icon=self._map_icon(variant),
                        width=40,
                    ),
                    className="icon-panel",
                ),
                html.Div(
                    [
                        html.Div(title, className="dialog-title"),
                        html.Div(message, className="content"),
                    ],
                    className="dialog-content",
                ),
                html.Button(
                    "✕",
                    id=close_button_id,
                    n_clicks=0,
                    className="dialog-close",
                ),
            ],
        )

        return dialog

    def _map_icon(self, variant):
        variant = {
            "warning": "feather:alert-triangle",
            "info": "feather:info",
        }.get(variant, "feather:info")
        return variant

    def get_edit_log_row_style(self):
        return {
            "styleConditions": [
                {
                    "condition": "params.data && params.data.operation_type === 'INSERT' && params.data.process_type === 'editering'",
                    "style": {
                        "backgroundColor": "#c8e6c9",
                        "color": "#162327",
                    },  # lys grønn
                },
                {
                    "condition": "params.data && params.data.operation_type === 'UPDATE'",
                    "style": {
                        "backgroundColor": "#ffe082",
                        "color": "#162327",
                    },  # lys gul
                },
                {
                    "condition": "params.data && params.data.operation_type === 'INSERT' && params.data.process_type === 'innsamling'",
                    "style": {
                        "backgroundColor": "#bde4ff",
                        "color": "#162327",
                    },  # lys blå
                },
            ]
        }

    def get_row_style_with_comments(self):
        return {
            "styleConditions": [
                {
                    "condition": "params.data && params.data.feltkommentar_ikon",
                    "style": {"backgroundColor": "#ECFEED"},  # SSB grønn 1
                },
            ]
        }

    def get_row_style_ui_sums(self):
        return {
            "styleConditions": [
                {
                    "condition": "params.data && params.data.is_ui_sum",
                    "style": {
                        "fontStyle": "italic",
                        "fontWeight": "normal",
                    },
                },
            ]
        }

    def get_row_style_active_comment(self):
        return {
            "styleConditions": [
                {
                    "condition": "params.data.aktiv === false",
                    "style": {"opacity": "0.5"},
                }
            ]
        }

    def get_row_style_kontrollutslag(self):
        return {
            "styleConditions": [
                {
                    "condition": "params.data && params.data.utslag",
                    "style": {"backgroundColor": "#C3DCDC"},  # SSB mørk 2
                },
                {
                    "condition": "params.data.utslag === false",
                    "style": {"opacity": "0.5"},
                },
            ]
        }

    def layout(self):
        layout = html.Div(
            [
                dcc.Store(id="refresh-manager", data={}),
                dcc.Store(
                    id="pending-regnskap-edit",
                    data=None,
                ),
                dcc.Store(id="feltkommentar-store"),
                html.Div(
                    [
                        dbc.Row(
                            [
                                dbc.Col(
                                    self.create_info_card(
                                        title="Organisasjonsnummer",
                                        component_id="nspek-info-card-organisasjonsnummer",
                                        var_type="text",
                                    ),
                                    width=2,
                                ),
                                dbc.Col(
                                    self.create_info_card(
                                        title="Årgang",
                                        component_id="nspek-info-card-aar",
                                        var_type="number",
                                    ),
                                    width=1,
                                ),
                                dbc.Col(
                                    self.create_info_card(
                                        title="Navn",
                                        component_id="bof-info-card-navn",
                                        var_type="text",
                                    ),
                                    width=3,
                                ),
                                dbc.Col(
                                    self.create_info_card(
                                        title="Orgform",
                                        component_id="bof-info-card-organisasjonsform",
                                        var_type="text",
                                    ),
                                    width=1,
                                ),
                                dbc.Col(
                                    self.create_info_card(
                                        title="Næringskode",
                                        component_id="bof-info-card-naringskode25",
                                        var_type="text",
                                    ),
                                    width=1,
                                ),
                                dbc.Col(
                                    self.create_dropdown_card(
                                        title="Versjon",
                                        component_id="nspek-versjon-dropdown",
                                    ),
                                    width=2,
                                ),
                                dbc.Col(
                                    self.create_dropdown_card(
                                        title="Sammenlign med",
                                        component_id="nspek-versjon-dropdown-compare",
                                    ),
                                    width=2,
                                ),
                            ],
                            className="g-2 align-items-end",
                        ),
                        dbc.Row(
                            [
                                # dbc.Col(
                                #    self.create_info_card(
                                #        title="Statuskode",
                                #        component_id="bof-info-card-statuskode",
                                #        var_type="text",
                                #    ),
                                #   width=1,
                                # ),
                            ],
                            className="g-2 mt-1 align-items-end",
                        ),
                        html.Div(
                            id="nspek-version-warning",
                            children=self.create_dialog(
                                variant="info", title="Tittel", message="Melding"
                            ),
                            style={"display": "none"},
                        ),
                        dcc.Store(id="nspek-version-warning-closed", data=False),
                        html.Div(
                            id="nspek-readonly-warning",
                            children=self.create_dialog(
                                variant="info",
                                title="Kun lesetilgang",
                                message="Du har kun lesetilgang til NSPEK.",
                                close_button_id="close-readonly-warning",
                            ),
                            style={"display": "none"},
                        ),
                        dbc.Modal(
                            [
                                dbc.ModalHeader(
                                    dbc.ModalTitle(
                                        "Editeringslogg",
                                        id="modal-editeringslogg-title",
                                    )
                                ),
                                dbc.ModalBody(
                                    AgGrid(
                                        id="nspek-editeringslogg-grid",
                                        className="ag-theme-alpine ag-theme-ssb mb-2",
                                        columnDefs=[
                                            {"field": "tekst", "flex": 5},
                                            {"field": "felt", "flex": 3},
                                            {
                                                "field": "belop",
                                                "flex": 2,
                                                "type": "numericColumn",
                                                "valueFormatter": {
                                                    "function": "params.value == null ? '' : params.value.toLocaleString('no-NO')"
                                                },
                                                "cellStyle": {"textAlign": "right"},
                                            },
                                            {"field": "endret_av", "flex": 2},
                                            {"field": "endret_dato", "flex": 2},
                                            {"field": "operation_type", "hide": True},
                                            {"field": "process_type", "hide": True},
                                        ],
                                        rowData=[],
                                        dashGridOptions={
                                            "enableCellTextSelection": True,
                                            "ensureDomOrder": True,
                                            "enableRangeSelection": True,
                                        },
                                        getRowStyle=self.get_edit_log_row_style(),
                                        style={"height": "83vh", "width": "100%"},
                                    )
                                ),
                                dbc.ModalFooter(
                                    dbc.Row(
                                        [
                                            dbc.Col(
                                                dbc.Label(
                                                    [
                                                        html.Span(
                                                            "■",
                                                            style={
                                                                "color": "#c8e6c9",
                                                                "marginRight": "5px",
                                                            },
                                                        ),
                                                        html.Span("Satt inn nytt felt"),
                                                        html.Span(
                                                            "   ■",
                                                            style={
                                                                "color": "#ffe082",
                                                                "marginLeft": "15px",
                                                                "marginRight": "5px",
                                                            },
                                                        ),
                                                        html.Span("Editert felt"),
                                                        html.Span(
                                                            "   ■",
                                                            style={
                                                                "color": "#9fc5e8",
                                                                "marginLeft": "15px",
                                                                "marginRight": "5px",
                                                            },
                                                        ),
                                                        html.Span("Innsamling fra SKE"),
                                                    ],
                                                ),
                                                width="auto",
                                            ),
                                            dbc.Col(width=True),
                                            dbc.Col(
                                                dbc.Button(
                                                    "Lukk",
                                                    id="btn-lukk-editeringslogg",
                                                    className="ssb-btn primary-btn",
                                                ),
                                                width="auto",
                                            ),
                                        ],
                                        align="center",
                                        className="w-100",
                                    )
                                ),
                            ],
                            id="modal-editeringslogg",
                            className="ssb-modal",
                            is_open=False,
                            size="xl",
                            style={
                                "maxWidth": "100vw",
                                "width": "100vw",
                            },
                        ),
                        dbc.Modal(
                            [
                                dbc.ModalHeader(
                                    dbc.ModalTitle(
                                        id="modal-generell-kommentar-historikk-title"
                                    )
                                ),
                                dbc.ModalBody(
                                    AgGrid(
                                        id="generell-kommentar-historikk-grid",
                                        className="ag-theme-alpine ag-theme-ssb mb-2",
                                        columnDefs=[
                                            {
                                                "field": "id",
                                                "headerName": "ID",
                                                "width": 80,
                                                "hide": True,
                                            },
                                            {
                                                "field": "kommentar",
                                                "headerName": "Kommentar",
                                                "flex": 1,
                                                "wrapText": True,
                                                "autoHeight": True,
                                                "cellStyle": {
                                                    "whiteSpace": "normal",
                                                    "lineHeight": "1.4",
                                                    "paddingTop": "6px",
                                                    "paddingBottom": "6px",
                                                },
                                            },
                                            {
                                                "field": "opprettet",
                                                "headerName": "Opprettet",
                                                "width": 160,
                                            },
                                            {
                                                "field": "opprettet_av",
                                                "headerName": "Opprettet av",
                                                "width": 120,
                                            },
                                            {
                                                "field": "aktiv",
                                                "headerName": "Aktiv",
                                                "width": 90,
                                                "editable": self.can_write,
                                                "cellDataType": "boolean",
                                            },
                                        ],
                                        rowData=[],
                                        dashGridOptions={
                                            "rowSelection": "single",
                                            "animateRows": True,
                                            "enableCellTextSelection": True,
                                        },
                                        style={"height": "83vh", "width": "100%"},
                                    )
                                ),
                                dbc.ModalFooter(
                                    dbc.Button(
                                        "Lukk",
                                        id="close-generell-historikk",
                                        className="ssb-btn primary-btn",
                                    )
                                ),
                            ],
                            id="modal-generell-kommentar-historikk",
                            className="ssb-modal",
                            is_open=False,
                            size="xl",
                            style={
                                "maxWidth": "100vw",
                                "width": "100vw",
                            },
                        ),
                        dbc.Modal(
                            [
                                dbc.ModalHeader(
                                    dbc.ModalTitle("Advarsel"),
                                    close_button=False,
                                ),
                                dbc.ModalBody(id="negative-value-modal-body"),
                                dbc.ModalFooter(
                                    [
                                        dbc.Button(
                                            "Avbryt",
                                            id="btn-cancel-negative-edit",
                                            color="secondary",
                                            className="ssb-btn",
                                        ),
                                        dbc.Button(
                                            "Bekreft",
                                            id="btn-confirm-negative-edit",
                                            color="danger",
                                            className="ssb-btn primary-btn",
                                        ),
                                    ]
                                ),
                            ],
                            id="modal-negative-value",
                            is_open=False,
                            centered=True,
                            backdrop=False,
                            className="ssb-modal ssb-modal-warning",
                        ),
                        dbc.Modal(
                            [
                                dbc.ModalHeader(
                                    dbc.ModalTitle(id="feltkommentar-modal-title"),
                                    close_button=False,
                                ),
                                dbc.ModalBody(
                                    [
                                        html.Div(
                                            className="ssb-text-area",
                                            children=[
                                                dcc.Textarea(
                                                    id="feltkommentar-modal-textarea",
                                                    className="comment-textarea",
                                                    style={
                                                        "width": "100%",
                                                        "height": "150px",
                                                    },
                                                )
                                            ],
                                        )
                                    ]
                                ),
                                dbc.ModalFooter(
                                    [
                                        dbc.Button(
                                            "Fjern kommentar",
                                            id="feltkommentar-modal-delete",
                                            color="danger",
                                            outline=True,
                                            disabled=not self.can_write,
                                            style={"display": "none"},
                                            className="ssb-btn negative me-auto",
                                        ),
                                        dbc.Button(
                                            "Avbryt",
                                            id="feltkommentar-modal-cancel",
                                            color="secondary",
                                            className="ssb-btn",
                                        ),
                                        dbc.Button(
                                            "Lagre",
                                            id="feltkommentar-modal-save",
                                            color="primary",
                                            disabled=not self.can_write,
                                            className="ssb-btn primary-btn",
                                        ),
                                    ]
                                ),
                            ],
                            id="feltkommentar-modal",
                            is_open=False,
                            centered=True,
                            backdrop=False,
                            className="ssb-modal ssb-modal-comment",
                        ),
                        dbc.Modal(
                            [
                                dbc.ModalHeader(
                                    dbc.ModalTitle("Kommentarer"),
                                ),
                                dbc.ModalBody(
                                    [
                                        html.H5("Generell kommentar", className="ssb-chart-title mt-3 mb-3"),
                                        html.Div(
                                            [
                                                dbc.Row(
                                                    [
                                                        dbc.Col(
                                                            dbc.Button(
                                                                "Historikk",
                                                                id="btn-generell-kommentar-historikk",
                                                                className="ssb-btn primary-btn",
                                                            ),
                                                            width="auto",
                                                        ),
                                                        dbc.Col(
                                                            self.create_info_card(
                                                                title="Endret av:",
                                                                component_id="nspek-info-card-endret-av",
                                                                var_type="text",
                                                            ),
                                                            width=2,
                                                        ),
                                                        dbc.Col(
                                                            self.create_info_card(
                                                                title="Dato:",
                                                                component_id="nspek-info-card-endret-dato",
                                                                var_type="text",
                                                            ),
                                                            width=2,
                                                        ),
                                                        dbc.Col(
                                                            dbc.Button(
                                                                "Lagre",
                                                                id="btn-save-kommentar",
                                                                disabled=not self.can_write,
                                                                className="ssb-btn primary-btn",
                                                            ),
                                                            width="auto",
                                                        ),
                                                    ],
                                                    className="g-2 mb-2 justify-content-end align-items-end",
                                                ),
                                                html.Div(
                                                    className="ssb-text-area",
                                                    children=[
                                                        dcc.Textarea(
                                                            id="kommentar-text",
                                                            placeholder="Skriv kommentar her...",
                                                            className="comment-textarea",
                                                            style={
                                                                "width": "100%",
                                                                "height": "400px",
                                                                "padding": "10px 12px",
                                                            },
                                                        ),
                                                    ],
                                                ),
                                            ],
                                            className="mb-5",
                                        ),
                                        html.H5("Feltkommentar", className="ssb-chart-title mt-4 mb-3"),
                                        html.Div(
                                            [
                                                dbc.Row(
                                                    [
                                                        dbc.Col(
                                                            self.create_checkbox(
                                                                component_id="toggle-show-inactive",
                                                                label="Vis inaktive kommentarer",
                                                                value="show_inactive",
                                                                checked=False,
                                                            ),
                                                            width="auto",
                                                        ),
                                                    ],
                                                    align="center",
                                                    className="g-2 mb-2 justify-content-end align-items-end",
                                                ),
                                                AgGrid(
                                                    id="nspek-feltkommentar-grid",
                                                    className="ag-theme-alpine ag-theme-ssb mb-2",
                                                    columnDefs=[
                                                        {"field": "id", "hide": True},
                                                        {
                                                            "field": "felt",
                                                            "headerName": "Felt",
                                                            "width": 120,
                                                        },
                                                        {
                                                            "field": "kommentar",
                                                            "flex": 1,
                                                        },
                                                        {
                                                            "field": "opprettet_av",
                                                            "width": 120,
                                                        },
                                                        {
                                                            "field": "opprettet",
                                                            "width": 150,
                                                        },
                                                        {
                                                            "field": "aktiv",
                                                            "width": 70,
                                                            "editable": self.can_write,
                                                            "cellDataType": "boolean",
                                                        },
                                                    ],
                                                    rowData=[],
                                                    dashGridOptions={
                                                        "rowSelection": "single",
                                                        "animateRows": True,
                                                    },
                                                    getRowStyle=self.get_row_style_active_comment(),
                                                    style={
                                                        "height": "300px",
                                                        "width": "100%",
                                                    },
                                                ),
                                                dbc.Row(
                                                    [
                                                        dbc.Col(
                                                            self.create_info_card(
                                                                title="Felt",
                                                                component_id="input-felt",
                                                                var_type="number",
                                                            ),
                                                            width=1,
                                                        ),
                                                        dbc.Col(
                                                            self.create_info_card(
                                                                title="Legg inn ny feltkommentar",
                                                                component_id="input-felt-kommentar",
                                                                var_type="text",
                                                            ),
                                                            width=True,
                                                        ),
                                                        dbc.Col(
                                                            dbc.Button(
                                                                "Lagre",
                                                                id="btn-save-feltkommentar",
                                                                className="ssb-btn primary-btn",
                                                            ),
                                                            width="auto",
                                                        ),
                                                    ],
                                                    className="g-2 mb-2 justify-content-end align-items-end",
                                                ),
                                            ]
                                        ),
                                    ],
                                    className="p-3",
                                ),
                                dbc.ModalFooter(
                                    dbc.Button(
                                        "Lukk",
                                        id="btn-lukk-kommentarer",
                                        className="ssb-btn primary-btn",
                                    )
                                ),
                            ],
                            id="modal-kommentarer",
                            is_open=False,
                            size="xl",
                            scrollable=True,
                            centered=False,
                            className="ssb-modal",
                            style={
                                "maxWidth": "100vw",
                                "width": "100vw",
                            },
                        ),
                    ],
                    style={"marginBottom": "10px"},
                ),
                html.Div(
                    [
                        dcc.Tabs(
                            id="nspek-tabs",
                            children=[
                                dcc.Tab(
                                    label="Resultatregnskap",
                                    value="Resultat",
                                    children=[
                                        dbc.Row(
                                            [
                                                dbc.Col(
                                                    self.create_checkbox(
                                                        component_id="toggle-show-blank-values-resultat",
                                                        label="Vis blanke verdier",
                                                        value="show_blank",
                                                        checked=True,
                                                    ),
                                                    width="auto",
                                                ),
                                                dbc.Col(
                                                    self.create_checkbox(
                                                        component_id="toggle-show-petroleum-fields-resultat",
                                                        label="Vis petroleumsposter",
                                                        value="show_petroleum",
                                                        checked=False,
                                                    ),
                                                    width="auto",
                                                ),
                                                dbc.Col(
                                                    self.create_checkbox(
                                                        component_id="toggle-show-ifrs-fields-resultat",
                                                        label="Vis resultatkomponent IFRS",
                                                        value="show_ifrs",
                                                        checked=False,
                                                    ),
                                                    width="auto",
                                                ),
                                            ],
                                            className="g-2 mb-2",
                                        ),
                                        dcc.Loading(
                                            id="Resultatregnskap-loading",
                                            type="default",
                                            color="#00824D",
                                            overlay_style={
                                                "visibility": "visible",
                                                "filter": "blur(2px)",
                                            },
                                            children=[
                                                AgGrid(
                                                    id="nspek-resultatdata-grid",
                                                    className="ag-theme-alpine ag-theme-ssb mb-2",
                                                    # getRowId="params.data.id",   ### Bør vurdere å legge til dette på sikt.
                                                    defaultColDef={"resizable": True},
                                                    rowData=[],
                                                    columnDefs=[],
                                                    dashGridOptions={
                                                        "rowSelection": "single",
                                                        "enableCellTextSelection": True,
                                                        "enableBrowserTooltips": True,
                                                        "suppressScrollOnNewData": True,
                                                        "rowHeight": 30,
                                                    },
                                                    # getRowStyle=self.get_row_style_with_comments(),
                                                    getRowStyle=self.get_row_style_ui_sums(),
                                                    style={
                                                        "height": "70vh",
                                                        "width": "100%",
                                                    },
                                                ),
                                            ],
                                        ),
                                    ],
                                ),
                                dcc.Tab(
                                    label="Balanseregnskap",
                                    value="Balanse",
                                    children=[
                                        dbc.Row(
                                            [
                                                dbc.Col(
                                                    self.create_checkbox(
                                                        component_id="toggle-show-blank-values-balanse",
                                                        label="Vis blanke verdier",
                                                        value="show_blank",
                                                        checked=True,
                                                    ),
                                                    width="auto",
                                                ),
                                                dbc.Col(
                                                    self.create_checkbox(
                                                        component_id="toggle-show-petroleum-fields-balanse",
                                                        label="Vis petroleumsposter",
                                                        value="show_petroleum",
                                                        checked=False,
                                                    ),
                                                    width="auto",
                                                ),
                                            ],
                                            className="g-2 mb-2",
                                        ),
                                        dcc.Loading(
                                            id="Balanseregnskap-loading",
                                            type="default",
                                            color="#00824D",
                                            overlay_style={
                                                "visibility": "visible",
                                                "filter": "blur(2px)",
                                            },
                                            children=[
                                                AgGrid(
                                                    id="nspek-balansedata-grid",
                                                    className="ag-theme-alpine ag-theme-ssb mb-2",
                                                    # getRowId="params.data.id",   ### Bør vurdere å legge til dette på sikt.
                                                    defaultColDef={"resizable": True},
                                                    rowData=[],
                                                    columnDefs=[],
                                                    dashGridOptions={
                                                        "rowSelection": "single",
                                                        "enableCellTextSelection": True,
                                                        "enableBrowserTooltips": True,
                                                        "suppressScrollOnNewData": True,
                                                        "rowHeight": 30,
                                                    },
                                                    # getRowStyle=self.get_row_style_with_comments(),
                                                    getRowStyle=self.get_row_style_ui_sums(),
                                                    style={
                                                        "height": "70vh",
                                                        "width": "100%",
                                                    },
                                                ),
                                            ],
                                        ),
                                    ],
                                ),
                                dcc.Tab(
                                    id="nspek-varelager-tab",
                                    label="Varelager",
                                    value="Varelager",
                                    className="nspek-varelager-tab",
                                    children=[
                                        dcc.Loading(
                                            id="Varelager-loading",
                                            type="default",
                                            color="#00824D",
                                            overlay_style={
                                                "visibility": "visible",
                                                "filter": "blur(2px)",
                                            },
                                            children=[
                                                AgGrid(
                                                    id="nspek-varelager-grid",
                                                    className="ag-theme-alpine ag-theme-ssb mb-2",
                                                    # getRowId="params.data.id",   ### Bør vurdere å legge til dette på sikt.
                                                    defaultColDef={"resizable": True},
                                                    rowData=[],
                                                    columnDefs=[],
                                                    dashGridOptions={
                                                        "rowSelection": "single",
                                                        "enableCellTextSelection": True,
                                                        "enableBrowserTooltips": True,
                                                        "suppressScrollOnNewData": True,
                                                    },
                                                    # getRowStyle=self.get_row_style_with_comments(),
                                                    # getRowStyle=self.get_row_style_ui_sums(),
                                                    style={
                                                        "height": "50vh",
                                                        "width": "100%",
                                                    },
                                                ),
                                            ],
                                        ),
                                    ],
                                ),
                                dcc.Tab(
                                    id="nspek-kontrollutslag-tab",
                                    label="Kontrollutslag",
                                    value="Kontrollutslag",
                                    className="nspek-kontrollutslag-tab",
                                    children=[
                                        dbc.Button(
                                            "Kjør kontroller",
                                            id="run-controls-btn",
                                            n_clicks=0,
                                            disabled=not self.can_write,
                                            className="ssb-btn primary-btn mb-2",
                                        ),
                                        dcc.Loading(
                                            id="kontrollutslag-loading",
                                            type="default",
                                            color="#00824D",
                                            overlay_style={
                                                "visibility": "visible",
                                                "filter": "blur(2px)",
                                            },
                                            children=[
                                                AgGrid(
                                                    id="nspek-kontrollutslag-grid",
                                                    className="ag-theme-alpine ag-theme-ssb mb-2",
                                                    defaultColDef={
                                                        "resizable": True,
                                                        "sortable": True,
                                                    },
                                                    columnDefs=[
                                                        {
                                                            "field": "aar",
                                                            "headerName": "År",
                                                            "hide": True,
                                                        },
                                                        {
                                                            "field": "kontrollid",
                                                            "headerName": "Kontroll",
                                                            "flex": 1,
                                                            "minWidth": 250,
                                                        },
                                                        {
                                                            "field": "tema",
                                                            "headerName": "Tema",
                                                            "flex": 1,
                                                            "minWidth": 120,
                                                        },
                                                        {
                                                            "field": "skildring",
                                                            "headerName": "Beskrivelse",
                                                            "flex": 4,
                                                            "minWidth": 200,
                                                        },
                                                        {
                                                            "field": "ident",
                                                            "headerName": "Ident",
                                                            "hide": True,
                                                        },
                                                        {
                                                            "field": "utslag",
                                                            "headerName": "Utslag",
                                                            "hide": True,
                                                        },
                                                        {
                                                            "field": "verdi",
                                                            "headerName": "Avvik",
                                                            "flex": 1,
                                                            "minWidth": 160,
                                                            "type": "numericColumn",
                                                            "cellStyle": {
                                                                "textAlign": "right"
                                                            },
                                                            "valueFormatter": {
                                                                "function": "params.value == null ? '' : d3.format(',.0f')(params.value).replace(/,/g, ' ')"
                                                            },
                                                        },
                                                    ],
                                                    dashGridOptions={
                                                        "rowSelection": "single",
                                                        "animateRows": True,
                                                    },
                                                    style={
                                                        "height": "50vh",
                                                        "width": "100%",
                                                    },
                                                )
                                            ],
                                        ),
                                    ],
                                ),
                                dcc.Tab(
                                    id="nspek-informasjon-tab",
                                    label="Informasjon",
                                    value="Informasjon",
                                    className="nspek-informasjon-tab",
                                    children=[
                                        html.Div(
                                            [
                                                html.H5(
                                                    "BOF informasjon",
                                                    className="ssb-chart-title mt-3 mb-3",
                                                ),
                                                dbc.Row(
                                                    children=[
                                                        dbc.Col(
                                                            self.create_info_card(
                                                                title="Næringskode SN07",
                                                                component_id="bof-info-card-naringskode07",
                                                                var_type="text",
                                                            ),
                                                            width=2,
                                                        ),
                                                        dbc.Col(
                                                            self.create_info_card(
                                                                title="Typekode",
                                                                component_id="bof-info-card-typekode",
                                                                var_type="text",
                                                            ),
                                                            width=2,
                                                        ),
                                                        dbc.Col(
                                                            self.create_info_card(
                                                                title="Kommune",
                                                                component_id="bof-info-card-kommunekode",
                                                                var_type="text",
                                                            ),
                                                            width=2,
                                                        ),
                                                        dbc.Col(
                                                            self.create_info_card(
                                                                title="Sysselsatte",
                                                                component_id="bof-info-card-sysselsatte",
                                                                var_type="text",
                                                            ),
                                                            width=2,
                                                        ),
                                                        dbc.Col(
                                                            self.create_info_card(
                                                                title="Sektorkode",
                                                                component_id="bof-info-card-sektorkode",
                                                                var_type="text",
                                                            ),
                                                            width=2,
                                                        ),
                                                        dbc.Col(
                                                            self.create_info_card(
                                                                title="Undersektorkode",
                                                                component_id="bof-info-card-undersektorkode",
                                                                var_type="text",
                                                            ),
                                                            width=2,
                                                        ),
                                                    ],
                                                    className="bof-info-cards gy-2 mb-4",
                                                ),
                                                html.H5(
                                                    "NSPEK informasjon",
                                                    className="ssb-chart-title mt-4 mb-3",
                                                ),
                                                dbc.Row(
                                                    children=[
                                                        dbc.Col(
                                                            self.create_info_card(
                                                                title="Virksomhetstype",
                                                                component_id="nspek-info-card-virksomhetstype",
                                                                var_type="text",
                                                            ),
                                                            width=2,
                                                        ),
                                                        dbc.Col(
                                                            self.create_info_card(
                                                                title="Regeltype",
                                                                component_id="nspek-info-card-regeltypeforaarsregnskap",
                                                                var_type="text",
                                                            ),
                                                            width=4,
                                                        ),
                                                        dbc.Col(
                                                            self.create_info_card(
                                                                title="Type regnskapsplikt",
                                                                component_id="nspek-info-card-regnskapspliktstype",
                                                                var_type="text",
                                                            ),
                                                            width=3,
                                                        ),
                                                        dbc.Col(
                                                            self.create_info_card(
                                                                title="Skjønnslignet av SKE",
                                                                component_id="nspek-info-card-skjoennslignet",
                                                                var_type="text",
                                                            ),
                                                            width=3,
                                                        ),
                                                        dbc.Col(
                                                            self.create_info_card(
                                                                title="Startdato",
                                                                component_id="nspek-info-card-start",
                                                                var_type="text",
                                                            ),
                                                            width=2,
                                                        ),
                                                        dbc.Col(
                                                            self.create_info_card(
                                                                title="Sluttdato",
                                                                component_id="nspek-info-card-slutt",
                                                                var_type="text",
                                                            ),
                                                            width=2,
                                                        ),
                                                        dbc.Col(width=5),  # tom spacer
                                                        dbc.Col(
                                                            self.create_info_card(
                                                                title="Konstruert",
                                                                component_id="nspek-info-card-konstruert",
                                                                var_type="text",
                                                            ),
                                                            width=3,
                                                        ),
                                                    ],
                                                    className="nspek-info-cards gy-2",
                                                ),
                                            ],
                                            className="p-3 mb-3",
                                        ),
                                    ],
                                ),
                            ],
                            className="ssb-tabs",
                            style={
                                "width": "100%",
                            },
                        ),
                        html.Div(
                            [
                                # dbc.Button(
                                #    "Oppdater data",
                                #    id="btn-hent-data",
                                #    className="ssb-btn primary-btn",
                                #    style={
                                #        "whiteSpace": "nowrap",
                                #    },
                                # ),
                                dbc.Button(
                                    "Kommentarer",
                                    id="btn-vis-kommentarer",
                                    className="ssb-btn primary-btn",
                                    style={"whiteSpace": "nowrap"},
                                ),
                                dbc.Button(
                                    "Editeringslogg",
                                    id="btn-vis-editeringslogg",
                                    className="ssb-btn primary-btn",
                                    style={
                                        "whiteSpace": "nowrap",
                                    },
                                ),
                            ],
                            style={
                                "position": "absolute",
                                "top": "10px",
                                "right": "0",
                                "zIndex": "10",
                                "display": "flex",
                                "gap": "8px",
                                "alignItems": "center",
                            },
                        ),
                    ],
                    style={
                        "position": "relative",
                        "width": "100%",
                    },
                ),
            ],
            style={
                "width": "100%",
                "minWidth": "0",
                "maxWidth": "1180px",
            },
        )

        return layout

    def extra_desktop_windows(self):
        return [
            html.Div(
                id="desktop-window-command-sink",
                style={"display": "none"},
            ),
            create_desktop_window(
                module_id="editeringslogg",
                icon = DashIconify(icon="feather:eye", width=24),
                title=html.Span(
                    "Editeringslogg",
                    id="modal-editeringslogg-title",
                    className="modal-title-text",
                ),
                open_button_id="btn-vis-editeringslogg",
                width="1200px",
                height="800px",
                children=[
                    html.Div(
                        [
                            html.Div(
                                AgGrid(
                                    id="nspek-editeringslogg-grid",
                                    className="ag-theme-alpine ag-theme-ssb mb-2",
                                    columnDefs=[
                                        {"field": "tekst", "flex": 5},
                                        {"field": "felt", "flex": 3},
                                        {
                                            "field": "belop",
                                            "flex": 2,
                                            "type": "numericColumn",
                                            "valueFormatter": {
                                                "function": (
                                                    "params.value == null ? '' : "
                                                    "params.value.toLocaleString('no-NO')"
                                                )
                                            },
                                            "cellStyle": {"textAlign": "right"},
                                        },
                                        {"field": "endret_av", "flex": 2},
                                        {"field": "endret_dato", "flex": 2},
                                        {"field": "operation_type", "hide": True},
                                        {"field": "process_type", "hide": True},
                                    ],
                                    rowData=[],
                                    dashGridOptions={
                                        "enableCellTextSelection": True,
                                        "ensureDomOrder": True,
                                        "enableRangeSelection": True,
                                    },
                                    getRowStyle=self.get_edit_log_row_style(),
                                    style={
                                        "height": "100%",
                                        "width": "100%",
                                    },
                                ),
                                style={
                                    "flex": "1 1 0",
                                    "minHeight": 0,
                                    "minWidth": 0,
                                },
                            ),
                            html.Div(
                                dbc.Label(
                                    [
                                        html.Span(
                                            "■",
                                            style={
                                                "color": "#c8e6c9",
                                                "marginRight": "5px",
                                            },
                                        ),
                                        html.Span("Satt inn nytt felt"),
                                        html.Span(
                                            "   ■",
                                            style={
                                                "color": "#ffe082",
                                                "marginLeft": "15px",
                                                "marginRight": "5px",
                                            },
                                        ),
                                        html.Span("Editert felt"),
                                        html.Span(
                                            "   ■",
                                            style={
                                                "color": "#9fc5e8",
                                                "marginLeft": "15px",
                                                "marginRight": "5px",
                                            },
                                        ),
                                        html.Span("Innsamling fra SKE"),
                                    ],
                                ),
                                style={
                                    "flex": "0 0 auto",
                                    "paddingTop": "8px",
                                },
                            ),
                        ],
                        style={
                            "display": "flex",
                            "flexDirection": "column",
                            "width": "100%",
                            "height": "100%",
                            "minHeight": 0,
                            "minWidth": 0,
                        },
                    ),
                ],
            ),
            create_desktop_window(
                module_id="generell-kommentar-historikk",
                icon = DashIconify(icon="feather:message-square", width=24),
                title=html.Span(
                    "Generell kommentar - historikk",
                    id="modal-generell-kommentar-historikk-title",
                    className="modal-title-text",
                ),
                open_button_id="btn-generell-kommentar-historikk",
                width="1100px",
                height="800px",
                children=[
                    html.Div(
                        AgGrid(
                            id="generell-kommentar-historikk-grid",
                            className="ag-theme-alpine ag-theme-ssb mb-2",
                            columnDefs=[
                                {
                                    "field": "id",
                                    "headerName": "ID",
                                    "width": 80,
                                    "hide": True,
                                },
                                {
                                    "field": "kommentar",
                                    "headerName": "Kommentar",
                                    "flex": 1,
                                    "wrapText": True,
                                    "autoHeight": True,
                                    "cellStyle": {
                                        "whiteSpace": "normal",
                                        "lineHeight": "1.4",
                                        "paddingTop": "6px",
                                        "paddingBottom": "6px",
                                    },
                                },
                                {
                                    "field": "opprettet",
                                    "headerName": "Opprettet",
                                    "width": 160,
                                },
                                {
                                    "field": "opprettet_av",
                                    "headerName": "Opprettet av",
                                    "width": 120,
                                },
                                {
                                    "field": "aktiv",
                                    "headerName": "Aktiv",
                                    "width": 90,
                                    "editable": self.can_write,
                                },
                            ],
                            rowData=[],
                            dashGridOptions={
                                "rowSelection": "single",
                                "animateRows": True,
                                "enableCellTextSelection": True,
                            },
                            style={"height": "100%", "width": "100%"},
                        ),
                        style={"flex": "1", "minHeight": 0},
                    ),
                ],
            ),
        ]

    def module_callbacks(self) -> None:
        """Defines the callbacks for the Naeringsspesifikasjon module."""

        @callback(
            Output(component_id="bof-info-card-navn", component_property="value"),
            Output(
                component_id="bof-info-card-organisasjonsform",
                component_property="value",
            ),
            Output(
                component_id="bof-info-card-naringskode25", component_property="value"
            ),
            Output(
                component_id="bof-info-card-naringskode07", component_property="value"
            ),
            Output(component_id="bof-info-card-typekode", component_property="value"),
            Output(
                component_id="bof-info-card-kommunekode", component_property="value"
            ),
            # Output(component_id="bof-info-card-statuskode", component_property="value"),
            Output(
                component_id="bof-info-card-sysselsatte", component_property="value"
            ),
            Output(component_id="bof-info-card-sektorkode", component_property="value"),
            Output(
                component_id="bof-info-card-undersektorkode", component_property="value"
            ),
            Input("var-ident", "value"),
            Input("var-aar", "value"),
            Input("refresh-manager", "data"),
        )
        def create_info_cards_bof(
            orgnr_foretak: str, aar: str, refresh_data
        ) -> tuple[str, str, str, str, str]:
            """Returns a tuple of strings with the values for info cards for the top of the bof accordion.
            These cards will hold bof information for the foretak.
            """
            if refresh_data and refresh_data.get("status") == "invalid_search":
                return ("", "", "", "", "", "", "", "", "", "")

            if not orgnr_foretak or not aar:
                raise PreventUpdate

            df = get_bofinfo(ident=orgnr_foretak, aar=aar)

            if df.empty:
                return ("", "", "", "", "", "", "", "", "", "")

            navn = get_value(df["navn"])
            org_form = get_value(df["org_form"])
            sn2025_1 = get_value(df["sn2025_1"])
            sn07_1 = get_value(df["sn07_1"])
            sf_type = get_value(df["sf_type"])
            f_kommunenr = get_value(df["f_kommunenr"])
            # statuskode = get_value(df["statuskode"])
            sysselsatte = get_value(df["sysselsatte"])
            sektor_2014 = get_value(df["sektor_2014"])
            undersektor_2014 = get_value(df["undersektor_2014"])

            return (
                navn,
                org_form,
                sn2025_1,
                sn07_1,
                sf_type,
                f_kommunenr,
                # statuskode,
                sysselsatte,
                sektor_2014,
                undersektor_2014,
            )

        @callback(
            Output(
                component_id="nspek-info-card-virksomhetstype",
                component_property="value",
            ),
            Output(
                component_id="nspek-info-card-regeltypeforaarsregnskap",
                component_property="value",
            ),
            Output(
                component_id="nspek-info-card-regnskapspliktstype",
                component_property="value",
            ),
            Output(component_id="nspek-info-card-start", component_property="value"),
            Output(component_id="nspek-info-card-slutt", component_property="value"),
            Input("var-aar", "value"),
            Input("var-ident", "value"),
            Input("nspek-versjon-dropdown", "value"),
        )
        def create_info_cards_virksomhet(
            aar: str, orgnr_foretak: str, sekvensnummer: int
        ) -> tuple[str, str, str, str, str]:
            """Returns a tuple of strings with the values for info cards for the top of the nspek module.
            These cards will hold virksomhetsinfo for the foretak.
            """
            if not aar or not orgnr_foretak or not sekvensnummer:
                return "", "", "", "", ""

            with get_nspek_connection() as conn:
                if not has_data(conn, orgnr_foretak, aar):
                    return "", "", "", "", ""

                df = get_virksomhetsinfo(
                    conn=conn,
                    variables_to_fetch=virksomhetsinfo_variabler,
                    ident=orgnr_foretak,
                    aar=aar,
                    sekvensnummer=sekvensnummer,
                )

            if df.empty:
                return "", "", "", "", ""

            virksomhetstype = get_value(
                df[df["felt"] == "virksomhetstype"]["char_verdi"]
            )
            regeltype = get_value(
                df[df["felt"] == "regeltypeForAarsregnskap"]["char_verdi"]
            )
            regnskapspliktstype = get_value(
                df[df["felt"] == "regnskapspliktstype"]["char_verdi"]
            )
            start = get_value(df[df["felt"] == "start"]["char_verdi"])
            slutt = get_value(df[df["felt"] == "slutt"]["char_verdi"])

            return (virksomhetstype, regeltype, regnskapspliktstype, start, slutt)

        @callback(
            Output(
                component_id="nspek-info-card-skjoennslignet",
                component_property="value",
            ),
            Input("var-aar", "value"),
            Input("var-ident", "value"),
            Input("nspek-versjon-dropdown", "value"),
        )
        def create_info_cards_skjoennslignet(
            aar: str, orgnr_foretak: str, sekvensnummer: int
        ) -> str:
            """Returns a with the values for info card skjoennslignet inn the nspek module."""
            if not aar or not orgnr_foretak or not sekvensnummer:
                return ""

            with get_nspek_connection() as conn:
                if not has_data(conn, orgnr_foretak, aar):
                    return ""

                df = get_skjoennslignet(
                    conn=conn,
                    sekvensnummer=sekvensnummer,
                )

            if df.empty:
                return "Nei"

            skjoennslignet = "Ja"

            return skjoennslignet

        @callback(
            Output(
                component_id="nspek-info-card-konstruert",
                component_property="value",
            ),
            Input("var-aar", "value"),
            Input("var-ident", "value"),
            Input("nspek-versjon-dropdown", "value"),
        )
        def create_info_cards_konstruert(
            aar: str, orgnr_foretak: str, sekvensnummer: int
        ) -> str:
            """Returns whether the selected NSPEK version is constructed."""
            if not aar or not orgnr_foretak or not sekvensnummer:
                return ""

            with get_nspek_connection() as conn:
                if not has_data(conn, orgnr_foretak, aar):
                    return ""

                df = get_konstruert(
                    conn=conn,
                    sekvensnummer=sekvensnummer,
                )

            if df.empty:
                return "Nei"

            return "Ja"

        @callback(
            Output("nspek-balansedata-grid", "rowData"),
            Output("nspek-balansedata-grid", "columnDefs"),
            # Input("btn-hent-data", "n_clicks"),
            Input("refresh-manager", "data"),
            Input("var-aar", "value"),
            Input("var-ident", "value"),
            Input("toggle-show-blank-values-balanse", "value"),
            Input("nspek-versjon-dropdown", "value"),
            Input("nspek-versjon-dropdown-compare", "value"),
            Input("toggle-show-petroleum-fields-balanse", "value"),
        )
        def show_balanseregnskap(
            # n_clicks,
            refresh_data,
            aar: str,
            orgnr_foretak: str,
            toggle_blank: list[str],
            sekvensnummer: int,
            sekvens_compare: int | None,
            toggle_petroleum: list[str],
        ):

            if not aar or not orgnr_foretak:
                raise PreventUpdate

            if refresh_data and refresh_data.get("status") == "invalid_search":
                return [], []

            df = build_regnskap_dataframe(
                regnskapstype="balanseregnskap",
                structure=BALANSE_STRUCTURE,
                aar=aar,
                orgnr_foretak=orgnr_foretak,
                toggle_blank=toggle_blank,
                sekvensnummer=sekvensnummer,
                sekvens_compare=sekvens_compare,
                toggle_petroleum=toggle_petroleum,
            )

            row_data = df.to_dict("records")

            column_defs = build_column_defs(sekvens_compare, can_write=self.can_write)

            return row_data, column_defs

        @callback(
            Output("nspek-resultatdata-grid", "rowData"),
            Output("nspek-resultatdata-grid", "columnDefs"),
            # Input("btn-hent-data", "n_clicks"),
            Input("refresh-manager", "data"),
            Input("var-aar", "value"),
            Input("var-ident", "value"),
            Input("toggle-show-blank-values-resultat", "value"),
            Input("nspek-versjon-dropdown", "value"),
            Input("nspek-versjon-dropdown-compare", "value"),
            Input("toggle-show-petroleum-fields-resultat", "value"),
            Input("toggle-show-ifrs-fields-resultat", "value"),
        )
        def show_resultatregnskap(
            # n_clicks,
            refresh_data,
            aar: str,
            orgnr_foretak: str,
            toggle_blank: list[str],
            sekvensnummer: int,
            sekvens_compare: int | None,
            toggle_petroleum: list[str],
            toggle_ifrs: list[str],
        ):

            if not aar or not orgnr_foretak:
                raise PreventUpdate

            if refresh_data and refresh_data.get("status") == "invalid_search":
                return [], []

            df = build_regnskap_dataframe(
                regnskapstype="resultatregnskap",
                structure=RESULTAT_STRUCTURE,
                aar=aar,
                orgnr_foretak=orgnr_foretak,
                toggle_blank=toggle_blank,
                sekvensnummer=sekvensnummer,
                sekvens_compare=sekvens_compare,
                toggle_petroleum=toggle_petroleum,
                toggle_ifrs=toggle_ifrs,
            )

            row_data = df.to_dict("records")

            column_defs = build_column_defs(sekvens_compare, can_write=self.can_write)

            return row_data, column_defs

        @callback(
            Output("nspek-varelager-grid", "rowData"),
            Output("nspek-varelager-grid", "columnDefs"),
            # Input("btn-hent-data", "n_clicks"),
            Input("refresh-manager", "data"),
            Input("var-aar", "value"),
            Input("var-ident", "value"),
            Input("nspek-versjon-dropdown", "value"),
            Input("nspek-versjon-dropdown-compare", "value"),
            Input("nspek-versjon-dropdown-compare", "options"),
        )
        def show_varelager(
            # n_clicks,
            refresh_data,
            aar: str,
            orgnr_foretak: str,
            sekvensnummer: int,
            sekvens_compare: int | None,
            compare_options: list | None,
        ):
            if not aar or not orgnr_foretak or not sekvensnummer:
                raise PreventUpdate

            if refresh_data and refresh_data.get("status") == "invalid_search":
                return [], []

            df = build_varelager_dataframe(
                orgnr_foretak=orgnr_foretak,
                sekvensnummer=sekvensnummer,
                sekvens_compare=sekvens_compare,
            )

            # Finn labelen til valgt sammenligningsversjon
            compare_label = None

            if sekvens_compare is not None:
                compare_label = next(
                    (
                        option["label"]
                        for option in (compare_options or [])
                        if option["value"] == sekvens_compare
                    ),
                    str(sekvens_compare),
                )

                # Fjern eventuell tilleggsinformasjon som "(konstruert)" eller "(editert)"
                compare_label = compare_label.split(" (", maxsplit=1)[0]

            row_data = df.to_dict("records")

            column_defs = build_varelager_column_defs(
                sekvensnummer=sekvensnummer,
                sekvens_compare=sekvens_compare,
                compare_label=compare_label,
            )

            return row_data, column_defs

        @callback(
            Output("alert_store", "data", allow_duplicate=True),
            Output("refresh-manager", "data", allow_duplicate=True),
            Output("modal-negative-value", "is_open", allow_duplicate=True),
            Output("pending-regnskap-edit", "data", allow_duplicate=True),
            Output("negative-value-modal-body", "children"),
            Input("nspek-balansedata-grid", "cellValueChanged"),
            State("alert_store", "data"),
            State("refresh-manager", "data"),
            prevent_initial_call=True,
        )
        def edit_balanseregnskap(edited, alert_store, refresh_data):
            return handle_regnskap_edit(
                edited,
                alert_store,
                refresh_data,
                regnskapstype="balanseregnskap",
                refresh_key="balanse",
                can_write=self.can_write,
            )

        @callback(
            Output("alert_store", "data", allow_duplicate=True),
            Output("refresh-manager", "data", allow_duplicate=True),
            Output("modal-negative-value", "is_open", allow_duplicate=True),
            Output("pending-regnskap-edit", "data", allow_duplicate=True),
            Output("negative-value-modal-body", "children", allow_duplicate=True),
            Input("nspek-resultatdata-grid", "cellValueChanged"),
            State("alert_store", "data"),
            State("refresh-manager", "data"),
            prevent_initial_call=True,
        )
        def edit_resultatregnskap(edited, alert_store, refresh_data):
            return handle_regnskap_edit(
                edited,
                alert_store,
                refresh_data,
                regnskapstype="resultatregnskap",
                refresh_key="resultat",
                can_write=self.can_write,
            )

        @callback(
            Output("modal-negative-value", "is_open", allow_duplicate=True),
            Output("pending-regnskap-edit", "data", allow_duplicate=True),
            Output("alert_store", "data", allow_duplicate=True),
            Output("refresh-manager", "data", allow_duplicate=True),
            Input("btn-confirm-negative-edit", "n_clicks"),
            State("pending-regnskap-edit", "data"),
            State("alert_store", "data"),
            State("refresh-manager", "data"),
            prevent_initial_call=True,
        )
        def confirm_negative(_, pending, alert_store, refresh_data):
            if not self.can_write:
                raise PreventUpdate

            if not pending:
                raise PreventUpdate

            try:
                with get_nspek_connection() as conn:
                    user = os.getenv("DAPLA_USER", "")[:3]

                    conn.raw_sql(f"SET nspek_app.user_id = '{user}'")
                    conn.raw_sql("SET nspek_app.process_type = 'editering'")

                    save_regnskap_value(
                        conn,
                        pending["regnskapstype"],
                        pending["sekvensnummer"],
                        pending["post"],
                        pending["value"],
                    )

                    run_controls_changed_fields_for_sekvensnummer(
                        conn,
                        pending["sekvensnummer"],
                        changed_fields=[pending["post"]],
                    )

                alert_store = [
                    create_alert(
                        f"{pending['post']} oppdatert til {pending['value']}",
                        "success",
                        ephemeral=True,
                    ),
                    *alert_store,
                ]

            except Exception as e:
                logger.error(e, exc_info=True)

                alert_store = [
                    create_alert(
                        f"Feil: {str(e)[:80]}",
                        "warning",
                        ephemeral=True,
                    ),
                    *alert_store,
                ]

            refresh_data = trigger_refresh(refresh_data, pending["refresh_key"])

            return False, None, alert_store, refresh_data

        @callback(
            Output("modal-negative-value", "is_open", allow_duplicate=True),
            Output("pending-regnskap-edit", "data", allow_duplicate=True),
            Input("btn-cancel-negative-edit", "n_clicks"),
            prevent_initial_call=True,
        )
        def cancel_negative(_):
            """Cancels negative value edit.

            Example use: modal cancel button.
            """
            return False, None

        @callback(
            Output("nspek-info-card-organisasjonsnummer", "value"),
            Output("nspek-info-card-aar", "value"),
            Input("var-ident", "value"),
            Input("var-aar", "value"),
        )
        def sync_ui_fields(orgnr, aar):
            if not orgnr or not aar:
                raise PreventUpdate

            return orgnr, aar

        @callback(
            self.variableselector.get_output_object("ident"),
            self.variableselector.get_output_object("aar"),
            self.variableselector.get_output_object("foretak"),
            Output("refresh-manager", "data", allow_duplicate=True),
            Output("alert_store", "data", allow_duplicate=True),
            # Input("btn-hent-data", "n_clicks"),
            Input("nspek-info-card-organisasjonsnummer", "n_submit"),
            Input("nspek-info-card-aar", "n_submit"),
            State("nspek-info-card-organisasjonsnummer", "value"),
            State("nspek-info-card-aar", "value"),
            State("refresh-manager", "data"),
            State("alert_store", "data"),
            prevent_initial_call=True,
        )
        def update_variableselector(
            # n_clicks,
            orgnr_submit,
            aar_submit,
            orgnr,
            aar,
            refresh_data,
            alert_store,
        ):

            alert_store = alert_store or []
            refresh_data = dict(refresh_data or {})

            refresh_data["close_search_windows"] = time.time_ns()

            orgnr = clean_whitespace(orgnr)

            ok_org, msg_org = validate_orgnr(orgnr)
            if not ok_org:
                refresh_data = trigger_refresh(refresh_data, "invalid_search")
                return (
                    no_update,
                    no_update,
                    no_update,
                    refresh_data,
                    [
                        create_alert(msg_org, "warning", ephemeral=True),
                        *alert_store,
                    ],
                )

            ok_aar, msg_aar = validate_aar(aar)
            if not ok_aar:
                refresh_data = trigger_refresh(refresh_data, "invalid_search")
                return (
                    no_update,
                    no_update,
                    no_update,
                    refresh_data,
                    [
                        create_alert(msg_aar, "warning", ephemeral=True),
                        *alert_store,
                    ],
                )

            if not orgnr_exists_in_bof(orgnr):
                refresh_data = trigger_refresh(refresh_data, "invalid_search")
                return (
                    no_update,
                    no_update,
                    no_update,
                    refresh_data,
                    [
                        create_alert(
                            f"Organisasjonsnummer {orgnr} finnes ikke i BOF",
                            "warning",
                            ephemeral=True,
                        ),
                        *alert_store,
                    ],
                )

            with get_nspek_connection() as conn:
                nspek_has_data = has_data(conn, orgnr, aar)

            if not nspek_has_data:
                refresh_data = trigger_refresh(refresh_data, "invalid_search")
                return (
                    no_update,
                    no_update,
                    no_update,
                    refresh_data,
                    [
                        create_alert(
                            f"Ingen data funnet for orgnr {orgnr} og årgang {aar} i NSPEK",
                            "warning",
                            ephemeral=True,
                        ),
                        *alert_store,
                    ],
                )

            refresh_data = trigger_refresh(refresh_data, "valid_search")

            return orgnr, aar, orgnr, refresh_data, alert_store

        @callback(
            Output("nspek-versjon-dropdown", "options"),
            Output("nspek-versjon-dropdown", "value"),
            Input("var-ident", "value"),
            Input("var-aar", "value"),
            Input("refresh-manager", "data"),
        )
        def load_versions(orgnr, aar, refresh_data):
            if refresh_data and refresh_data.get("status") == "invalid_search":
                return [], None

            if not orgnr or not aar:
                raise PreventUpdate

            with get_nspek_connection() as conn:
                if not has_data(conn, orgnr, aar):
                    return [], None

                df = get_versions(conn, orgnr, aar)

                if df.empty:
                    return [], None

                df = add_update_counts(conn, df)

                constructed_sequences = get_constructed_sequences(
                    conn,
                    df["sekvensnummer"].tolist(),
                )

                df["label"] = df.apply(
                    lambda row: (
                        row["label"]
                        + (
                            " (konstruert)"
                            if row["sekvensnummer"] in constructed_sequences
                            else (" (editert)" if row["antall_endringer"] > 0 else "")
                        )
                    ),
                    axis=1,
                )

            options = [
                {
                    "label": row["label"],
                    "value": row["sekvensnummer"],
                }
                for _, row in df.iterrows()
            ]

            default_value = get_default_version(df)

            return options, default_value

        @callback(
            Output("nspek-version-warning", "style"),
            Output("nspek-version-warning", "children"),
            Output("nspek-version-warning-closed", "data"),
            Input("nspek-versjon-dropdown", "value"),
            Input("var-ident", "value"),
            Input("var-aar", "value"),
            Input("close-version-warning", "n_clicks"),
            State("nspek-version-warning-closed", "data"),
        )
        def toggle_version_warning(selected_sekvens, orgnr, aar, close_clicks, closed):
            if close_clicks:
                return {"display": "none"}, "", True

            if not selected_sekvens or not orgnr or not aar:
                return {"display": "none"}, "", False

            with get_nspek_connection() as conn:
                if not has_data(conn, orgnr, aar):
                    return {"display": "none"}, "", False

                df = get_versions(conn, orgnr, aar)

            if df.empty:
                return {"display": "none"}, "", False

            latest_sekvens = df.sort_values(
                by=["dato_mottatt", "sekvensnummer"], ascending=[False, False]
            ).iloc[0]["sekvensnummer"]

            if selected_sekvens != latest_sekvens:
                return (
                    {"display": "flex"},
                    self.create_dialog(
                        variant="info",
                        title="Ikke siste versjon",
                        message="Du ser nå ikke på siste innsendte versjon i NSPEK. Hvis du vil se site versjon må du velge den i listen over.",
                    ),
                    False,
                )

            return {"display": "none"}, "", False

        @callback(
            Output("nspek-versjon-dropdown-compare", "options"),
            Output("nspek-versjon-dropdown-compare", "value"),
            Input("var-ident", "value"),
            Input("var-aar", "value"),
            Input("refresh-manager", "data"),
        )
        def load_compare_options(orgnr, aar, refresh_data):

            if refresh_data and refresh_data.get("status") == "invalid_search":
                return [], None

            if not orgnr or not aar:
                raise PreventUpdate

            options = []

            with get_nspek_connection() as conn:
                # 1. Legg inn alle versjoner for valgt år
                df_current = get_versions(
                    conn,
                    orgnr,
                    aar,
                )

                if not df_current.empty:
                    df_current = add_update_counts(
                        conn,
                        df_current,
                    )

                    constructed_sequences = get_constructed_sequences(
                        conn,
                        df_current["sekvensnummer"].tolist(),
                    )

                    df_current["label"] = df_current.apply(
                        lambda row: (
                            row["label"]
                            + (
                                " (konstruert)"
                                if row["sekvensnummer"] in constructed_sequences
                                else (
                                    " (editert)" if row["antall_endringer"] > 0 else ""
                                )
                            )
                        ),
                        axis=1,
                    )

                    options.extend(
                        [
                            {
                                "label": row["label"],
                                "value": row["sekvensnummer"],
                            }
                            for _, row in df_current.iterrows()
                        ]
                    )

                # 2. Legg til én default-versjon fra andre år
                available_years = get_available_years(
                    conn,
                    orgnr,
                )

                for year in available_years:
                    year_str = str(year)

                    if year_str == str(aar):
                        continue

                    df_year = get_versions(
                        conn,
                        orgnr,
                        year_str,
                    )

                    if df_year.empty:
                        continue

                    df_year = add_update_counts(
                        conn,
                        df_year,
                    )

                    default_seq = get_default_version(
                        df_year,
                    )

                    options.append(
                        {
                            "label": f"{year_str}",
                            "value": default_seq,
                        }
                    )

            return options, None

        @callback(
            Output("btn-vis-editeringslogg", "disabled"),
            Input("nspek-tabs", "value"),
        )
        def toggle_editeringslogg_button(active_tab):
            return active_tab not in ["Resultat", "Balanse"]

        @callback(
            Output("nspek-editeringslogg-grid", "rowData"),
            Output("modal-editeringslogg-title", "children"),
            Input("btn-vis-editeringslogg", "n_clicks"),
            State("nspek-versjon-dropdown", "value"),
            State("nspek-tabs", "value"),
            State("var-ident", "value"),
            prevent_initial_call=True,
        )
        def load_logg(n_clicks, sekvensnummer, active_tab, orgnr):
            if not sekvensnummer:
                raise PreventUpdate

            if active_tab == "Balanse":
                table = "balanseregnskap.tema_balanse_hist"
                regnskapstype = "balanseregnskap"
                regnskapstittel = "Balanseregnskap"
            elif active_tab == "Resultat":
                table = "resultatregnskap.tema_resultat_hist"
                regnskapstype = "resultatregnskap"
                regnskapstittel = "Resultatregnskap"
            else:
                raise PreventUpdate

            title = f"Editeringslogg - {regnskapstittel} ({orgnr})"

            query = f"""
                SELECT *
                FROM {table}
                WHERE sekvensnummer = {sekvensnummer}
                ORDER BY felt, hist_id DESC
            """
            # WHERE sekvensnummer = {sekvensnummer} and process_type = 'editering'   ### Må se an brukerbehov hvilken som skal brukes.
            with get_nspek_connection() as conn:
                cursor = conn.raw_sql(query)

                rows = cursor.fetchall()
                columns = [col[0] for col in cursor.description]

                df = pd.DataFrame(rows, columns=columns)

                post_descriptions = post_description_data(regnskapstype)

                post_descriptions["felt"] = post_descriptions["felt"].astype(str)
                df["felt"] = df["felt"].astype(str)

                df = post_descriptions.merge(df, how="right", on="felt")

                df["endret_dato"] = pd.to_datetime(
                    df["endret_dato"], format="ISO8601", utc=True
                ).dt.strftime("%Y-%m-%d %H:%M")

            return df.to_dict("records"), title

        @callback(
            Output("kommentar-text", "value"),
            Output("nspek-info-card-endret-av", "value"),
            Output("nspek-info-card-endret-dato", "value"),
            Input("var-ident", "value"),
            Input("alert_store", "data"),
        )
        def load_kommentar(orgnr, alert_store):
            if not orgnr:
                raise PreventUpdate

            query = f"""
                SELECT
                    kommentar,
                    opprettet_av,
                    opprettet
                FROM nspek_core.kommentarfelt_test_2
                WHERE orgnr = '{orgnr}'
                AND nivaa = 'generell'
                AND aktiv = true
                ORDER BY opprettet DESC
                LIMIT 1
            """

            with get_nspek_connection() as conn:
                cursor = conn.raw_sql(query)
                rows = cursor.fetchall()
                columns = [col[0] for col in cursor.description]

            df = pd.DataFrame(rows, columns=columns)

            if df.empty:
                return "", "", ""

            row = df.iloc[0]

            kommentar = row["kommentar"] or ""
            endret_av = row["opprettet_av"] or ""
            endret_dato = (
                pd.to_datetime(row["opprettet"], format="ISO8601", utc=True).strftime(
                    "%Y-%m-%d %H:%M"
                )
                if pd.notna(row["opprettet"])
                else ""
            )

            return kommentar, endret_av, endret_dato

        @callback(
            Output("alert_store", "data", allow_duplicate=True),
            Input("btn-save-kommentar", "n_clicks"),
            State("var-ident", "value"),
            State("kommentar-text", "value"),
            State("alert_store", "data"),
            prevent_initial_call=True,
        )
        def save_kommentar(n_clicks, orgnr, kommentar, alert_store):
            if not self.can_write:
                raise PreventUpdate

            if not orgnr:
                raise PreventUpdate

            kommentar = kommentar or ""

            query_deactivate = f"""
                UPDATE nspek_core.kommentarfelt_test_2
                SET aktiv = false
                WHERE orgnr = '{orgnr}'
                AND nivaa = 'generell'
                AND aktiv = true
            """

            query_insert = f"""
                INSERT INTO nspek_core.kommentarfelt_test_2 (
                    orgnr,
                    nivaa,
                    kommentar,
                    versjon,
                    aktiv,
                    opprettet,
                    opprettet_av
                )
                VALUES (
                    '{orgnr}',
                    'generell',
                    '{kommentar.replace("'", "''")}',
                    1,
                    true,
                    NOW(),
                    current_setting('nspek_app.user_id')
                )
            """

            try:
                with get_nspek_connection() as conn:
                    dapla_user = os.getenv("DAPLA_USER", None)[:3]
                    PROCESS_TYPE = "editering"
                    conn.raw_sql(f"SET nspek_app.user_id = {dapla_user}")
                    conn.raw_sql(f"SET nspek_app.process_type = {PROCESS_TYPE}")
                    conn.raw_sql(query_deactivate)
                    conn.raw_sql(query_insert)

                alert_store = [
                    create_alert("Kommentar lagret", "success", ephemeral=True),
                    *alert_store,
                ]

            except Exception as e:
                alert_store = [
                    create_alert(
                        f"Feil ved lagring: {str(e)[:100]}",
                        "warning",
                        ephemeral=True,
                    ),
                    *alert_store,
                ]

            return alert_store

        @callback(
            Output("alert_store", "data", allow_duplicate=True),
            Output("input-felt", "value"),
            Output("input-felt-kommentar", "value"),
            Output("refresh-manager", "data", allow_duplicate=True),
            Input("btn-save-feltkommentar", "n_clicks"),
            State("var-ident", "value"),
            State("input-felt", "value"),
            State("input-felt-kommentar", "value"),
            State("alert_store", "data"),
            State("refresh-manager", "data"),
            prevent_initial_call=True,
        )
        def save_feltkommentar(
            n_clicks, orgnr, felt, kommentar, alert_store, refresh_data
        ):
            if not self.can_write:
                raise PreventUpdate

            if not orgnr:
                raise PreventUpdate

            if felt is None:
                return (
                    [
                        create_alert("Felt må fylles ut", "warning", ephemeral=True),
                        *alert_store,
                    ],
                    None,
                    "",
                )

            try:
                felt = int(felt)
            except ValueError:
                return (
                    [
                        create_alert("Felt må være tall", "warning", ephemeral=True),
                        *alert_store,
                    ],
                    None,
                    "",
                )

            kommentar = kommentar or ""

            query_deactivate = f"""
                UPDATE nspek_core.kommentarfelt_test_2
                SET aktiv = false
                WHERE orgnr = '{orgnr}'
                AND nivaa = 'variabel'
                AND variabel = '{felt}'
                AND aktiv = true
            """

            query_insert = f"""
                INSERT INTO nspek_core.kommentarfelt_test_2 (
                    orgnr,
                    nivaa,
                    variabel,
                    kommentar,
                    versjon,
                    aktiv,
                    opprettet,
                    opprettet_av
                )
                VALUES (
                    '{orgnr}',
                    'variabel',
                    '{felt}',
                    '{kommentar.replace("'", "''")}',
                    1,
                    true,
                    NOW(),
                    current_setting('nspek_app.user_id')
                )
            """

            try:
                with get_nspek_connection() as conn:
                    dapla_user = os.getenv("DAPLA_USER", None)[:3]
                    PROCESS_TYPE = "editering"
                    conn.raw_sql(f"SET nspek_app.user_id = {dapla_user}")
                    conn.raw_sql(f"SET nspek_app.process_type = {PROCESS_TYPE}")
                    conn.raw_sql(query_deactivate)
                    conn.raw_sql(query_insert)

                alert_store = [
                    create_alert("Feltkommentar lagret", "success", ephemeral=True),
                    *alert_store,
                ]

            except Exception as e:
                alert_store = [
                    create_alert(f"Feil: {str(e)[:100]}", "warning", ephemeral=True),
                    *alert_store,
                ]

            refresh_data = trigger_refresh(refresh_data, "comments")

            return alert_store, None, "", refresh_data

        @callback(
            Output("nspek-feltkommentar-grid", "rowData"),
            Input("var-ident", "value"),
            Input("btn-save-feltkommentar", "n_clicks"),
            Input("refresh-manager", "data"),
            Input("toggle-show-inactive", "value"),
        )
        def load_feltkommentarer(orgnr, _, refresh_data, toggle_inactive):

            if not orgnr:
                raise PreventUpdate

            query = f"""
                SELECT
                    id,
                    variabel AS felt,
                    kommentar,
                    opprettet_av,
                    opprettet,
                    aktiv
                FROM nspek_core.kommentarfelt_test_2
                WHERE orgnr = '{orgnr}'
                AND nivaa = 'variabel'
                ORDER BY opprettet DESC
            """

            with get_nspek_connection() as conn:
                cursor = conn.raw_sql(query)
                rows = cursor.fetchall()
                columns = [col[0] for col in cursor.description]

            df = pd.DataFrame(rows, columns=columns)

            if df.empty:
                return []

            df["aktiv"] = df["aktiv"].astype(bool)

            if "show_inactive" not in toggle_inactive:
                df = df[df["aktiv"] == True]

            df["opprettet"] = pd.to_datetime(
                df["opprettet"], format="ISO8601", utc=True
            ).dt.strftime("%Y-%m-%d %H:%M")

            return df.to_dict("records")

        @callback(
            Output("nspek-feltkommentar-grid", "rowData", allow_duplicate=True),
            Output("alert_store", "data", allow_duplicate=True),
            Output("refresh-manager", "data", allow_duplicate=True),
            Input("nspek-feltkommentar-grid", "cellValueChanged"),
            State("var-ident", "value"),
            State("alert_store", "data"),
            State("toggle-show-inactive", "value"),
            State("refresh-manager", "data"),
            prevent_initial_call=True,
        )
        def toggle_feltkommentar_aktiv(
            edited, orgnr, alert_store, toggle_inactive, refresh_data
        ):
            if not self.can_write:
                raise PreventUpdate

            logger.debug(f"edited: {edited}\norgnr: {orgnr}\n")

            refresh_data = refresh_data or {}

            if not edited or not orgnr:
                raise PreventUpdate

            try:
                row = edited[0]["data"]
                kommentar_id = row["id"]
                felt = row["felt"]
                new_value = row["aktiv"]

                if new_value is True:
                    query_deactivate_others = f"""
                        UPDATE nspek_core.kommentarfelt_test_2
                        SET aktiv = false
                        WHERE orgnr = '{orgnr}'
                        AND nivaa = 'variabel'
                        AND variabel = '{felt}'
                    """

                    query_activate = f"""
                        UPDATE nspek_core.kommentarfelt_test_2
                        SET aktiv = true
                        WHERE id = {kommentar_id}
                    """

                    with get_nspek_connection() as conn:
                        conn.raw_sql(query_deactivate_others)
                        conn.raw_sql(query_activate)

                    msg = f"Aktivert kommentar for felt {felt}"

                else:
                    query_deactivate = f"""
                        UPDATE nspek_core.kommentarfelt_test_2
                        SET aktiv = false
                        WHERE id = {kommentar_id}
                    """

                    with get_nspek_connection() as conn:
                        conn.raw_sql(query_deactivate)

                    msg = f"Deaktivert kommentar for felt {felt}"

                alert_store = [
                    create_alert(msg, "success", ephemeral=True),
                    *(alert_store or []),
                ]

                refresh_data = trigger_refresh(refresh_data, "comments")

                return (
                    load_feltkommentarer(orgnr, None, edited, toggle_inactive),
                    alert_store,
                    refresh_data,
                )

            except Exception as e:
                logger.error(e, exc_info=True)

                alert_store = [
                    create_alert(
                        f"Oppdatering feilet: {str(e)[:80]}",
                        "warning",
                        ephemeral=True,
                    ),
                    *(alert_store or []),
                ]

                return (
                    load_feltkommentarer(orgnr, None, edited, toggle_inactive),
                    alert_store,
                    refresh_data,
                )

        @callback(
            Output("toggle-show-petroleum-fields-balanse", "value"),
            Output("toggle-show-petroleum-fields-resultat", "value"),
            Input("var-ident", "value"),
        )
        def set_default_petroleum_toggle(orgnr):
            if not orgnr:
                return [], []

            if str(orgnr) in PETROLEUM_ORGNR:
                return ["show_petroleum"], ["show_petroleum"]

            return [], []

        @callback(
            Output("toggle-show-ifrs-fields-resultat", "value"),
            Input("var-aar", "value"),
            Input("var-ident", "value"),
            Input("nspek-versjon-dropdown", "value"),
            Input("nspek-versjon-dropdown-compare", "value"),
        )
        def set_default_ifrs_toggle(
            aar: str,
            orgnr_foretak: str,
            sekvensnummer: int,
            sekvens_compare: int | None,
        ):
            if not aar or not orgnr_foretak or not sekvensnummer:
                return []

            with get_nspek_connection() as conn:
                if not has_data(conn, orgnr_foretak, aar):
                    return []

                if has_ifrs_values(conn, sekvensnummer, sekvens_compare):
                    return ["show_ifrs"]

            return []

        @callback(
            Output("modal-kommentarer", "is_open"),
            Input("btn-vis-kommentarer", "n_clicks"),
            Input("btn-lukk-kommentarer", "n_clicks"),
            prevent_initial_call=True,
        )
        def toggle_kommentar_modal(open_clicks, close_clicks):
            if ctx.triggered_id == "btn-vis-kommentarer":
                return True

            return False

        @callback(
            Output("modal-generell-kommentar-historikk", "is_open"),
            Input("btn-generell-kommentar-historikk", "n_clicks"),
            Input("close-generell-historikk", "n_clicks"),
            State("modal-generell-kommentar-historikk", "is_open"),
        )
        def toggle_modal_kommentar_historikk(open_click, close_click, is_open):
            if open_click or close_click:
                return not is_open
            return is_open

        @callback(
            Output("generell-kommentar-historikk-grid", "rowData"),
            Output("modal-generell-kommentar-historikk-title", "children"),
            Input("btn-generell-kommentar-historikk", "n_clicks"),
            State("var-ident", "value"),
            prevent_initial_call=True,
        )
        def load_kommentar_historikk(n_clicks, orgnr):

            if not orgnr:
                raise PreventUpdate

            query = f"""
                SELECT
                    id,
                    kommentar,
                    opprettet,
                    opprettet_av,
                    aktiv
                FROM nspek_core.kommentarfelt_test_2
                WHERE orgnr = '{orgnr}'
                AND nivaa = 'generell'
                ORDER BY opprettet DESC
            """

            with get_nspek_connection() as conn:
                cursor = conn.raw_sql(query)
                rows = cursor.fetchall()
                columns = [col[0] for col in cursor.description]

            df = pd.DataFrame(rows, columns=columns)

            if df.empty:
                return [], "Ingen historikk funnet"

            df["aktiv"] = df["aktiv"].astype(bool)

            df["opprettet"] = pd.to_datetime(
                df["opprettet"], format="ISO8601", utc=True
            ).dt.strftime("%Y-%m-%d %H:%M")

            title = f"Generell kommentar - historikk ({orgnr})"

            return df.to_dict("records"), title

        @callback(
            Output(
                "generell-kommentar-historikk-grid", "rowData", allow_duplicate=True
            ),
            Output("alert_store", "data", allow_duplicate=True),
            Input("generell-kommentar-historikk-grid", "cellValueChanged"),
            State("var-ident", "value"),
            State("alert_store", "data"),
            prevent_initial_call=True,
        )
        def toggle_kommentar_aktiv(edited, orgnr, alert_store):
            if not self.can_write:
                raise PreventUpdate

            if not edited or not orgnr:
                raise PreventUpdate

            try:
                row = edited[0]["data"]
                kommentar_id = row["id"]
                new_value = row["aktiv"]

                if new_value is True:
                    query_deactivate = f"""
                        UPDATE nspek_core.kommentarfelt_test_2
                        SET aktiv = false
                        WHERE orgnr = '{orgnr}'
                        AND nivaa = 'generell'
                    """

                    query_activate = f"""
                        UPDATE nspek_core.kommentarfelt_test_2
                        SET aktiv = true
                        WHERE id = {kommentar_id}
                    """

                    msg = "Kommentar aktivert"

                    with get_nspek_connection() as conn:
                        conn.raw_sql(query_deactivate)
                        conn.raw_sql(query_activate)

                else:
                    query = f"""
                        UPDATE nspek_core.kommentarfelt_test_2
                        SET aktiv = false
                        WHERE id = {kommentar_id}
                    """

                    msg = "Kommentar deaktivert"

                    with get_nspek_connection() as conn:
                        conn.raw_sql(query)

                query_reload = f"""
                    SELECT
                        id,
                        kommentar,
                        opprettet,
                        opprettet_av,
                        aktiv
                    FROM nspek_core.kommentarfelt_test_2
                    WHERE orgnr = '{orgnr}'
                    AND nivaa = 'generell'
                    ORDER BY opprettet DESC
                """

                with get_nspek_connection() as conn:
                    cursor = conn.raw_sql(query_reload)
                    rows = cursor.fetchall()
                    columns = [col[0] for col in cursor.description]

                df = pd.DataFrame(rows, columns=columns)
                df["aktiv"] = df["aktiv"].astype(bool)
                df["opprettet"] = pd.to_datetime(
                    df["opprettet"], format="ISO8601", utc=True
                ).dt.strftime("%Y-%m-%d %H:%M")

                alert_store = [
                    create_alert(msg, "success", ephemeral=True),
                    *(alert_store or []),
                ]

                return df.to_dict("records"), alert_store

            except Exception as e:
                logger.error(e, exc_info=True)

                alert_store = [
                    create_alert(
                        f"Oppdatering feilet: {str(e)[:80]}",
                        "warning",
                        ephemeral=True,
                    ),
                    *(alert_store or []),
                ]

                return no_update, alert_store

        @callback(
            Output("nspek-kontrollutslag-grid", "rowData"),
            Output("nspek-kontrollutslag-tab", "className"),
            Input("run-controls-btn", "n_clicks"),
            Input("refresh-manager", "data"),
            Input("nspek-versjon-dropdown", "value"),
        )
        def load_or_run_kontrollutslag(n_clicks, refresh_data, sekvensnummer):
            base_class = "nspek-kontrollutslag-tab"

            if not sekvensnummer:
                return [], base_class

            if refresh_data and refresh_data.get("status") == "invalid_search":
                return [], base_class

            with get_nspek_connection() as conn:
                instance = NspekControls(
                    time_units=["aar"],
                    applies_to_subset={},
                )

                kontroller_df = instance.get_current_kontroller()
                kontroller_lookup = kontroller_df.set_index(
                    ["aar", "kontrollid"]
                ).to_dict("index")

                if ctx.triggered_id == "run-controls-btn":
                    if not self.can_write:
                        raise PreventUpdate
                    run_all_controls_for_sekvensnummer(conn, int(sekvensnummer))

                df = instance.get_current_kontrollutslag(
                    sekvensnummer=int(sekvensnummer),
                )

            if df.empty:
                return [], base_class

            df["skildring"] = df.apply(
                lambda row: kontroller_lookup.get(
                    (row["aar"], row["kontrollid"]), {}
                ).get("skildring"),
                axis=1,
            )
            df["tema"] = df.apply(
                lambda row: kontroller_lookup.get(
                    (row["aar"], row["kontrollid"]), {}
                ).get("tema"),
                axis=1,
            )

            has_issues = df["utslag"].any()
            tab_class = f"{base_class} has-issues" if has_issues else base_class

            return df.to_dict("records"), tab_class

        @callback(
            Output("alert_store", "data", allow_duplicate=True),
            Output("refresh-manager", "data", allow_duplicate=True),
            Input("var-ident", "value"),
            Input("var-aar", "value"),
            State("alert_store", "data"),
            State("refresh-manager", "data"),
            prevent_initial_call=True,
        )
        def validate_nspek_data_exists(orgnr, aar, alert_store, refresh_data):
            """Validates that orgnr/year exists in NSPEK registrering table.

            Example use: triggered when variable selector updates.
            """
            alert_store = alert_store or []

            if not orgnr or not aar:
                raise PreventUpdate

            with get_nspek_connection() as conn:
                nspek_has_data = has_data(conn, orgnr, aar)

            if not nspek_has_data:
                refresh_data = trigger_refresh(refresh_data, "invalid_search")

                alert_store = [
                    create_alert(
                        (f"Ingen data funnet for orgnr {orgnr} og år {aar} i NSPEK"),
                        "warning",
                        ephemeral=True,
                    ),
                    *alert_store,
                ]

                return alert_store, refresh_data

            refresh_data = trigger_refresh(refresh_data, "valid_search")

            return alert_store, refresh_data

        @callback(
            Output("feltkommentar-store", "data"),
            Input("nspek-resultatdata-grid", "cellClicked"),
            Input("nspek-balansedata-grid", "cellClicked"),
            State("nspek-resultatdata-grid", "rowData"),
            State("nspek-balansedata-grid", "rowData"),
            prevent_initial_call=True,
        )
        def open_feltkommentar_modal(
            resultat_cell,
            balanse_cell,
            resultat_rows,
            balanse_rows,
        ):

            trigger = ctx.triggered_id

            if trigger == "nspek-resultatdata-grid":
                cell = resultat_cell
                rows = resultat_rows
                grid = "resultat"

            elif trigger == "nspek-balansedata-grid":
                cell = balanse_cell
                rows = balanse_rows
                grid = "balanse"

            else:
                raise PreventUpdate

            if not cell:
                raise PreventUpdate

            if cell["colId"] != "har_feltkommentar":
                raise PreventUpdate

            if not rows:
                raise PreventUpdate

            row = rows[cell["rowIndex"]]

            if not row.get("post") or row.get("is_ui_sum", False):
                raise PreventUpdate

            return {
                "grid": grid,
                "post": row["post"],
                "beskrivelse": row["beskrivelse"],
                "existing_comment": row.get("feltkommentar_tekst", ""),
            }

        @callback(
            Output("feltkommentar-modal", "is_open"),
            Output("feltkommentar-modal-title", "children"),
            Output("feltkommentar-modal-textarea", "value"),
            Output("feltkommentar-modal-delete", "style"),
            Input("feltkommentar-store", "data"),
            Input("feltkommentar-modal-cancel", "n_clicks"),
            Input("feltkommentar-modal-save", "n_clicks"),
            prevent_initial_call=True,
        )
        def toggle_feltkommentar_modal(store, cancel, save):

            trigger = ctx.triggered_id

            if trigger in [
                "feltkommentar-modal-cancel",
                "feltkommentar-modal-save",
                "feltkommentar-modal-delete",
            ]:
                return False, "", "", {"display": "none"}

            if not store:
                raise PreventUpdate

            title = f"{store['beskrivelse']} ({store['post']})"

            existing = store.get("existing_comment", "")

            delete_style = {} if existing.strip() else {"display": "none"}

            return (
                True,
                title,
                existing,
                delete_style,
            )

        @callback(
            Output("feltkommentar-modal-save", "disabled"),
            Input("feltkommentar-modal-textarea", "value"),
            State("feltkommentar-store", "data"),
            prevent_initial_call=True,
        )
        def toggle_feltkommentar_modal_save(text, store):
            if not self.can_write:
                return True

            if not store:
                return True

            original = store.get("existing_comment", "")

            return (text or "").strip() == (original or "").strip()

        @callback(
            Output("refresh-manager", "data", allow_duplicate=True),
            Output("alert_store", "data", allow_duplicate=True),
            Input("feltkommentar-modal-save", "n_clicks"),
            State("feltkommentar-modal-textarea", "value"),
            State("feltkommentar-store", "data"),
            State("var-ident", "value"),
            State("alert_store", "data"),
            State("refresh-manager", "data"),
            prevent_initial_call=True,
        )
        def save_feltkommentar_modal(
            n_clicks,
            kommentar,
            store,
            orgnr,
            alert_store,
            refresh_data,
        ):

            if not self.can_write:
                raise PreventUpdate

            if not store or not orgnr:
                raise PreventUpdate

            post = store["post"]
            kommentar = kommentar or ""

            safe_orgnr = str(orgnr).replace("'", "''")
            safe_post = str(post).replace("'", "''")
            safe_kommentar = kommentar.replace("'", "''")

            query_deactivate = f"""
                UPDATE nspek_core.kommentarfelt_test_2
                SET aktiv = false
                WHERE orgnr = '{safe_orgnr}'
                AND nivaa = 'variabel'
                AND variabel = '{safe_post}'
                AND aktiv = true
            """

            query_insert = f"""
                INSERT INTO nspek_core.kommentarfelt_test_2 (
                    orgnr,
                    nivaa,
                    variabel,
                    kommentar,
                    versjon,
                    aktiv,
                    opprettet,
                    opprettet_av
                )
                VALUES (
                    '{safe_orgnr}',
                    'variabel',
                    '{safe_post}',
                    '{safe_kommentar}',
                    1,
                    true,
                    NOW(),
                    current_setting('nspek_app.user_id')
                )
            """

            try:
                with get_nspek_connection() as conn:
                    dapla_user = os.getenv("DAPLA_USER", None)[:3]
                    PROCESS_TYPE = "editering"
                    conn.raw_sql(f"SET nspek_app.user_id = {dapla_user}")
                    conn.raw_sql(f"SET nspek_app.process_type = {PROCESS_TYPE}")
                    conn.raw_sql(query_deactivate)
                    conn.raw_sql(query_insert)

                alert_store = [
                    create_alert(
                        "Feltkommentar lagret",
                        "success",
                        ephemeral=True,
                    ),
                    *(alert_store or []),
                ]

                refresh_data = trigger_refresh(
                    refresh_data or {},
                    "comments",
                )

            except Exception as e:
                logger.error(
                    "Lagring av feltkommentar feilet",
                    exc_info=True,
                )

                alert_store = [
                    create_alert(
                        f"Feil ved lagring: {str(e)[:100]}",
                        "danger",
                        ephemeral=True,
                    ),
                    *(alert_store or []),
                ]

            return refresh_data, alert_store

        @callback(
            Output("refresh-manager", "data", allow_duplicate=True),
            Output("alert_store", "data", allow_duplicate=True),
            Output("feltkommentar-modal", "is_open", allow_duplicate=True),
            Input("feltkommentar-modal-delete", "n_clicks"),
            State("feltkommentar-store", "data"),
            State("var-ident", "value"),
            State("alert_store", "data"),
            State("refresh-manager", "data"),
            prevent_initial_call=True,
        )
        def deactivate_feltkommentar_modal(
            n_clicks,
            store,
            orgnr,
            alert_store,
            refresh_data,
        ):
            if not self.can_write:
                raise PreventUpdate

            if not store or not orgnr:
                raise PreventUpdate

            post = store["post"]

            safe_orgnr = str(orgnr).replace("'", "''")
            safe_post = str(post).replace("'", "''")

            query = f"""
                UPDATE nspek_core.kommentarfelt_test_2
                SET aktiv = false
                WHERE orgnr = '{safe_orgnr}'
                AND nivaa = 'variabel'
                AND variabel = '{safe_post}'
                AND aktiv = true
            """

            try:
                with get_nspek_connection() as conn:
                    conn.raw_sql(query)

                alert_store = [
                    create_alert(
                        "Feltkommentar slettet",
                        "success",
                        ephemeral=True,
                    ),
                    *(alert_store or []),
                ]

                refresh_data = trigger_refresh(
                    refresh_data or {},
                    "comments",
                )

                return (
                    refresh_data,
                    alert_store,
                    False,
                )

            except Exception as e:
                logger.error(e, exc_info=True)

                alert_store = [
                    create_alert(
                        f"Feil ved sletting: {str(e)[:100]}",
                        "danger",
                        ephemeral=True,
                    ),
                    *(alert_store or []),
                ]

                return (
                    refresh_data,
                    alert_store,
                    True,
                )


        clientside_callback(
            """
            function(refreshData) {
                if (
                    refreshData &&
                    refreshData.close_search_windows &&
                    window.nspekCloseSearchWindows
                ) {
                    window.nspekCloseSearchWindows(
                        refreshData.close_search_windows
                    );
                }

                return "";
            }
            """,
            Output("desktop-window-command-sink", "children"),
            Input("refresh-manager", "data"),
            prevent_initial_call=True,
        )
            
        if "tema" in VariableSelector._variableselectoroptions:

            @callback(
                Output("nspek-tabs", "value"),
                *self.variableselector.get_input(["tema"]),
                prevent_initial_call=True,
            )
            def update_nspek_tab(tema):
                tema_to_tab = {
                    "resultat": "Resultat",
                    "balanse": "Balanse",
                    "varelager": "Varelager",
                    "kontrollutslag": "Kontrollutslag",
                }

                tab = tema_to_tab.get(str(tema).strip().casefold())

                if tab is None:
                    raise PreventUpdate

                return tab
