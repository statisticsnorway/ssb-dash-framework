from datetime import UTC
from datetime import datetime
from pathlib import Path
from typing import Any

import ibis
import pandas as pd
from ibis import _
from ibis.backends import BaseBackend

from .nspek_control_config import CONTROL_RULES
from .nspek_control_config import get_controls_for_field
from .nspek_control_config import get_rule_by_id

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
    "v_update_counts": {
        "database": "nspek_core",
        "table": "v_update_counts",
    },
    "balanseregnskap": {
        "database": "balanseregnskap",
        "table": "tema_balanse",
    },
    "resultatregnskap": {
        "database": "resultatregnskap",
        "table": "tema_resultat",
    },
}

KONTROLLUTSLAG_COLUMNS = [
    "aar",
    "kontrollid",
    "sekvensnummer",
    "orgnr",
    "navn",
    "utslag",
    "verdi",
    "aktiv",
    "org_form",
    "sn2025_1",
    "sn07_1",
    "sektor_2014",
    "undersektor_2014",
]

EXCLUDED_VIRKSOMHETSTYPER = {
    "bankOgFinansieringsforetak",
    "livsforsikringsforetakOgPensjonskasse",
    "skadeforsikringsforetak",
}


def get_versions(
    conn,
    aar: int,
    orgnr: str | None = None,
) -> pd.DataFrame:
    print("Henter alle versjoner")

    config = TYPE_REGNSKAP_TABLE["v_registrering_versjon"]

    t_versions = conn.table(
        config["table"],
        database=config["database"],
    )

    version_filter = _.aar == aar

    if orgnr is not None:
        version_filter = version_filter & (_.orgnr == orgnr)

    df_versions = (
        t_versions.filter(version_filter)
        .order_by(_.versjon_nr)
        .select(
            _.orgnr,
            _.aar,
            _.sekvensnummer,
            _.versjon_nr,
            _.antall_versjoner,
            _.dato_mottatt,
        )
        .execute()
    )

    print(f"Fant {len(df_versions)} versjoner")

    return df_versions


def filter_scope_by_virksomhetstype(
    conn: BaseBackend,
    scope_df: pd.DataFrame,
) -> pd.DataFrame:
    if scope_df.empty:
        return scope_df

    config = TYPE_REGNSKAP_TABLE["virksomhet"]

    t_virksomhet = conn.table(
        config["table"],
        database=config["database"],
    )

    sekvensnumre = scope_df["sekvensnummer"].tolist()

    excluded = (
        t_virksomhet.filter(
            (_.sekvensnummer.isin(sekvensnumre))
            & (_.felt == "virksomhetstype")
            & (_.char_verdi.isin(EXCLUDED_VIRKSOMHETSTYPER))
        )
        .select(_.sekvensnummer)
        .distinct()
        .execute()
    )

    if excluded.empty:
        return scope_df

    excluded_sekvensnumre = set(excluded["sekvensnummer"].tolist())

    return scope_df[~scope_df["sekvensnummer"].isin(excluded_sekvensnumre)].copy()


def get_active_versions(
    conn,
    df_versions: pd.DataFrame,
) -> pd.DataFrame:
    if df_versions.empty:
        return df_versions

    config = TYPE_REGNSKAP_TABLE["v_update_counts"]

    t_updates: Any = conn.table(
        config["table"],
        database=config["database"],
    )

    df_updates = t_updates.filter(
        _.sekvensnummer.isin(df_versions["sekvensnummer"].tolist())
    ).execute()

    df_versions = df_versions.merge(
        df_updates,
        on="sekvensnummer",
        how="left",
    )

    df_versions["antall_endringer"] = df_versions["antall_endringer"].fillna(0)

    df_versions["har_endringer"] = df_versions["antall_endringer"] > 0

    df_active = (
        df_versions.sort_values(
            ["orgnr", "aar", "har_endringer", "dato_mottatt"],
            ascending=[True, True, False, False],
        )
        .groupby(["orgnr", "aar"])
        .head(1)
    )

    print(f"Fant {len(df_active)} aktive versjoner")

    return df_active


def get_scope_for_sekvensnummer(conn, sekvensnummer: int) -> pd.DataFrame:

    config = TYPE_REGNSKAP_TABLE["registrering"]

    t = conn.table(config["table"], database=config["database"])

    return (
        t.filter(_.sekvensnummer == sekvensnummer)
        .select(
            _.orgnr,
            _.aar,
            _.sekvensnummer,
        )
        .execute()
    )


def add_active_status(
    df_kontrollutslag: pd.DataFrame,
    df_active_versions: pd.DataFrame,
) -> pd.DataFrame:
    if df_kontrollutslag.empty:
        return df_kontrollutslag

    active_keys = df_active_versions[["orgnr", "aar", "sekvensnummer"]].copy()

    active_keys["aktiv"] = True

    df_kontrollutslag = df_kontrollutslag.merge(
        active_keys,
        on=["orgnr", "aar", "sekvensnummer"],
        how="left",
    )

    df_kontrollutslag["aktiv"] = (
        df_kontrollutslag["aktiv"].astype("boolean").fillna(False).astype(bool)
    )

    return df_kontrollutslag


def get_regnskaps_data(
    conn, scope_df: pd.DataFrame, regnskapstype: str
) -> pd.DataFrame:

    print(f"Henter {regnskapstype}")

    sekvensnummer_liste = scope_df["sekvensnummer"].tolist()

    config = TYPE_REGNSKAP_TABLE[regnskapstype]

    t = conn.table(config["table"], database=config["database"])

    df = t.filter(_.sekvensnummer.isin(sekvensnummer_liste)).execute()

    df_wide = df.pivot_table(
        index=["sekvensnummer"],
        columns="felt",
        values="belop",
        aggfunc="sum",
    ).reset_index()

    df_wide.columns.name = None

    df_wide = df_wide.merge(
        scope_df[["sekvensnummer", "orgnr", "aar"]], on="sekvensnummer", how="left"
    )

    print(f"Fant {len(df_wide)} rader")

    return df_wide


def make_kontroller_df(aar: int) -> pd.DataFrame:
    print("Lager kontroll_df")
    kontroll_df = pd.DataFrame(
        [
            {
                "aar": aar,
                "tema": rule["tema"],
                "kontrollid": rule["kontrollid"],
                "kategori": rule["kategori"],
                "skildring": rule["skildring"],
                "python_fn": "evaluate_sum_rule",
                "sorteringsvariabel": "verdi",
                "sortering": "DESC",
                "sist_kjoert": datetime.now(UTC),
            }
            for rule in CONTROL_RULES
        ]
    )
    print(f"kontroll_df inneholder {len(kontroll_df)} rader")
    return kontroll_df


def get_bofinfo_for_idents(idents: list[str], aar: str) -> pd.DataFrame:
    """Henter BOF-info for flere orgnr samtidig.

    Prøver først parquet (VOF årsfil), og bruker SQLite som fallback.

    Args:
        idents: liste med orgnr
        aar: år som streng/int

    Returns:
        DataFrame med én rad per ident og BOF-variabler
    """
    year = str(aar)

    idents = [str(x) for x in idents if pd.notna(x)]

    expected_columns = [
        "ident",
        "navn",
        "org_form",
        "sn2025_1",
        "sn07_1",
        "sektor_2014",
        "undersektor_2014",
    ]

    if not idents:
        return pd.DataFrame(columns=expected_columns)

    parquet_paths = [
        f"/buckets/shared/vof/situttak/vof-aarsfil_data/klargjorte-data/parquet/vof-aarsfil_p{year}_v1.parquet",
        f"/buckets/shared/vof/situttak/vof-aarsfil_data/klargjorte-data/parquet/vof-aarsfil-forelopig_p{year}_v1.parquet",
    ]

    rename_map = {
        "org_nr": "ident",
        "navn": "navn",
        "org_form": "org_form",
        "sn2025_1": "sn2025_1",
        "nace1_sn07": "sn07_1",
        "sektor_2014": "sektor_2014",
        "undersektor_2014": "undersektor_2014",
    }

    # ---------------------------------------------------------
    # 1. Prøv parquet
    # ---------------------------------------------------------

    for path in parquet_paths:
        if not Path(path).exists():
            continue

        try:
            conn = ibis.duckdb.connect()

            t = conn.read_parquet(path)

            df = t.filter(_.org_nr.isin(idents)).execute()

            if df.empty:
                continue

            df = df.rename(columns=rename_map)

            for col in expected_columns:
                if col not in df.columns:
                    df[col] = ""

            return df[expected_columns].drop_duplicates("ident")

        except Exception as e:
            print(f"Feil ved BOF-lesing parquet {path}: {e}")

    # ---------------------------------------------------------
    # 2. Fallback SQLite
    # ---------------------------------------------------------

    try:
        import os

        db_path = os.getenv(
            "SSB_FORETAK_DB_PATH", "/buckets/shared/vof/oracle-hns/ssb_foretak.db"
        )
        conn = ibis.sqlite.connect(str(db_path))

        t = conn.table("ssb_foretak")

        df = t.filter(_.orgnr.isin(idents)).execute()

        if df.empty:
            return pd.DataFrame(columns=expected_columns)

        rename_sqlite = {
            "orgnr": "ident",
            "navn": "navn",
            "org_form": "org_form",
            "sn2025_1": "sn2025_1",
            "sn07_1": "sn07_1",
            "sektor_2014": "sektor_2014",
            "undersektor_2014": "undersektor_2014",
        }

        df = df.rename(columns=rename_sqlite)

        for col in expected_columns:
            if col not in df.columns:
                df[col] = ""

        return df[expected_columns].drop_duplicates("ident")

    except Exception as e:
        print(f"Feil ved BOF-lesing SQLite fallback: {e}")

        return pd.DataFrame(columns=expected_columns)


def enrich_with_bof(
    df_kontrollutslag: pd.DataFrame,
    aar: int,
) -> pd.DataFrame:
    """Legger BOF-opplysninger på kontrollutslag."""
    if df_kontrollutslag.empty:
        return df_kontrollutslag

    bof_df = get_bofinfo_for_idents(
        df_kontrollutslag["orgnr"].tolist(),
        aar,
    )

    if bof_df.empty:
        df = df_kontrollutslag.copy()
        for col in [
            "navn",
            "org_form",
            "sn2025_1",
            "sn07_1",
            "sektor_2014",
            "undersektor_2014",
        ]:
            df[col] = None
        return df

    df = df_kontrollutslag.copy()

    df["orgnr"] = df["orgnr"].astype(str)
    bof_df["ident"] = bof_df["ident"].astype(str)

    df = df.merge(
        bof_df,
        left_on="orgnr",
        right_on="ident",
        how="left",
    )

    return df.drop(columns=["ident"])


def sql_value(v):
    if pd.isna(v):
        return "NULL"

    if isinstance(v, str):
        return "'" + v.replace("'", "''") + "'"

    if isinstance(v, (datetime, pd.Timestamp)):
        return "'" + v.isoformat(sep=" ") + "'"

    if isinstance(v, bool):
        return "TRUE" if v else "FALSE"

    return str(v)


def insert_batches(
    conn, table_name: str, columns: list[str], rows: list[dict], chunk_size: int = 5000
) -> None:
    if not rows:
        return

    cols_sql = ", ".join(columns)

    for start in range(0, len(rows), chunk_size):
        chunk = rows[start : start + chunk_size]

        values_sql = ",".join(
            "(" + ",".join(sql_value(row.get(col)) for col in columns) + ")"
            for row in chunk
        )

        conn.raw_sql(f"""
            INSERT INTO nspek_core.{table_name}
            ({cols_sql})
            VALUES {values_sql}
            """)


def save_full_control_db(
    conn: BaseBackend,
    aar: int,
    df_kontroller: pd.DataFrame,
    df_kontrollutslag: pd.DataFrame,
) -> None:
    print("Sletter og laster til kontrollutslag og kontroll tabellene.")
    kontrollids = df_kontroller["kontrollid"].unique().tolist()
    if not kontrollids:
        return

    kontrollids_sql = ",".join(sql_value(x) for x in kontrollids)

    try:
        conn.raw_sql("BEGIN;")

        conn.raw_sql(f"""
            DELETE FROM nspek_core.kontrollutslag
            WHERE aar = {aar}
            AND kontrollid IN ({kontrollids_sql})
            """)

        conn.raw_sql(f"""
            DELETE FROM nspek_core.kontroller
            WHERE aar = {aar}
            AND kontrollid IN ({kontrollids_sql})
            """)

        insert_batches(
            conn,
            "kontroller",
            [
                "aar",
                "tema",
                "kontrollid",
                "kategori",
                "skildring",
                "python_fn",
                "sorteringsvariabel",
                "sortering",
                "sist_kjoert",
            ],
            df_kontroller.to_dict("records"),
            chunk_size=1000,
        )

        df_kontrollutslag = enrich_with_bof(
            df_kontrollutslag,
            aar,
        )

        insert_batches(
            conn,
            "kontrollutslag",
            KONTROLLUTSLAG_COLUMNS,
            df_kontrollutslag.to_dict("records"),
            chunk_size=5000,
        )

        conn.raw_sql("COMMIT;")

    except Exception:
        conn.raw_sql("ROLLBACK;")
        raise


def save_incremental_control_db(
    conn: BaseBackend,
    sekvensnummer: int,
    orgnr: str,
    aar: int,
    kontrollids: list[str],
    df_kontrollutslag: pd.DataFrame,
):

    if not kontrollids:
        return

    kontrollids_sql = ",".join(sql_value(x) for x in kontrollids)

    try:
        conn.raw_sql("BEGIN;")

        conn.raw_sql(f"""
            DELETE FROM nspek_core.kontrollutslag
            WHERE sekvensnummer = {sekvensnummer}
            AND kontrollid IN ({kontrollids_sql})
            """)

        conn.raw_sql(f"""
            UPDATE nspek_core.kontrollutslag
            SET aktiv = FALSE
            WHERE orgnr = {sql_value(orgnr)}
            AND aar = {aar}
            """)

        if df_kontrollutslag.empty:
            conn.raw_sql("COMMIT;")
            return

        df_kontrollutslag = enrich_with_bof(
            df_kontrollutslag,
            aar,
        )

        insert_batches(
            conn,
            "kontrollutslag",
            KONTROLLUTSLAG_COLUMNS,
            df_kontrollutslag.to_dict("records"),
        )

        conn.raw_sql("COMMIT;")

    except Exception:
        conn.raw_sql("ROLLBACK;")
        raise


def evaluate_sum_rule(df: pd.DataFrame, rule: dict) -> pd.DataFrame:
    print(f"Kjører regler for {rule['kontrollid']}:")
    lhs = pd.to_numeric(
        df.get(rule["lhs"], pd.Series(0, index=df.index)),
        errors="coerce",
    ).fillna(0)

    rhs = pd.Series(0, index=df.index, dtype="float64")

    for col, sign in rule["terms"]:
        term = pd.to_numeric(
            df.get(col, pd.Series(0, index=df.index)),
            errors="coerce",
        ).fillna(0)

        rhs = rhs + sign * term

    diff = lhs - rhs
    threshold = rule.get("threshold", 0)

    result = pd.DataFrame(
        {
            "aar": df["aar"],
            "kontrollid": rule["kontrollid"],
            "sekvensnummer": df["sekvensnummer"],
            "orgnr": df["orgnr"],
            "utslag": abs(diff) > threshold,
            "verdi": diff,
        }
    )

    resultat_df = result[result["utslag"]].reset_index(drop=True)
    print(f"Fant {len(resultat_df)} utslag for {rule['kontrollid']}")
    return resultat_df


def run_all_controls(
    df_resultat: pd.DataFrame, df_balanse: pd.DataFrame
) -> pd.DataFrame:
    all_results = []

    for rule in CONTROL_RULES:
        if rule["tema"] == "Resultat":
            df = df_resultat
        elif rule["tema"] == "Balanse":
            df = df_balanse
        else:
            continue

        result = evaluate_sum_rule(df, rule)

        all_results.append(result)

    if not all_results:
        return pd.DataFrame()

    return pd.concat(all_results, ignore_index=True)


def run_controls_for_changed_fields(
    changed_fields: list[str], df_resultat: pd.DataFrame, df_balanse: pd.DataFrame
) -> pd.DataFrame:
    kontrollids = set()

    for field in changed_fields:
        kontroller = get_controls_for_field(field)
        kontrollids.update(kontroller)

    kontrollids = sorted(kontrollids)

    print(f"Trigget kontroller: {kontrollids}")

    all_results = []

    for kontrollid in kontrollids:
        rule = get_rule_by_id(kontrollid)

        if rule is None:
            print(f"Fant ikke kontroll: {kontrollid}")
            continue

        if rule["tema"] == "Resultat":
            df = df_resultat
        elif rule["tema"] == "Balanse":
            df = df_balanse
        else:
            continue

        result = evaluate_sum_rule(df, rule)

        all_results.append(result)

    if not all_results:
        return pd.DataFrame()

    return pd.concat(all_results, ignore_index=True)


def run_all_controls_for_year(conn: BaseBackend, aar: int) -> None:

    scope_df = get_versions(conn, aar)
    scope_df = filter_scope_by_virksomhetstype(conn, scope_df)

    df_resultat = get_regnskaps_data(conn, scope_df, "resultatregnskap")
    df_balanse = get_regnskaps_data(conn, scope_df, "balanseregnskap")

    df_kontrollutslag = run_all_controls(df_resultat, df_balanse)
    df_active_versions = get_active_versions(conn, df_versions=scope_df)
    df_kontrollutslag = add_active_status(df_kontrollutslag, df_active_versions)
    df_kontroller = make_kontroller_df(aar)

    save_full_control_db(conn, aar, df_kontroller, df_kontrollutslag)


def run_all_controls_for_sekvensnummer(
    conn: BaseBackend, sekvensnummer: int
) -> pd.DataFrame:

    scope_df = get_scope_for_sekvensnummer(conn, sekvensnummer)

    if scope_df.empty:
        return pd.DataFrame()

    scope_df = filter_scope_by_virksomhetstype(conn, scope_df)

    if scope_df.empty:
        return pd.DataFrame()

    aar = int(scope_df["aar"].iloc[0])
    orgnr = scope_df["orgnr"].iloc[0]

    kontrollids = [rule["kontrollid"] for rule in CONTROL_RULES]

    df_resultat = get_regnskaps_data(
        conn,
        scope_df,
        "resultatregnskap",
    )
    df_balanse = get_regnskaps_data(conn, scope_df, "balanseregnskap")

    df_kontrollutslag = run_all_controls(df_resultat, df_balanse)
    df_versions = get_versions(conn, aar=aar, orgnr=orgnr)
    df_active_versions = get_active_versions(conn, df_versions)
    df_kontrollutslag = add_active_status(df_kontrollutslag, df_active_versions)

    save_incremental_control_db(
        conn, sekvensnummer, orgnr, aar, kontrollids, df_kontrollutslag
    )

    return df_kontrollutslag


def run_controls_changed_fields_for_sekvensnummer(
    conn: BaseBackend, sekvensnummer: int, changed_fields: list[str]
) -> None:

    scope_df = get_scope_for_sekvensnummer(conn, sekvensnummer)

    if scope_df.empty:
        return

    scope_df = filter_scope_by_virksomhetstype(conn, scope_df)

    if scope_df.empty:
        return pd.DataFrame()

    aar = int(scope_df["aar"].iloc[0])
    orgnr = scope_df["orgnr"].iloc[0]

    df_resultat = get_regnskaps_data(conn, scope_df, "resultatregnskap")
    df_balanse = get_regnskaps_data(conn, scope_df, "balanseregnskap")
    df_kontrollutslag = run_controls_for_changed_fields(
        changed_fields, df_resultat, df_balanse
    )
    df_versions = get_versions(conn, aar=aar, orgnr=orgnr)
    df_active_versions = get_active_versions(conn, df_versions)
    df_kontrollutslag = add_active_status(df_kontrollutslag, df_active_versions)

    kontrollids = set()

    for field in changed_fields:
        kontrollids.update(get_controls_for_field(field))

    save_incremental_control_db(
        conn, sekvensnummer, orgnr, aar, sorted(kontrollids), df_kontrollutslag
    )
