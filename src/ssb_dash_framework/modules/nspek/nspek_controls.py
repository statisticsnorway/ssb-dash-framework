import os

import pandas as pd

from ssb_dash_framework import ControlFrameworkBase

from .nspek_utils import get_nspek_connection
from .nspek_utils import set_nspek_connection


class NspekControls(ControlFrameworkBase):
    """Control framework som bruker nspek_core-tabellene som datakilde"""

    def __init__(self, time_units=None, applies_to_subset=None):
        if time_units is None:
            time_units = ["aar"]

        if applies_to_subset is None:
            applies_to_subset = {"aar": [2024]}

        dapla_team = os.getenv("DAPLA_GROUP_CONTEXT")
        db_user = (
            f"{dapla_team}@dapla-group-sa-p-ye.iam"
            if dapla_team != "nspek-developers"
            else None
        )
        set_nspek_connection(db_user)

        super().__init__(time_units=time_units, applies_to_subset=applies_to_subset)

    def get_current_kontroller(self) -> pd.DataFrame:
        """Leser kontroll-definisjoner fra database.

        Returns:
            DataFrame med kontrollmetadata
        """
        with get_nspek_connection() as conn:
            cursor = conn.raw_sql("""
                SELECT
                    aar,
                    tema,
                    kontrollid,
                    /*kategori,*/
                    skildring,
                    /*python_fn,
                    sorteringsvariabel,
                    sortering,*/
                    sist_kjoert
                FROM nspek_core.kontroller
                ORDER BY aar DESC, tema DESC, sist_kjoert
            """)

            rows = cursor.fetchall()
            cols = [c[0] for c in cursor.description]

        df = pd.DataFrame(rows, columns=cols)

        df["sist_kjoert"] = pd.to_datetime(df["sist_kjoert"]).dt.strftime(
            "%d.%m.%Y %H:%M"
        )

        return df

    def get_current_kontrollutslag(
        self,
        aar: int | None = None,
        sekvensnummer: int | None = None,
        specific_control: str | None = None,
    ) -> pd.DataFrame:
        """Leser kontrollutslag fra database.

        Args:
            aar: filtrer på årgang (valgfritt)
            sekvensnummer: filtrer på sekvensnummer (valgfritt)
            specific_control: filtrer på kontrollid (valgfritt)

        Returns:
            DataFrame med utslag
        """
        with get_nspek_connection() as conn:
            query = """
                SELECT
                    aar,
                    kontrollid,
                    sekvensnummer,
                    orgnr as ident,
                    navn,
                    aktiv,
                    utslag,
                    verdi,
                    org_form,
                    sn2025_1,
                    sn07_1,
                    sektor_2014,
                    undersektor_2014
                FROM nspek_core.kontrollutslag
            """

            conditions = []

            if aar is not None:
                conditions.append(f"aar = {int(aar)}")

            if sekvensnummer is not None:
                conditions.append(f"sekvensnummer = {int(sekvensnummer)}")

            if specific_control:
                specific_control = specific_control.replace("'", "''")
                conditions.append(f"kontrollid = '{specific_control}'")

            if conditions:
                query += " WHERE " + " AND ".join(conditions)

            query += " ORDER BY abs(verdi) DESC"

            cursor = conn.raw_sql(query)
            rows = cursor.fetchall()
            cols = [c[0] for c in cursor.description]

        return pd.DataFrame(rows, columns=cols)

    def run_control(self, kontrollid: str) -> pd.DataFrame:
        return self.get_current_kontrollutslag(kontrollid)

    def run_all_controls(self) -> dict[str, pd.DataFrame]:
        kontroller = self.get_current_kontroller()

        results = {}

        for kontrollid in kontroller["kontrollid"].unique():
            results[kontrollid] = self.run_control(kontrollid)

        return results

    def update_existing_records(self, control_results):
        return None

    def insert_new_records(self, control_results):
        return None
