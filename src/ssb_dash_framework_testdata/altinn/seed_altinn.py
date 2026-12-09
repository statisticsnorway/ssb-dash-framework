"""Generate the Altinn testdata .sql files (enheter, enhetsinfo, skjemamottak, kontaktinfo, skjemadata).

The files keep their names and layout. They are written to the `data` folder next to this
script, where build_db.py reads them from.

Usage:
    python seed_altinn.py                        # rewrites the .sql files in ./data
    python seed_altinn.py --extra-units 20       # 20 extra random units per form, on top of the 3 fixed ones
    python seed_altinn.py --out-dir /tmp/sql --seed 7

What is generated:
  * RA-0187 (monthly 2026-01 .. 2026-12) and RA-0745 (yearly 2024 .. 2026), each with the
    3 original units, which keep their idents, names, addresses and contact persons. Further
    units, if requested, come from UnitFactory.
  * Every unit is present in every period and has one active submission per period.
  * One superseded (aktiv = FALSE) submission is forced for RA-0187 / 12111111 / 2026-01,
    as in the original data. `--resubmit-rate` adds random ones.
  * naering and kommune (and with it fylke) change now and then between periods, at the
    rates in CHANGE_RATES.
  * The numbers move gradually: RA-0187 prefills last period's omsetning, and RA-0745 changes
    its areal a little each year.
"""

from __future__ import annotations

import argparse
import math
import random
from collections.abc import Callable
from dataclasses import dataclass
from dataclasses import field
from dataclasses import fields
from dataclasses import replace
from datetime import datetime
from datetime import timedelta
from pathlib import Path

import factory.random
from factory.random import randgen

try:
    from .factories_altinn import Enheter
    from .factories_altinn import EnheterFactory
    from .factories_altinn import EnhetsInfo
    from .factories_altinn import EnhetsInfoFactory
    from .factories_altinn import KontaktInfo
    from .factories_altinn import KontaktInfoFactory
    from .factories_altinn import Skjemadata
    from .factories_altinn import SkjemadataFactory
    from .factories_altinn import SkjemaMottak
    from .factories_altinn import SkjemaMottakFactory
    from .factories_altinn import Unit
    from .factories_altinn import UnitFactory
    from .factories_altinn import kommune_codes
    from .factories_altinn import naering_codes
except ImportError:  # run as a plain script
    from factories_altinn import Enheter
    from factories_altinn import EnheterFactory
    from factories_altinn import EnhetsInfo
    from factories_altinn import EnhetsInfoFactory
    from factories_altinn import KontaktInfo
    from factories_altinn import KontaktInfoFactory
    from factories_altinn import Skjemadata
    from factories_altinn import SkjemadataFactory
    from factories_altinn import SkjemaMottak
    from factories_altinn import SkjemaMottakFactory
    from factories_altinn import Unit
    from factories_altinn import UnitFactory
    from factories_altinn import kommune_codes
    from factories_altinn import naering_codes

OUT_DIR = Path(__file__).parent / "data"  # the .sql files are written here
DEFAULT_SEED = 1234
TIMESTAMP_FORMAT = "%Y-%m-%d %H:%M:%S.%f"

# Chance, per unit and period after the first, that a variable in enhetsinfo gets a new
# value from its code list. fylke follows kommune.
CHANGE_RATES = {"naering": 0.01, "kommune": 0.01}
CHANGE_CODES: dict[str, Callable[[], tuple[str, ...]]] = {
    "naering": naering_codes,
    "kommune": kommune_codes,
}

# (feltsti, feltnavn, verdi, alias, dybde, indeks), the skjemadata columns after the keys
Answer = tuple[str, str, str | None, str | None, int | None, int | None]


def node(
    path: str, verdi, alias: str | None = None, indeks: int | None = None
) -> Answer:
    """An answer at `path`. Fields inside a repeating group get dybde (path depth) and indeks."""
    segments = path.strip("/").split("/")
    return (
        path,
        segments[-1],
        None if verdi is None else str(verdi),
        alias,
        len(segments) if indeks is not None else None,
        indeks,
    )


# --------------------------------------------------------------------------- #
# Form definitions
# --------------------------------------------------------------------------- #
@dataclass(frozen=True)
class FormSpec:
    code: str
    periodicity: str  # "monthly" or "yearly", used in the file headers
    periods: tuple[str, ...]
    version: str  # skjema_versjon of active submissions
    old_version: str  # skjema_versjon of superseded submissions
    ident_prefix: str  # how idents of generated units look: prefix + digits
    ident_digits: int
    seed_units: tuple[Unit, ...]
    new_state: Callable[[], dict]  # hidden per-unit state that evolves over the periods
    answers: Callable[
        [dict, str], list[Answer]
    ]  # (state, iso_periode) -> answers; advances state
    superseded_keep: tuple[str, ...] | None = (
        None  # feltnavn kept in a superseded submission (None: root fields)
    )


def _ra0187_state() -> dict:
    return {
        "omsetning": int(randgen.lognormvariate(math.log(5_000), 0.4)),
        "ansatte": max(1, int(randgen.lognormvariate(math.log(4), 0.3))),
    }


def _ra0187_answers(state: dict, iso_periode: str) -> list[Answer]:
    prefill = state["omsetning"]  # last period's figure is prefilled
    state["omsetning"] = max(1, int(prefill * randgen.lognormvariate(0, 0.08)))
    state["ansatte"] = max(1, state["ansatte"] + randgen.choice((-1, 0, 0, 1)))
    return [
        node("/omsForrigePerPrefill", prefill),
        node("/omsVirksomhetPerioden", state["omsetning"], alias="omsetning"),
        node("/antallAnsatte", state["ansatte"]),
        node("/kommentarSkjema", None),
    ]


# Catalogues for the repeating groups of RA-0745: group index -> (id, navn)
SPRED_UTS = {
    0: ("00", "Bredspreder for bløtgjødsel med tankvogn"),
    9: ("09", "Gjødselvogn med spredevalser for fastgjødsel"),
}
SPRED_UTS_TOTAL = (11, "TOTAL_ROW", "Husdyrgjødsel spredd totalt")
MINERAL_GJODS = {0: ("010", "Fullgjødsel 8-5-19 mikro"), 10: ("110", "SULFAN 24-0-0")}
HUSDYR_GJODS = {6: ("070", "Bløtgjødsel storfe")}


def _ra0745_state() -> dict:
    return {"areal": randgen.randint(40, 90)}


def _ra0745_answers(state: dict, iso_periode: str) -> list[Answer]:
    state["areal"] = max(10, state["areal"] + randgen.randint(-3, 5))
    prefill = state["areal"]
    areal = max(1, int(prefill * randgen.uniform(0.7, 1.0)))

    spred = {0: randgen.randint(20, 60), 9: randgen.randint(80, 140)}
    mineral = {0: 0, 10: randgen.randint(0, 10)}

    rows = [
        node("/prefillAreal", prefill),
        node("/prefillVekstNavn", "Fulldyrka eng"),
        node("/prefillVekstNummer", 2),
        node("/NyEngArbJaNei", 1),
        node("/NyEngArbAreal", areal, alias="areal"),
        node("/NyEngSpredUts", ",".join(i for i, _ in SPRED_UTS.values())),
        node("/NyEngHusdyrGjods", ",".join(i for i, _ in HUSDYR_GJODS.values())),
        node("/EngKommentar", f"Kommentar for {iso_periode}"),
        node("/EtaEngHusdyrGjodsAreal", None),
    ]
    for idx, (gid, navn) in SPRED_UTS.items():
        g = f"/NyEngSpredUtsGroup/{idx}"
        rows += [
            node(f"{g}/NyEngSpredUtsID", gid, indeks=idx),
            node(f"{g}/NyEngSpredUtsNavn", navn, indeks=idx),
            node(f"{g}/NyEngSpredUtsGjodsMengde", spred[idx], indeks=idx),
        ]
    idx, gid, navn = SPRED_UTS_TOTAL  # the total row is the sum of the others
    g = f"/NyEngSpredUtsGroup/{idx}"
    rows += [
        node(f"{g}/NyEngSpredUtsID", gid, indeks=idx),
        node(f"{g}/NyEngSpredUtsNavn", navn, indeks=idx),
        node(f"{g}/NyEngSpredUtsGjodsMengde", sum(spred.values()), indeks=idx),
    ]
    for idx, (gid, navn) in MINERAL_GJODS.items():
        g = f"/NyEngMineralGjodsGroup/{idx}"
        rows += [
            node(f"{g}/NyEngMineralGjodsID", gid, indeks=idx),
            node(f"{g}/NyEngMineralGjodsNavn", navn, indeks=idx),
            node(f"{g}/NyEngMineralAntallGjods", mineral[idx], indeks=idx),
        ]
    for idx, (gid, navn) in HUSDYR_GJODS.items():
        g = f"/NyEngHusdyrGjodsGroup/{idx}"
        rows += [
            node(f"{g}/NyEngHusdyrGjodsID", gid, indeks=idx),
            node(f"{g}/NyEngHusdyrGjodsNavn", navn, indeks=idx),
            node(f"{g}/NyEngHusdyrAntallGjods", randgen.randint(1, 10), indeks=idx),
        ]
        for j in (0, 1):  # nested group: one entry per season
            n = f"{g}/NyEngHusdyrGjodslinger/{j}"
            rows += [
                node(f"{n}/NyEngHGjodslingAarstid", j, indeks=j),
                node(
                    f"{n}/NyEngHGjodslingAreal",
                    randgen.randint(5, max(6, areal // 2)),
                    indeks=j,
                ),
                node(
                    f"{n}/NyEngHGjodslingMengde", randgen.randint(100, 5_000), indeks=j
                ),
            ]
    return rows


# The original units. They keep their idents, names and contact persons (some with no email or
# no department, on purpose).
RA_0187 = FormSpec(
    code="RA-0187",
    periodicity="monthly",
    periods=tuple(f"2026-{m:02d}" for m in range(1, 13)),
    version="1.8.2",
    old_version="1.8.1",
    ident_prefix="12",
    ident_digits=6,
    seed_units=(
        Unit(
            "12111111",
            "111222111",
            "BEDR",
            "PER MORTEN HOLDINGS AS",
            "Slottsplassen 4",
            "0511",
            "KONGSVINGER",
            "AVD SKATTEFNUSK",
            "NNAMREIB DRANOEL O",
            "dranoel.nnamreib@ssb.no",
            "99889988",
            "L",
            "3401",
        ),
        Unit(
            "12222222",
            "111222222",
            "BEDR",
            "GRETE SIN GRØNNSAKSHAGE AS",
            "Akersgata 1",
            "0158",
            "OSLO",
            "AVD DRIVHUS",
            "GRETE GRØNN",
            "grete.gronn@example.no",
            "40404040",
            "A",
            "0301",
        ),
        Unit(
            "12333333",
            "111222333",
            "FRTK",
            "NORDLYS OG NORDAVIND ANS",
            "Storgata 12",
            "9008",
            "TROMSØ",
            None,
            "NILS NORDAVIND",
            None,
            "41414141",
            "I",
            "5501",
        ),
    ),
    new_state=_ra0187_state,
    answers=_ra0187_answers,
    superseded_keep=("omsForrigePerPrefill", "omsVirksomhetPerioden"),
)
RA_0745 = FormSpec(
    code="RA-0745",
    periodicity="yearly",
    periods=("2024", "2025", "2026"),
    version="1.8.15",
    old_version="1.8.14",
    ident_prefix="ATF",
    ident_digits=7,
    seed_units=(
        Unit(
            "ATF2134660",
            "910346601",
            "FRTK",
            "KVITSØY OG RØST REVISJON",
            "Kisevegen 337",
            "2350",
            "NES PÅ HEDMARKEN",
            None,
            "DOLLY DUCK",
            None,
            "12345678",
            "N",
            "3411",
        ),
        Unit(
            "ATF2134661",
            "910346602",
            "BEDR",
            "SOLSIDEN GÅRD OG BEITE",
            "Bjørkevegen 4",
            "2390",
            "MOELV",
            "AVD ENG",
            "SOLVEIG SOL",
            "solveig.sol@example.no",
            "90909090",
            "A",
            "3411",
        ),
        Unit(
            "ATF2134662",
            "910346603",
            "BEDR",
            "VESTRE FJØS OG ÅKER SA",
            "Myrvegen 88",
            "4340",
            "BRYNE",
            "AVD HUSDYR",
            "VEGARD VESTRE",
            "vegard.vestre@example.no",
            "91919191",
            "A",
            "1121",
        ),
    ),
    new_state=_ra0745_state,
    answers=_ra0745_answers,
)
FORMS = (RA_0187, RA_0745)

# Superseded (inactive) submissions that always exist: (form, period, ident)
FORCED_SUPERSEDED = {("RA-0187", "2026-01", "12111111")}


# --------------------------------------------------------------------------- #
# Building the dataset
# --------------------------------------------------------------------------- #
@dataclass
class Submission:
    form: FormSpec
    unit: Unit
    mottak: SkjemaMottak
    kontakt: KontaktInfo | None  # only active submissions have contact info
    data: list[Skjemadata]


@dataclass
class Dataset:
    forms: tuple[FormSpec, ...]
    units: dict[str, list[Unit]] = field(default_factory=dict)  # form code -> units
    enheter: list[Enheter] = field(default_factory=list)
    enhetsinfo: dict[tuple[str, str], list[EnhetsInfo]] = field(
        default_factory=dict
    )  # (form, ident) -> rows
    submissions: list[Submission] = field(default_factory=list)


def _superseded_answers(form: FormSpec, answers: list[Answer]) -> list[Answer]:
    """An earlier, partial version of the answers: key figures a little lower."""
    if form.superseded_keep:
        kept = [a for a in answers if a[1] in form.superseded_keep]
    else:
        kept = [a for a in answers if a[4] is None]  # root fields only
    out = []
    for feltsti, feltnavn, verdi, alias, dybde, indeks in kept:
        if alias and verdi is not None:
            verdi = str(max(0, int(int(verdi) * randgen.uniform(0.85, 0.99))))
        out.append((feltsti, feltnavn, verdi, alias, dybde, indeks))
    return out


def _data_rows(
    form: FormSpec, unit: Unit, periode: str, refnr: str, answers: list[Answer]
) -> list[Skjemadata]:
    return [
        SkjemadataFactory.build(
            iso_periode=periode,
            skjema=form.code,
            ident=unit.ident,
            refnr=refnr,
            feltsti=a[0],
            feltnavn=a[1],
            verdi=a[2],
            alias=a[3],
            dybde=a[4],
            indeks=a[5],
        )
        for a in answers
    ]


def _info_rows(form: FormSpec, unit: Unit, periode: str) -> list[EnhetsInfo]:
    values = (
        ("enhetsIdent", unit.ident),
        ("enhetsType", unit.enhets_type),
        ("enhetsOrgNr", unit.orgnr),
        ("enhetsNavn", unit.navn),
        ("enhetsGateadresse", unit.gateadresse),
        ("enhetsPostnr", unit.postnr),
        ("enhetsPoststed", unit.poststed),
        ("enhetsAvdeling", unit.avdeling),
        ("naering", unit.naering),
        ("kommune", unit.kommune),
        ("fylke", unit.kommune[:2]),
    )
    return [
        EnhetsInfoFactory.build(
            iso_periode=periode, ident=unit.ident, variabel=v, verdi=x
        )
        for v, x in values
    ]


def _units_per_period(form: FormSpec, unit: Unit, seed: int) -> list[Unit]:
    """The unit as it is in each period, with the occasional change from CHANGE_RATES."""
    # A separate RNG keeps the shared random stream, and the other tables, unaffected.
    rng = random.Random(f"{seed}-changes-{form.code}-{unit.ident}")
    versions = [unit]
    for _ in form.periods[1:]:
        current = versions[-1]
        for variabel, rate in CHANGE_RATES.items():
            if rng.random() < rate:
                old = getattr(current, variabel)
                new = rng.choice([c for c in CHANGE_CODES[variabel]() if c != old])
                current = replace(current, **{variabel: new})
        versions.append(current)
    return versions


def build_dataset(
    seed: int = DEFAULT_SEED,
    extra_units: int = 0,
    resubmit_rate: float = 0.0,
    forms: tuple[FormSpec, ...] = FORMS,
    forced_superseded: set[tuple[str, str, str]] = frozenset(FORCED_SUPERSEDED),
) -> Dataset:
    factory.random.reseed_random(seed)
    ds = Dataset(forms=forms)
    used_idents = {u.ident for f in forms for u in f.seed_units}

    for form in forms:
        units = list(form.seed_units)
        for _ in range(extra_units):
            unit = UnitFactory.build(
                ident_prefix=form.ident_prefix, ident_digits=form.ident_digits
            )
            while unit.ident in used_idents:
                unit = UnitFactory.build(
                    ident_prefix=form.ident_prefix, ident_digits=form.ident_digits
                )
            used_idents.add(unit.ident)
            units.append(unit)
        ds.units[form.code] = units

        for unit in units:
            versions = _units_per_period(form, unit, seed)
            ds.enhetsinfo[(form.code, unit.ident)] = [
                r
                for p, version in zip(form.periods, versions)
                for r in _info_rows(form, version, p)
            ]

        states = {u.ident: form.new_state() for u in units}
        for periode in form.periods:
            for unit in units:
                ds.enheter.append(
                    EnheterFactory.build(
                        iso_periode=periode, ident=unit.ident, skjema=form.code
                    )
                )
                answers = form.answers(states[unit.ident], periode)
                keys = dict(iso_periode=periode, skjema=form.code, ident=unit.ident)

                active = SkjemaMottakFactory.build(**keys, skjema_versjon=form.version)
                kontakt = KontaktInfoFactory.build(
                    **keys,
                    refnr=active.refnr,
                    kontaktperson=unit.kontaktperson,
                    epost=unit.epost,
                    telefon=unit.telefon,
                )
                active_sub = Submission(
                    form,
                    unit,
                    active,
                    kontakt,
                    _data_rows(form, unit, periode, active.refnr, answers),
                )

                if (
                    form.code,
                    periode,
                    unit.ident,
                ) in forced_superseded or randgen.random() < resubmit_rate:
                    earlier = active.dato_mottatt - timedelta(
                        days=randgen.randint(1, 7), seconds=randgen.randrange(86_400)
                    )
                    old = SkjemaMottakFactory.build(
                        **keys,
                        skjema_versjon=form.old_version,
                        status="Ferdig",
                        aktiv=False,
                        dato_mottatt=earlier,
                    )
                    old_answers = _superseded_answers(form, answers)
                    ds.submissions.append(
                        Submission(
                            form,
                            unit,
                            old,
                            None,
                            _data_rows(form, unit, periode, old.refnr, old_answers),
                        )
                    )
                ds.submissions.append(active_sub)
    return ds


# --------------------------------------------------------------------------- #
# Writing the .sql files
# --------------------------------------------------------------------------- #
def sql_value(value) -> str:
    if value is None:
        return "NULL"
    if isinstance(value, bool):
        return "TRUE" if value else "FALSE"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, datetime):
        return f"'{value.strftime(TIMESTAMP_FORMAT)}'"
    return "'" + str(value).replace("'", "''") + "'"


def insert_block(table: str, row_type: type, rows: list) -> str:
    columns = [f.name for f in fields(row_type)]
    values = ",\n".join(
        "    (" + ", ".join(sql_value(getattr(r, c)) for c in columns) + ")"
        for r in rows
    )
    return f"INSERT INTO {table} ({', '.join(columns)}) VALUES\n{values};"


def _header(ds: Dataset, title: list[str]) -> str:
    forms = [
        f"{f.code} ({f.periodicity}, {f.periods[0]} .. {f.periods[-1]})"
        for f in ds.forms
    ]
    forms_text = (
        forms[0] if len(forms) == 1 else ", ".join(forms[:-1]) + " and " + forms[-1]
    )
    counts = {len(ds.units[f.code]) for f in ds.forms}
    if len(counts) == 1:
        units_text = (
            f"Each form has {counts.pop()} units that are present in every period."
        )
    else:
        per_form = ", ".join(f"{f.code} {len(ds.units[f.code])}" for f in ds.forms)
        units_text = f"Units per form: {per_form}; all present in every period."
    lines = [
        *title,
        "-- The table is created by schema_sqlite.sql / schema_postgres.sql; `id` is",
        "-- omitted so new rows can be appended without renumbering.",
        "--",
        f"-- Forms: {forms_text}.",
        f"-- {units_text}",
        "--",
        "-- Generated by seed_altinn.py. Change the generator, not this file.",
    ]
    return "\n".join(lines)


def _write(path: Path, header: str, blocks: list[str]) -> None:
    path.write_text(
        header + "\n\n" + "\n\n".join(blocks) + "\n", encoding="utf-8", newline="\n"
    )


def write_sql_files(ds: Dataset, out_dir: Path = OUT_DIR) -> dict[str, int]:
    """Write the five data files and return the number of rows per table."""
    out_dir.mkdir(parents=True, exist_ok=True)
    counts: dict[str, int] = {}

    # enheter
    blocks = []
    for f in ds.forms:
        rows = [r for r in ds.enheter if r.skjema == f.code]
        blocks.append(
            f"-- {f.code}: {len(ds.units[f.code])} units x {len(f.periods)} periods\n"
            + insert_block("enheter", Enheter, rows)
        )
    _write(
        out_dir / "enheter.sql",
        _header(
            ds,
            [
                "-- Testdata for the `enheter` table (INSERT statements only).",
                "-- One row per unit that is part of the sample in a given period.",
            ],
        ),
        blocks,
    )
    counts["enheter"] = len(ds.enheter)

    # enhetsinfo
    blocks = []
    for f in ds.forms:
        for unit in ds.units[f.code]:
            rows = ds.enhetsinfo[(f.code, unit.ident)]
            blocks.append(
                f"-- {f.code} / {unit.ident} ({unit.navn})\n"
                + insert_block("enhetsinfo", EnhetsInfo, rows)
            )
    _write(
        out_dir / "enhetsinfo.sql",
        _header(
            ds,
            [
                "-- Testdata for the `enhetsinfo` table (INSERT statements only).",
                "-- Long-format unit metadata: one row per (period, unit, variabel).",
            ],
        ),
        blocks,
    )
    counts["enhetsinfo"] = sum(len(v) for v in ds.enhetsinfo.values())

    # skjemamottak
    blocks = []
    for f in ds.forms:
        subs = [s for s in ds.submissions if s.form is f]
        inactive = [s for s in subs if not s.mottak.aktiv]
        note = ""
        if len(inactive) == 1:
            m = inactive[0].mottak
            note = f" (plus one inactive, superseded submission for {m.ident} in {m.iso_periode})"
        elif inactive:
            note = f" (plus {len(inactive)} inactive, superseded submissions)"
        blocks.append(
            f"-- {f.code}: one active submission per unit and period{note}\n"
            + insert_block("skjemamottak", SkjemaMottak, [s.mottak for s in subs])
        )
    _write(
        out_dir / "skjemamottak.sql",
        _header(
            ds,
            [
                "-- Testdata for the `skjemamottak` table (INSERT statements only).",
                "-- One row per received submission. `refnr` links to kontaktinfo and skjemadata.",
            ],
        ),
        blocks,
    )
    counts["skjemamottak"] = len(ds.submissions)

    # kontaktinfo
    blocks = []
    for f in ds.forms:
        rows = [s.kontakt for s in ds.submissions if s.form is f and s.kontakt]
        blocks.append(
            f"-- {f.code}: one row per active submission\n"
            + insert_block("kontaktinfo", KontaktInfo, rows)
        )
    _write(
        out_dir / "kontaktinfo.sql",
        _header(
            ds,
            [
                "-- Testdata for the `kontaktinfo` table (INSERT statements only).",
                "-- Contact details reported together with a submission. NULLs are intentional.",
            ],
        ),
        blocks,
    )
    counts["kontaktinfo"] = sum(1 for s in ds.submissions if s.kontakt)

    # skjemadata
    blocks = []
    for s in ds.submissions:
        m = s.mottak
        tag = "" if m.aktiv else " (inactive submission)"
        blocks.append(
            f"-- {s.form.code} / {s.unit.ident} / {m.iso_periode} / refnr {m.refnr}{tag}\n"
            + insert_block("skjemadata", Skjemadata, s.data)
        )
    _write(
        out_dir / "skjemadata.sql",
        _header(
            ds,
            [
                "-- Testdata for the `skjemadata` table (INSERT statements only).",
                "-- Long-format form answers. `feltsti` is the full path, `dybde` the path depth",
                "-- and `indeks` the position within the innermost repeating group. Root level",
                "-- fields have NULL dybde/indeks; group fields use dybde 3, nested groups dybde 5.",
            ],
        ),
        blocks,
    )
    counts["skjemadata"] = sum(len(s.data) for s in ds.submissions)
    return counts


def generate(
    out_dir: Path = OUT_DIR,
    seed: int = DEFAULT_SEED,
    extra_units: int = 0,
    resubmit_rate: float = 0.0,
) -> dict[str, int]:
    """Build the dataset and write the .sql files. Returns the row count per table."""
    return write_sql_files(build_dataset(seed, extra_units, resubmit_rate), out_dir)


def main() -> None:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument("--out-dir", type=Path, default=OUT_DIR)
    ap.add_argument("--seed", type=int, default=DEFAULT_SEED)
    ap.add_argument(
        "--extra-units",
        type=int,
        default=0,
        help="random units per form, besides the 3 fixed ones",
    )
    ap.add_argument(
        "--resubmit-rate",
        type=float,
        default=0.0,
        help="share of submissions that get an earlier, superseded one",
    )
    args = ap.parse_args()

    counts = generate(args.out_dir, args.seed, args.extra_units, args.resubmit_rate)
    print(f"Wrote .sql files to {args.out_dir}")
    for table, n in counts.items():
        print(f"  {table:<14}{n:>8,} rows")


if __name__ == "__main__":
    main()
