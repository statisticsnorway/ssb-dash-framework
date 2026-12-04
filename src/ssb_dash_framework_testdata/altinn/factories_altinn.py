"""Factory Boy factories for the Altinn testdata.

One row type and one factory per table (enheter, enhetsinfo, skjemamottak,
kontaktinfo, skjemadata) plus a `Unit` factory for the reporting units. The
rows are plain dataclasses, not ORM objects: seed_altinn.py renders them to the
INSERT statements in the .sql files that build_db.py loads.

The tables share no foreign keys, only the keys iso_periode / skjema / ident /
refnr, so the seed script passes those in explicitly. Everything draws from
factory_boy's random generator, so ``factory.random.reseed_random(seed)`` makes
the output reproducible.
"""

from __future__ import annotations

import calendar
import functools
import random
import re
from dataclasses import dataclass
from datetime import datetime
from datetime import timedelta

import factory
from factory.random import randgen
from faker import Faker
from klass import KlassClassification

LOCALE = "no_NO"
_fake = Faker(LOCALE)  # shares its random state with factory_boy

# --------------------------------------------------------------------------- #
# Tunables
# --------------------------------------------------------------------------- #
EMPTY_COMMENT = ""  # comment columns without a comment are "" and never NULL
STATUSES = ("Ferdig", "Under arbeid", "Ubehandlet")
PHRASE_NEW_CONTACT = "Ny kontaktperson fra neste periode"
PHRASE_DEMANDING = "Krevende utfylling"

KLASS_DATE = "2026-01-01"  # the code lists are fetched as valid on this date
KLASS_NAERING = 6  # Standard for næringsgruppering (SN2025)
KLASS_KOMMUNE = 131  # Standard for kommuneinndeling


# --------------------------------------------------------------------------- #
# Row types (columns in the same order as the INSERT statements)
# --------------------------------------------------------------------------- #
@dataclass
class Enheter:
    iso_periode: str
    ident: str
    skjema: str


@dataclass
class EnhetsInfo:
    iso_periode: str
    ident: str
    variabel: str
    verdi: str | None


@dataclass
class SkjemaMottak:
    iso_periode: str
    start_dato: datetime
    slutt_dato: datetime
    skjema: str
    skjema_versjon: str | None
    ident: str
    refnr: str
    kommentar: str
    dato_mottatt: datetime
    status: str
    aktiv: bool


@dataclass
class KontaktInfo:
    iso_periode: str
    skjema: str
    ident: str
    refnr: str
    kontaktperson: str
    epost: str | None
    telefon: str
    bekreftet_kontaktinfo: str
    kommentar_kontaktinfo: str
    kommentar_krevende: str


@dataclass
class Skjemadata:
    iso_periode: str
    skjema: str
    ident: str
    refnr: str
    feltsti: str
    feltnavn: str
    verdi: str | None
    alias: str | None
    dybde: int | None
    indeks: int | None


@dataclass
class Unit:
    """A reporting unit: what goes into enhetsinfo plus its contact person."""

    ident: str
    orgnr: str
    enhets_type: str
    navn: str
    gateadresse: str
    postnr: str
    poststed: str
    avdeling: str | None
    kontaktperson: str
    epost: str | None
    telefon: str
    naering: str
    kommune: str


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #
def make_orgnr() -> str:
    """Random 9-digit Norwegian organisation number with a valid mod-11 check digit."""
    weights = (3, 2, 7, 6, 5, 4, 3, 2)
    while True:
        digits = [randgen.choice((8, 9))] + [randgen.randint(0, 9) for _ in range(7)]
        check = 11 - sum(w * d for w, d in zip(weights, digits)) % 11
        if check == 11:
            check = 0
        if check == 10:  # no valid check digit for this base, retry
            continue
        return "".join(map(str, digits)) + str(check)


def make_refnr() -> str:
    """12 hex characters, like the refnr values in the original testdata."""
    return f"{randgen.getrandbits(48):012x}"


def period_bounds(iso_periode: str) -> tuple[datetime, datetime]:
    """Start and end of a 'YYYY-MM' (monthly) or 'YYYY' (yearly) period."""
    year_s, _, month_s = iso_periode.partition("-")
    year = int(year_s)
    first_month, last_month = (int(month_s), int(month_s)) if month_s else (1, 12)
    start = datetime(year, first_month, 1)
    end = datetime(
        year, last_month, calendar.monthrange(year, last_month)[1], 23, 59, 59, 999_999
    )
    return start, end


def random_received(iso_periode: str) -> datetime:
    """A reception time inside the period: the last 12 days of a month, the last 30 of a year."""
    start, end = period_bounds(iso_periode)
    window_days = 12 if start.month == end.month else 30
    offset = timedelta(
        seconds=randgen.randrange(3_600, window_days * 86_400),
        microseconds=randgen.randrange(1_000_000),
    )
    return end - offset


def random_comment(p: float, phrase: str) -> str:
    return phrase if randgen.random() < p else EMPTY_COMMENT


def _klass_codes(classification_id: int, level: int | None = None) -> tuple[str, ...]:
    codes = KlassClassification(classification_id).get_codes(
        from_date=KLASS_DATE, select_level=level
    )
    return tuple(sorted(codes.data["code"]))


@functools.cache
def naering_codes() -> tuple[str, ...]:
    """Top-level (næringshovedområde) codes of the KLASS næring classification."""
    return _klass_codes(KLASS_NAERING, level=1)


@functools.cache
def kommune_codes() -> tuple[str, ...]:
    """KLASS kommune codes, without 9999 Uoppgitt. Fylke is the first two digits."""
    return tuple(c for c in _klass_codes(KLASS_KOMMUNE) if c != "9999")


def _ascii(name: str) -> str:
    table = str.maketrans({"æ": "ae", "ø": "o", "å": "a"})
    return ".".join(re.sub(r"[^a-z]+", " ", name.lower().translate(table)).split())


# --------------------------------------------------------------------------- #
# Factories
# --------------------------------------------------------------------------- #
class UnitFactory(factory.Factory):
    """A random reporting unit. `ident_prefix`/`ident_digits` control the ident format."""

    class Meta:
        model = Unit

    class Params:
        ident_prefix = "12"
        ident_digits = 6
        first_name = factory.LazyFunction(_fake.first_name)
        last_name = factory.LazyFunction(_fake.last_name)

    ident = factory.LazyAttribute(
        lambda o: f"{o.ident_prefix}{randgen.randrange(10 ** o.ident_digits):0{o.ident_digits}d}"
    )
    orgnr = factory.LazyFunction(make_orgnr)
    enhets_type = factory.LazyFunction(lambda: randgen.choice(("BEDR", "FRTK")))
    navn = factory.LazyFunction(lambda: _fake.company().upper())
    gateadresse = factory.LazyFunction(_fake.street_address)
    postnr = factory.LazyFunction(_fake.postcode)
    poststed = factory.LazyFunction(lambda: _fake.city().upper())
    avdeling = factory.LazyFunction(
        lambda: randgen.choice(
            (None, "AVD ENG", "AVD DRIVHUS", "AVD HUSDYR", "AVD LAGER")
        )
    )
    kontaktperson = factory.LazyAttribute(
        lambda o: f"{o.first_name} {o.last_name}".upper()
    )
    # Some units have no email, on purpose
    epost = factory.LazyAttribute(
        lambda o: (
            None
            if randgen.random() < 0.3
            else f"{_ascii(o.first_name)}.{_ascii(o.last_name)}@example.no"
        )
    )
    telefon = factory.LazyFunction(
        lambda: randgen.choice("49") + f"{randgen.randrange(10 ** 7):07d}"
    )
    # Drawn from an ident-seeded RNG so the shared random stream, and with it the
    # rest of the generated data, does not shift when these fields are added.
    naering = factory.LazyAttribute(
        lambda o: random.Random(f"naering-{o.ident}").choice(naering_codes())
    )
    kommune = factory.LazyAttribute(
        lambda o: random.Random(f"kommune-{o.ident}").choice(kommune_codes())
    )


class EnheterFactory(factory.Factory):
    class Meta:
        model = Enheter

    iso_periode = "2026-01"
    ident = factory.LazyFunction(lambda: f"12{randgen.randrange(10 ** 6):06d}")
    skjema = "RA-0187"


class EnhetsInfoFactory(factory.Factory):
    class Meta:
        model = EnhetsInfo

    iso_periode = "2026-01"
    ident = factory.LazyFunction(lambda: f"12{randgen.randrange(10 ** 6):06d}")
    variabel = "enhetsNavn"
    verdi = factory.LazyFunction(lambda: _fake.company().upper())


class SkjemaMottakFactory(factory.Factory):
    class Meta:
        model = SkjemaMottak

    iso_periode = "2026-01"
    skjema = "RA-0187"
    skjema_versjon = "1.8.2"
    ident = factory.LazyFunction(lambda: f"12{randgen.randrange(10 ** 6):06d}")
    refnr = factory.LazyFunction(make_refnr)
    start_dato = factory.LazyAttribute(lambda o: period_bounds(o.iso_periode)[0])
    slutt_dato = factory.LazyAttribute(lambda o: period_bounds(o.iso_periode)[1])
    kommentar = EMPTY_COMMENT
    dato_mottatt = factory.LazyAttribute(lambda o: random_received(o.iso_periode))
    status = factory.LazyFunction(lambda: randgen.choice(STATUSES))
    aktiv = True


class KontaktInfoFactory(factory.Factory):
    class Meta:
        model = KontaktInfo

    iso_periode = "2026-01"
    skjema = "RA-0187"
    ident = factory.LazyFunction(lambda: f"12{randgen.randrange(10 ** 6):06d}")
    refnr = factory.LazyFunction(make_refnr)
    kontaktperson = factory.LazyFunction(
        lambda: f"{_fake.first_name()} {_fake.last_name()}".upper()
    )
    epost = None
    telefon = factory.LazyFunction(
        lambda: randgen.choice("49") + f"{randgen.randrange(10 ** 7):07d}"
    )
    bekreftet_kontaktinfo = "1"
    kommentar_kontaktinfo = factory.LazyFunction(
        lambda: random_comment(0.12, PHRASE_NEW_CONTACT)
    )
    kommentar_krevende = factory.LazyFunction(
        lambda: random_comment(0.10, PHRASE_DEMANDING)
    )


class SkjemadataFactory(factory.Factory):
    """One answer (path/value) of a submission. seed_altinn.py fills in the field attributes."""

    class Meta:
        model = Skjemadata

    iso_periode = "2026-01"
    skjema = "RA-0187"
    ident = factory.LazyFunction(lambda: f"12{randgen.randrange(10 ** 6):06d}")
    refnr = factory.LazyFunction(make_refnr)
    feltsti = "/felt"
    feltnavn = "felt"
    verdi = None
    alias = None
    dybde = None
    indeks = None
