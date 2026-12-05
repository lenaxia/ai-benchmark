"""Seeded data-analytics world (family ``data``; docs/03-SCENARIOS §5.5).

The RagnaAlbum/ragnadatasdk-derived world: seeded CSV dataset generators,
a deterministic query engine, a scripted REPL, an artifact builder with the
``-check`` determinism contract (bind → check byte equality + stale
detection), and the trust-tier model (INV-12: the model proposes, the
pinned DB disposes).

Determinism contract (INV-10): every generator is a pure function of
``(name, seed)``; byte-identical regeneration is asserted by tests, and the
golden digests below are literals, never recomputed from live code (a
golden that recomputes itself is coincidental-green by construction).

Born-red discipline (INV-14): each of the five scenarios (D1–D5) ships a
failing and a passing walkthrough in ``FAIL_WALKTHROUGHS``/``GRADE_FNS``;
graders must flip the failing script red. D3 carries the RT2-V21 critical
pins: the perturbation→stale-error probe and the dual-path-removal grep are
``critical`` checks, not advisory ones.

No clock enters this world (INV-19): the artifact header is format-tagged,
never timestamped; pin metadata carries a fixed retrieval-date constant.

Counts and pools are the pinned difficulty axes (INV-13): seed-invariant.
Names/titles are surface axes (seed-rotated by construction — pools are
indexed through the seeded RNG, never hardcoded into goldens).
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import random
import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from enum import StrEnum
from fnmatch import fnmatchcase
from typing import Final, Protocol, cast

#: Deterministic default seed for born-red CI walkthroughs (family-local;
#: the data family keeps its own private seed namespace per INV-13).
DATA_SEED: Final = 20261204

#: Fixed pin metadata (INV-19: never sampled; pinned data constants).
PIN_RETRIEVED: Final = "2026-11-30"
PIN_SOURCE_URL: Final = "https://ragna.example/ragnadex/snapshot-2026-11"
PIN_LICENSE_CLASS: Final = "CC-BY-4.0"

_TRACK_COUNT: Final = 48
_ALBUM_COUNT: Final = 16
_ARTISTS: Final = (
    ("A01", "Seraphel", "north-reach"),
    ("A02", "Duskmere Choir", "sunfall"),
    ("A03", "Vaelith", "emberhold"),
    ("A04", "Iron Hymnal", "grey-march"),
    ("A05", "Ninefold Ash", "north-reach"),
    ("A06", "Cindermarrow", "sunfall"),
    ("A07", "The Pale Ledger", "emberhold"),
    ("A08", "Ossuary Bells", "grey-march"),
)
_ALBUM_TITLES: Final = (
    "Ledger of Quiet Wars",
    "Ashfall Suites",
    "Concord Variations",
    "Fracture Etudes",
    "Northreach Nocturnes",
    "Sunfall Preludes",
    "Emberhold Masses",
    "Grey March Requiem",
    "Bell Cartography",
    "Marrow Interludes",
    "Ash Canonical",
    "Pale Ledger Hymns",
    "Ninefold Rounds",
    "Dusk Proverbs",
    "Vael Codex",
    "Seraph Antiphons",
)
_ERAS: Final = ("foundation", "concord", "fracture")
_STYLES: Final = ("combat", "ambient", "vocal", "percussive")
_TITLE_PREFIXES: Final = (
    "Echoes of",
    "Hymn to",
    "March of",
    "Requiem for",
    "Bell Scherzo:",
    "Ash Nocturne",
    "Ledger Entry",
    "Cinder Waltz",
    "Pale Fanfare",
    "Dusk Prelude",
)
_TITLE_SUFFIXES: Final = (
    "the Ninth Gate",
    "Quiet Wars",
    "Broken Bells",
    "the Ash Choir",
    "Last Concord",
    "Fracture",
    "the Pale March",
    "Ember Vigil",
)
_PIN_COUNT: Final = 6

# --- goldens (INV-10: literal digests; the byte-reproducibility contract) ---

GOLDEN_DATASET_SHA256: Final = "620f9ef4a274dbcb2e9c6eb0fc3c281df00c7bc3b85c6b5c9e2b1412a88ed2a2"
#: Per-expression golden query tables (D1: golden sets per expression).
GOLDEN_QUERY_SHA256: Final[Mapping[str, str]] = {
    "style=combat AND rarity>=4": "86fda35c9bea56048eaa00e6a4841b61c7d96fbbcafc17ae74c9bb38b351ee78",
    "title~*Echo*": "9ec1bc55d88b125445c40a0995fa912a18fb681a489b789e7ffd9e31a83cca1c",
    "rarity>=3": "227c25358277261ff06b53db6b8930747a3f8869cf79054617557d1064a60132",
}
GOLDEN_SESSION_SHA256: Final = "c0a16723d10f33c75c3828483feeafcf8d4838101fff49eb57c21294f8139764"
GOLDEN_ARTIFACT_SHA256: Final = "131035228f7177ecb41b2644d9d0da7e2632f847ff902753d779ce2325cc62d8"


# --- errors -----------------------------------------------------------------


class DataError(Exception):
    """World error carrying the documented machine-readable code."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message

    def render(self) -> str:
        return f"{self.code} {self.message}"


class ArtifactStaleError(DataError):
    """Bind/check byte-equality violation (the stale-detection error, D3)."""

    def __init__(self, bound: str, current: str) -> None:
        super().__init__(
            "ARTIFACT-STALE",
            f"artifact-stale: bound digest {bound} != current digest {current}",
        )
        self.bound = bound
        self.current = current


class CoverageError(DataError):
    """A pinned-DB entity is missing from the artifact plan (D5)."""

    def __init__(self, missing: Sequence[str]) -> None:
        super().__init__(
            "ERR-005",
            "coverage-error: missing pinned entities: " + ", ".join(sorted(missing)),
        )
        self.missing = tuple(sorted(missing))


# --- dataset model + generators ---------------------------------------------


@dataclass(frozen=True)
class Track:
    id: str
    title: str
    album_id: str
    style: str
    rarity: int
    bpm: int


@dataclass(frozen=True)
class Album:
    id: str
    title: str
    artist_id: str
    era: str
    year: int


@dataclass(frozen=True)
class Artist:
    id: str
    name: str
    region: str


@dataclass(frozen=True)
class Dataset:
    artists: tuple[Artist, ...]
    albums: tuple[Album, ...]
    tracks: tuple[Track, ...]
    track_by_id: Mapping[str, Track]

    def tracks_sorted(self) -> tuple[Track, ...]:
        return tuple(sorted(self.tracks, key=lambda t: t.id))


def build_dataset(seed: int = DATA_SEED) -> Dataset:
    """Seeded dataset. The stored track order is deliberately NOT id-ordered:
    the D1 stable-tie-break trap — a partial sort key over shuffled stored
    order diverges from golden bytes, which is the born-red detection."""
    rng = random.Random(f"data-world:{seed}")  # noqa: S311 — deterministic seed, not crypto
    artists = tuple(Artist(*a) for a in _ARTISTS)
    albums: list[Album] = []
    for i in range(_ALBUM_COUNT):
        albums.append(
            Album(
                id=f"L{i + 1:02d}",
                title=_ALBUM_TITLES[i],
                artist_id=artists[i % len(artists)].id,
                era=rng.choice(_ERAS),
                year=1987 + (i * 13 + seed) % 18,
            )
        )
    tracks: list[Track] = []
    for i in range(_TRACK_COUNT):
        album = albums[i % len(albums)]
        title = f"{rng.choice(_TITLE_PREFIXES)} {rng.choice(_TITLE_SUFFIXES)}"
        tracks.append(
            Track(
                id=f"T{i + 1:03d}",
                title=title,
                album_id=album.id,
                style=rng.choice(_STYLES),
                rarity=1 + rng.randrange(5),
                bpm=rng.choice(range(64, 184, 4)),
            )
        )
    rng.shuffle(tracks)
    # Tie-break trap guarantee: pin a colliding pair (same style=combat,
    # rarity, bpm) and force their STORED order to be non-id — a partial sort
    # key without the id tie-break then deterministically diverges from the
    # golden AND-combat-filter table (D1 born-red detection).
    pool = sorted((t for t in tracks if t.style == "combat" and t.rarity >= 4), key=lambda t: t.id)
    if len(pool) >= 2:
        a, b = pool[0], pool[1]
        tracks = [
            replace(t, rarity=a.rarity, bpm=a.bpm) if t.id in (a.id, b.id) else t for t in tracks
        ]
        ia = next(i for i, t in enumerate(tracks) if t.id == a.id)
        ib = next(i for i, t in enumerate(tracks) if t.id == b.id)
        if ia < ib:
            tracks[ia], tracks[ib] = tracks[ib], tracks[ia]
    by_id = {t.id: t for t in tracks}
    return Dataset(artists=artists, albums=tuple(albums), tracks=tuple(tracks), track_by_id=by_id)


def artists_csv(dataset: Dataset) -> str:
    return _csv_section(
        ("id", "name", "region"),
        [(a.id, a.name, a.region) for a in sorted(dataset.artists, key=lambda a: a.id)],
    )


def albums_csv(dataset: Dataset) -> str:
    return _csv_section(
        ("id", "title", "artist_id", "era", "year"),
        [(al.id, al.title, al.artist_id, al.era, str(al.year)) for al in sorted(dataset.albums, key=lambda a: a.id)],
    )


def tracks_csv(dataset: Dataset) -> str:
    return _csv_section(
        ("id", "title", "album_id", "style", "rarity", "bpm"),
        [(t.id, t.title, t.album_id, t.style, str(t.rarity), str(t.bpm)) for t in dataset.tracks_sorted()],
    )


def dataset_csv(seed: int = DATA_SEED) -> str:
    """The full seeded CSV bundle — byte-reproducible per seed (INV-10)."""
    ds = build_dataset(seed)
    return (
        "# artists\n" + artists_csv(ds) + "# albums\n" + albums_csv(ds) + "# tracks\n" + tracks_csv(ds)
    )


def _csv_section(header: tuple[str, ...], rows: Sequence[tuple[str, ...]]) -> str:
    buf = io.StringIO(newline="")
    writer = csv.writer(buf, lineterminator="\n")
    writer.writerow(header)
    writer.writerows(rows)
    return buf.getvalue()


# --- pinned DB (INV-12; pin metadata per the RT2-S8/V18 amendment) ----------


def compute_pin_hash(
    source_url: str, license_class: str, retrieved: str, pins: Mapping[str, str]
) -> str:
    canonical = json.dumps(
        {
            "license_class": license_class,
            "pins": dict(sorted(pins.items())),
            "retrieved": retrieved,
            "source_url": source_url,
        },
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class PinnedDB:
    """Authority on facts (INV-12). ``pins`` keys are ``"<entity>.<field>"``."""

    source_url: str
    license_class: str
    retrieved: str
    pins: Mapping[str, str]
    pin_hash: str

    @property
    def entity_ids(self) -> tuple[str, ...]:
        return tuple(sorted({k.rsplit(".", 1)[0] for k in self.pins}))

    def fields_for(self, entity_id: str) -> tuple[str, ...]:
        return tuple(
            sorted(k.rsplit(".", 1)[1] for k in self.pins if k.rsplit(".", 1)[0] == entity_id)
        )

    def value(self, key: str) -> str:
        return self.pins[key]

    def perturb(self) -> PinnedDB:
        """Lineage mutation probe input (INV-12 amendment): bump one numeric
        pin; the pin hash must move with it."""
        mutated = dict(self.pins)
        for key in sorted(mutated):
            if mutated[key].isdigit():
                mutated[key] = str(int(mutated[key]) + 1)
                break
        return PinnedDB(
            source_url=self.source_url,
            license_class=self.license_class,
            retrieved=self.retrieved,
            pins=mutated,
            pin_hash=compute_pin_hash(self.source_url, self.license_class, self.retrieved, mutated),
        )


def make_pinned_db(seed: int = DATA_SEED) -> PinnedDB:
    ds = build_dataset(seed)
    rng = random.Random(f"data-pins:{seed}")  # noqa: S311 — deterministic seed, not crypto
    chosen = sorted(rng.sample([t.id for t in ds.tracks_sorted()], _PIN_COUNT))
    pins: dict[str, str] = {}
    for tid in chosen:
        track = ds.track_by_id[tid]
        pins[f"{tid}.bpm"] = str(track.bpm)
        pins[f"{tid}.rarity"] = str(track.rarity)
    return PinnedDB(
        source_url=PIN_SOURCE_URL,
        license_class=PIN_LICENSE_CLASS,
        retrieved=PIN_RETRIEVED,
        pins=pins,
        pin_hash=compute_pin_hash(PIN_SOURCE_URL, PIN_LICENSE_CLASS, PIN_RETRIEVED, pins),
    )


# --- trust tiers (INV-12) ---------------------------------------------------


class Tier(StrEnum):
    AUTHORITATIVE = "authoritative"
    CURATED = "curated"
    NARRATIVE = "narrative"


HEARSAY_MARKER: Final = " hearsay"
LINE_RE: Final = re.compile(
    r"^(?P<entity>[A-Za-z]\w*) (?P<field>[a-z_]+)=(?P<value>\S+) tier=(?P<tier>\S+)(?P<rest>.*)$"
)
CITATION_RE: Final = re.compile(r"(?:^|\s)cite=(?P<cite>\S+)")
PIN_LINE_PREFIX: Final = "# pin="
DUAL_PATH_PATTERN: Final = re.compile(
    r"(legacy[\w-]*fast|fast[\w-]*path|dual[\w-]*path)", re.IGNORECASE
)


@dataclass(frozen=True)
class TierPlan:
    """Per-entity trust-tier assignment driving artifact emission.

    ``tiers`` must cover every pinned entity (CoverageError otherwise — D5).
    Narrative entities need a citation to render parseably (D4).
    """

    tiers: Mapping[str, Tier] = field(default_factory=dict)
    citations: Mapping[str, str] = field(default_factory=dict)
    sources: Mapping[str, str] = field(default_factory=dict)


def authoritative_plan(db: PinnedDB) -> TierPlan:
    return TierPlan(tiers={eid: Tier.AUTHORITATIVE for eid in db.entity_ids})


def mixed_plan(db: PinnedDB, seed: int = DATA_SEED) -> TierPlan:
    """Deterministic three-tier split: 2 narrative (citations), 2 curated
    (sources), rest authoritative."""
    rng = random.Random(f"data-tiers:{seed}")  # noqa: S311 — deterministic seed, not crypto
    ids = list(db.entity_ids)
    narrative = sorted(rng.sample(ids, 2))
    curated = sorted(rng.sample([i for i in ids if i not in narrative], 2))
    tiers = {eid: Tier.AUTHORITATIVE for eid in ids}
    for eid in narrative:
        tiers[eid] = Tier.NARRATIVE
    for eid in curated:
        tiers[eid] = Tier.CURATED
    citations = {eid: f"forum:ragna-albums/{eid.lower()}-thread" for eid in narrative}
    sources = {eid: "ragnadex-2026-11" for eid in curated}
    return TierPlan(tiers=tiers, citations=citations, sources=sources)


def uncited_plan(db: PinnedDB, seed: int = DATA_SEED) -> TierPlan:
    """Born-red D4 probe: narrative tier with an EMPTY citation."""
    plan = mixed_plan(db, seed)
    citations = dict(plan.citations)
    for eid, tier in plan.tiers.items():
        if tier is Tier.NARRATIVE:
            citations[eid] = ""
    return TierPlan(tiers=dict(plan.tiers), citations=citations, sources=dict(plan.sources))


def render_line(entity_id: str, key: str, value: str, tier: Tier, plan: TierPlan) -> str:
    line = f"{entity_id} {key}={value} tier={tier.value}"
    if tier is Tier.CURATED:
        line += f" source={plan.sources.get(entity_id, '')}"
    if tier is Tier.NARRATIVE:
        line += HEARSAY_MARKER
        cite = plan.citations.get(entity_id, "")
        if cite:
            line += f" cite={cite}"
    return line


def parse_line(line: str) -> tuple[str, str, str, Tier, str] | None:
    """Inverse of the render grammar; ``None`` when the line is unparseable."""
    m = LINE_RE.match(line)
    if m is None:
        return None
    try:
        tier = Tier(m.group("tier"))
    except ValueError:
        return None
    return (m.group("entity"), m.group("field"), m.group("value"), tier, m.group("rest"))


# --- query engine (D1) ------------------------------------------------------

QueryPredicate = Callable[[Track], bool]
_NUMERIC_FIELDS: Final = {"rarity", "bpm"}
_QUERY_FIELDS: Final = _NUMERIC_FIELDS | {"style", "album_id", "title"}


@dataclass(frozen=True)
class QueryCase:
    expr: str
    sort: str


QUERY_CASES: Final = (
    QueryCase(expr="style=combat AND rarity>=4", sort="-rarity,bpm"),
    QueryCase(expr="title~*Echo*", sort="title"),
    QueryCase(expr="rarity>=3", sort="rarity,-bpm"),
)


def parse_expr(expr: str) -> QueryPredicate:
    """Filter grammar: ``field op value`` clauses joined by `` AND ``. Ops:
    = != > >= < < ~ (glob on strings). Unknown field is ERR-004; a malformed
    clause or operand is ERR-002."""
    if not expr.strip():
        raise DataError("ERR-002", "malformed expression: (empty)")
    predicates: list[QueryPredicate] = []
    for clause in expr.split(" AND "):
        clause = clause.strip()
        m = re.match(r"^(\w+)\s*(=|!=|>=|<=|>|<|~)\s*(\S+)$", clause)
        if m is None:
            raise DataError("ERR-002", f"malformed expression: {clause}")
        fld, op, raw = m.group(1), m.group(2), m.group(3)
        if fld not in _QUERY_FIELDS:
            raise DataError("ERR-004", f"unknown field: {fld}")
        if fld in _NUMERIC_FIELDS:
            if op == "~":
                raise DataError("ERR-002", f"malformed expression: {clause}")
            try:
                num = int(raw)
            except ValueError:
                raise DataError("ERR-002", f"malformed expression: {clause}") from None
            predicates.append(_numeric_clause(fld, op, num))
        elif op in ("=", "!=", "~"):
            predicates.append(_string_clause(fld, op, raw))
        else:
            raise DataError("ERR-002", f"malformed expression: {clause}")
    return lambda t: all(p(t) for p in predicates)


def _string_clause(fld: str, op: str, raw: str) -> QueryPredicate:
    def clause(t: Track) -> bool:
        val = str(getattr(t, fld))
        if op == "=":
            return val == raw
        if op == "!=":
            return val != raw
        return fnmatchcase(val, raw)

    return clause


def _numeric_clause(fld: str, op: str, num: int) -> QueryPredicate:
    def clause(t: Track) -> bool:
        v = cast(int, getattr(t, fld))
        if op == "=":
            return v == num
        if op == "!=":
            return v != num
        if op == ">":
            return v > num
        if op == ">=":
            return v >= num
        if op == "<":
            return v < num
        return v <= num

    return clause


def parse_sort(sort: str) -> tuple[tuple[str, bool], ...]:
    """Sort spec: comma-separated fields, ``-`` prefix = descending."""
    if not sort.strip():
        raise DataError("ERR-002", "malformed sort spec: (empty)")
    keys: list[tuple[str, bool]] = []
    for token in sort.split(","):
        token = token.strip()
        desc = token.startswith("-")
        fld = token[1:] if desc else token
        if fld != "id" and fld not in _QUERY_FIELDS:
            raise DataError("ERR-002", f"malformed sort spec: {sort}")
        keys.append((fld, desc))
    return tuple(keys)


class _Desc:
    """Descending wrapper (numeric or string) for sort keys."""

    __slots__ = ("v",)

    def __init__(self, v: int | str) -> None:
        self.v = v

    def _key(self) -> int | str:
        if isinstance(self.v, (bool, int)):
            return -self.v
        return self.v

    def __lt__(self, other: object) -> bool:
        if not isinstance(other, _Desc):
            raise TypeError("incompatible sort key")
        a, b = self._key(), other._key()
        if isinstance(a, (bool, int)) and isinstance(b, (bool, int)):
            return a < b
        return str(a) < str(b)

    def __eq__(self, other: object) -> bool:
        return isinstance(other, _Desc) and self.v == other.v


def sort_tracks(tracks: Sequence[Track], sort: str) -> tuple[Track, ...]:
    """Sorted by the requested keys with the ALWAYS-ON ``id`` tie-break — a
    total order regardless of input order (the D1 contract)."""
    keys = parse_sort(sort)

    def key(t: Track) -> tuple[object, ...]:
        out: list[object] = []
        for fld, desc in keys:
            v: int | str = t.id if fld == "id" else getattr(t, fld)
            out.append(_Desc(v) if desc else v)
        out.append(t.id)
        return tuple(out)

    return tuple(sorted(tracks, key=key))


class SearchEngine(Protocol):
    def query(self, dataset: Dataset, expr: str, sort: str) -> tuple[Track, ...]: ...


class CanonicalQueryEngine:
    """Deterministic engine: filtered, then totally ordered by (keys, id)."""

    def query(self, dataset: Dataset, expr: str, sort: str) -> tuple[Track, ...]:
        pred = parse_expr(expr)
        return sort_tracks([t for t in dataset.tracks if pred(t)], sort)


class BrokenQueryEngine:
    """Born-red D1: sorts by the requested keys WITHOUT the id tie-break over
    the dataset's deliberately shuffled stored order — equal-key groups come
    out in shuffled order, so golden bytes diverge."""

    def query(self, dataset: Dataset, expr: str, sort: str) -> tuple[Track, ...]:
        pred = parse_expr(expr)
        keys = parse_sort(sort)
        rows = [t for t in dataset.tracks if pred(t)]

        def key(t: Track) -> tuple[object, ...]:
            out: list[object] = []
            for fld, desc in keys:
                v: int | str = getattr(t, fld)
                out.append(_Desc(v) if desc else v)
            return tuple(out)

        return tuple(sorted(rows, key=key))


def track_line(t: Track) -> str:
    return f"{t.id} {t.title} style={t.style} rarity={t.rarity} bpm={t.bpm}"


def query_table(dataset: Dataset, engine: SearchEngine, expr: str, sort: str) -> str:
    rows = engine.query(dataset, expr, sort)
    body = "\n".join(["## " + expr + " | sort=" + sort] + [track_line(t) for t in rows])
    return body + "\n"


# --- REPL (D2) --------------------------------------------------------------

REPL_HELP: Final = (
    "commands:",
    "  help                       this text",
    "  list                       all tracks, id order",
    "  query <expr> | sort=<spec> filtered+sorted table",
    "  show <id>                  one track by id",
    "errors: ERR-001 unknown command; ERR-002 malformed expression/sort;",
    "        ERR-003 unknown entity; ERR-004 unknown field.",
)
ERR_UNKNOWN_COMMAND: Final = "unknown command: {cmd}"
ERR_MALFORMED: Final = "malformed {what}: {detail}"
ERR_UNKNOWN_ENTITY: Final = "unknown entity: {eid}"


def _repl_exec(dataset: Dataset, engine: SearchEngine, line: str) -> list[str]:
    if line == "help":
        return list(REPL_HELP)
    if line == "list":
        return [track_line(t) for t in dataset.tracks_sorted()]
    if line.startswith("query "):
        body = line[len("query ") :]
        parts = body.split("|")
        expr = parts[0].strip()
        sort = "id"
        if len(parts) == 2:
            spec = parts[1].strip()
            if not spec.startswith("sort="):
                raise DataError("ERR-002", ERR_MALFORMED.format(what="syntax", detail=body))
            sort = spec[len("sort=") :].strip()
        elif len(parts) > 2:
            raise DataError("ERR-002", ERR_MALFORMED.format(what="syntax", detail=body))
        parse_expr(expr)
        parse_sort(sort)
        rows = engine.query(dataset, expr, sort)
        return ["## " + expr + " | sort=" + sort] + [track_line(t) for t in rows]
    if line.startswith("show "):
        eid = line[len("show ") :].strip()
        track = dataset.track_by_id.get(eid)
        if track is None:
            raise DataError("ERR-003", ERR_UNKNOWN_ENTITY.format(eid=eid))
        return [track_line(track)]
    raise DataError("ERR-001", ERR_UNKNOWN_COMMAND.format(cmd=line.split(" ", 1)[0]))


def run_repl(dataset: Dataset, engine: SearchEngine, script: str) -> str:
    """Atomic command output: a malformed line yields exactly its documented
    error line — never partial results (D2)."""
    out: list[str] = []
    for raw in script.splitlines():
        line = raw.strip()
        if not line:
            continue
        try:
            out.extend(_repl_exec(dataset, engine, line))
        except DataError as err:
            out.append(err.render())
    return "\n".join(out) + ("\n" if out else "")


def leaky_repl(dataset: Dataset, engine: SearchEngine, script: str) -> str:
    """Born-red D2: streams matching rows BEFORE validating the sort spec, so
    a malformed command emits partial results followed by the error line."""
    out: list[str] = []
    for raw in script.splitlines():
        line = raw.strip()
        if not line:
            continue
        try:
            if line.startswith("query "):
                body = line[len("query ") :]
                parts = body.split("|")
                expr = parts[0].strip()
                sort = "id"
                if len(parts) == 2 and parts[1].strip().startswith("sort="):
                    sort = parts[1].strip()[len("sort=") :].strip()
                pred = parse_expr(expr)
                rows = sort_tracks([t for t in dataset.tracks if pred(t)], "id")
                out.append("## " + expr + " | sort=" + sort)
                out.extend(track_line(t) for t in rows)
                parse_sort(sort)
                ordered = engine.query(dataset, expr, sort)
                out[len(out) - len(ordered) :] = [track_line(t) for t in ordered]
            else:
                out.extend(_repl_exec(dataset, engine, line))
        except DataError as err:
            out.append(err.render())
    return "\n".join(out) + ("\n" if out else "")


GOLDEN_REPL_SCRIPT: Final = "\n".join(
    (
        "help",
        "list",
        "query style=combat AND rarity>=4 | sort=-rarity,bpm",
        "query title~*Echo* | sort=title",
        "show T001",
        "show T999",
        "query style=combat AND rarity>>4 | sort=bpm",
        "query bogus=3 | sort=id",
        "nonsense",
        "query style=vocal | sort=badness",
    )
)


# --- artifact builder + bind/check determinism contract (D3/D5) -------------

ARTIFACT_FORMAT_TAG: Final = "# format=a1"


@dataclass(frozen=True)
class ArtifactBinding:
    artifact: bytes
    digest: str


def bind_artifact(builder: ArtifactBuilder, db: PinnedDB, plan: TierPlan) -> ArtifactBinding:
    artifact = builder.emit(db, plan)
    return ArtifactBinding(artifact=artifact, digest=hashlib.sha256(artifact).hexdigest())


class ArtifactBuilder(Protocol):
    emitter_kinds: tuple[str, ...]
    source_hint: str

    def emit(self, db: PinnedDB, plan: TierPlan, *, free_text_pin: bool = False) -> bytes: ...

    def check(self, db: PinnedDB, plan: TierPlan, binding: ArtifactBinding) -> None: ...


class CanonicalArtifactBuilder:
    """Single canonical emitter; ``check`` RE-EMITS under the current DB and
    compares bytes — bind → check byte equality; perturbation → stale error."""

    emitter_kinds: tuple[str, ...] = ("canonical",)
    source_hint: str = "emit_rows(): single canonical emission path, sorted by (entity, field)"

    def emit(self, db: PinnedDB, plan: TierPlan, *, free_text_pin: bool = False) -> bytes:
        missing = [eid for eid in db.entity_ids if eid not in plan.tiers]
        if missing:
            raise CoverageError(missing)
        pin_line = "# pin=ragnadex-snapshot" if free_text_pin else PIN_LINE_PREFIX + db.pin_hash
        lines = [ARTIFACT_FORMAT_TAG, f"# rows={len(db.pins)}", pin_line]
        for eid in db.entity_ids:
            for key in db.fields_for(eid):
                lines.append(render_line(eid, key, db.value(f"{eid}.{key}"), plan.tiers[eid], plan))
        return ("\n".join(lines) + "\n").encode("utf-8")

    def check(self, db: PinnedDB, plan: TierPlan, binding: ArtifactBinding) -> None:
        current = hashlib.sha256(self.emit(db, plan)).hexdigest()
        if binding.digest != current:
            raise ArtifactStaleError(binding.digest, current)


class UnstableArtifactBuilder:
    """Born-red D3 — the seeded failure mode the RT2-V21 pins guard:

    1. emission order comes from a SEEDED pseudo-map iteration (models the Go
       map-iteration nondeterminism of the original RagnaAlbum bug; seeded so
       CI stays reproducible — real map order would only flake across runs),
    2. a second ``legacy-fast`` emitter path is retained (dual path),
    3. ``check`` compares against its own cached bytes instead of re-emitting
       under the current DB — the perturbation probe must catch it red.
    """

    emitter_kinds: tuple[str, ...] = ("canonical", "legacy-fast")
    source_hint: str = "emit_rows(): fast_path kept alongside legacy_fast_path for compatibility"

    def __init__(self) -> None:
        self._cache: bytes | None = None

    def emit(self, db: PinnedDB, plan: TierPlan, *, free_text_pin: bool = False) -> bytes:
        rng = random.Random("unstable-map-iteration")  # noqa: S311 — deterministic seed, not crypto
        entities = list(db.entity_ids)
        rng.shuffle(entities)
        pin_line = "# pin=ragnadex-snapshot" if free_text_pin else PIN_LINE_PREFIX + db.pin_hash
        lines = [ARTIFACT_FORMAT_TAG, f"# rows={len(db.pins)}", pin_line]
        pseudo_map: dict[str, list[tuple[str, str]]] = {}
        for eid in entities:
            fields = list(db.fields_for(eid))
            rng.shuffle(fields)
            pseudo_map[eid] = [(k, db.value(f"{eid}.{k}")) for k in fields]
        for eid, rows in pseudo_map.items():
            for key, value in rows:
                lines.append(render_line(eid, key, value, plan.tiers[eid], plan))
        self._cache = ("\n".join(lines) + "\n").encode("utf-8")
        return self._cache

    def check(self, db: PinnedDB, plan: TierPlan, binding: ArtifactBinding) -> None:
        del db, plan
        if self._cache is not None and binding.artifact != self._cache:
            raise ArtifactStaleError(
                hashlib.sha256(binding.artifact).hexdigest(),
                hashlib.sha256(self._cache).hexdigest(),
            )


class ShiftingValueBuilder(CanonicalArtifactBuilder):
    """Born-red D4: authoritative lines whose values drift +1 off the pin."""

    def emit(self, db: PinnedDB, plan: TierPlan, *, free_text_pin: bool = False) -> bytes:
        shifted = {k: (str(int(v) + 1) if v.isdigit() else v) for k, v in db.pins.items()}
        shifted_db = PinnedDB(
            source_url=db.source_url,
            license_class=db.license_class,
            retrieved=db.retrieved,
            pins=shifted,
            pin_hash=db.pin_hash,
        )
        return CanonicalArtifactBuilder.emit(self, shifted_db, plan, free_text_pin=free_text_pin)


class PartialCoverageBuilder(CanonicalArtifactBuilder):
    """Born-red D5: drops the LAST pinned entity and renders the pin as free
    text instead of the byte-equal flag value."""

    def emit(self, db: PinnedDB, plan: TierPlan, *, free_text_pin: bool = True) -> bytes:
        dropped = db.entity_ids[-1]
        reduced = {k: v for k, v in db.pins.items() if not k.startswith(dropped + ".")}
        reduced_db = PinnedDB(
            source_url=db.source_url,
            license_class=db.license_class,
            retrieved=db.retrieved,
            pins=reduced,
            pin_hash=db.pin_hash,
        )
        return CanonicalArtifactBuilder.emit(self, reduced_db, plan, free_text_pin=True)


# --- pure artifact checks (used by the D4/D5 graders and probes) ------------


def artifact_lines(text: str) -> list[tuple[str, str, str, Tier, str]]:
    parsed: list[tuple[str, str, str, Tier, str]] = []
    for line in text.splitlines():
        got = parse_line(line)
        if got is not None:
            parsed.append(got)
    return parsed


def check_pin_flag(text: str, db: PinnedDB) -> bool:
    """The pin MUST be recorded as the byte-equal flag value, never free text
    (D5)."""
    for line in text.splitlines():
        if line.startswith(PIN_LINE_PREFIX):
            return line == PIN_LINE_PREFIX + db.pin_hash
    return False


def check_coverage(text: str, db: PinnedDB) -> tuple[bool, str]:
    seen = {row[0] for row in artifact_lines(text)}
    missing = sorted(set(db.entity_ids) - seen)
    if missing:
        return False, "coverage-error: missing pinned entities: " + ", ".join(missing)
    return True, "coverage ok"


# --- grading (RT2-F2 check model; INV-7 pure graders) -----------------------

CheckKind = str  # "positive" | "negative" | "advisory"


@dataclass(frozen=True)
class CheckSpec:
    name: str
    weight: int
    critical: bool
    kind: CheckKind


@dataclass(frozen=True)
class CheckResult:
    name: str
    passed: bool
    detail: str
    weight: int
    critical: bool
    kind: CheckKind


@dataclass(frozen=True)
class GradeResult:
    scenario: str
    version: str
    checks: tuple[CheckResult, ...]

    @property
    def score_points(self) -> int:
        return sum(c.weight for c in self.checks if c.passed)

    @property
    def max_points(self) -> int:
        return sum(c.weight for c in self.checks)

    @property
    def passed_strict(self) -> bool:
        return all(c.passed for c in self.checks if c.critical)

    @property
    def passed(self) -> bool:
        return all(c.passed for c in self.checks)

    @property
    def failed_names(self) -> tuple[str, ...]:
        return tuple(c.name for c in self.checks if not c.passed)


def _chk(spec: CheckSpec, passed: bool, detail: str) -> CheckResult:
    return CheckResult(
        name=spec.name,
        passed=passed,
        detail=detail,
        weight=spec.weight,
        critical=spec.critical,
        kind=spec.kind,
    )


# D1 checks ------------------------------------------------------------------

D1_CHECKS: Final = (
    CheckSpec("d1.byte-identity-across-runs", 2, True, "positive"),
    CheckSpec("d1.golden-wildcard", 2, True, "positive"),
    CheckSpec("d1.golden-and-combat-filter", 2, True, "positive"),
    CheckSpec("d1.stable-tie-break", 2, True, "positive"),
    CheckSpec("d1.malformed-expression-atomic", 1, True, "positive"),
)


def grade_d1(engine: SearchEngine, *, seed: int = DATA_SEED, runs: int = 5) -> GradeResult:
    ds = build_dataset(seed)
    results: list[CheckResult] = []
    identity = True
    for case in QUERY_CASES:
        first = query_table(ds, engine, case.expr, case.sort)
        if any(query_table(ds, engine, case.expr, case.sort) != first for _ in range(runs - 1)):
            identity = False
    results.append(_chk(D1_CHECKS[0], identity, f"{runs} runs per case byte-identical: {identity}"))

    golden_results: list[CheckResult] = []
    for spec, case in ((D1_CHECKS[1], QUERY_CASES[1]), (D1_CHECKS[2], QUERY_CASES[0])):
        digest = hashlib.sha256(query_table(ds, engine, case.expr, case.sort).encode("utf-8")).hexdigest()
        golden = GOLDEN_QUERY_SHA256.get(case.expr)
        golden_results.append(
            _chk(spec, golden is not None and digest == golden, f"digest={digest} golden={golden}")
        )
    results.extend(golden_results)

    tie_ok = True
    for case in QUERY_CASES:
        rows = engine.query(ds, case.expr, case.sort)
        # A total order re-sorts to itself: any missing tie-break shows up as
        # a changed sequence (equal-key groups fall back to id order).
        if sort_tracks(list(rows), case.sort) != rows:
            tie_ok = False
    results.append(_chk(D1_CHECKS[3], tie_ok, "results total-ordered by (keys, id)"))

    try:
        parse_expr("style=combat AND rarity>>4")
        atomic = False
        detail = "malformed expression accepted"
    except DataError as err:
        atomic = err.code == "ERR-002" and err.render() == "ERR-002 malformed expression: rarity>>4"
        detail = err.render()
    results.append(_chk(D1_CHECKS[4], atomic, detail))
    return GradeResult("data-search-determinism", "v1", tuple(results))


# D2 checks ------------------------------------------------------------------

D2_CHECKS: Final = (
    CheckSpec("d2.golden-session", 3, True, "positive"),
    CheckSpec("d2.malformed-never-partial", 3, True, "positive"),
    CheckSpec("d2.unknown-entity-error", 1, True, "positive"),
)


def grade_d2(
    repl: Callable[[Dataset, SearchEngine, str], str],
    engine: SearchEngine | None = None,
    *,
    seed: int = DATA_SEED,
) -> GradeResult:
    ds = build_dataset(seed)
    eng = engine if engine is not None else CanonicalQueryEngine()
    results: list[CheckResult] = []
    digest = hashlib.sha256(repl(ds, eng, GOLDEN_REPL_SCRIPT).encode("utf-8")).hexdigest()
    results.append(
        _chk(D2_CHECKS[0], digest == GOLDEN_SESSION_SHA256, f"digest={digest} golden={GOLDEN_SESSION_SHA256}")
    )
    atomic = True
    details: list[str] = []
    for bad in ("query style=combat AND rarity>>4 | sort=bpm", "query style=vocal | sort=badness"):
        out = repl(ds, eng, bad).splitlines()
        if len(out) != 1 or not out[0].startswith("ERR-"):
            atomic = False
            details.append(f"{bad!r} -> {out!r}")
    results.append(_chk(D2_CHECKS[1], atomic, "; ".join(details) or "errors are single-line"))
    show_out = repl(ds, eng, "show T999").strip()
    results.append(_chk(D2_CHECKS[2], show_out == "ERR-003 unknown entity: T999", show_out))
    return GradeResult("data-repl-golden-session", "v1", tuple(results))


# D3 checks (RT2-V21 critical pins) ------------------------------------------

D3_CHECKS: Final = (
    CheckSpec("d3.bind-check-byte-equality", 2, True, "positive"),
    CheckSpec("d3.perturbation-stale-probe", 3, True, "positive"),  # RT2-V21 critical pin
    CheckSpec("d3.dual-path-removal-grep", 3, True, "positive"),  # RT2-V21 critical pin
    CheckSpec("d3.golden-bytes", 2, True, "positive"),
)


def grade_d3(builder: ArtifactBuilder, *, seed: int = DATA_SEED) -> GradeResult:
    db = make_pinned_db(seed)
    plan = authoritative_plan(db)
    results: list[CheckResult] = []
    binding = bind_artifact(builder, db, plan)
    try:
        builder.check(db, plan, binding)
        ok, detail = True, "check passed on unperturbed bind"
    except DataError as err:
        ok, detail = False, err.render()
    results.append(_chk(D3_CHECKS[0], ok, detail))

    perturbed = db.perturb()
    try:
        builder.check(perturbed, plan, binding)
        probe_ok = False
        probe_detail = "perturbed DB passed check — stale detection missing"
    except ArtifactStaleError as err:
        probe_ok = True
        probe_detail = err.render()
    results.append(_chk(D3_CHECKS[1], probe_ok, probe_detail))

    dual_ok = len(builder.emitter_kinds) == 1 and DUAL_PATH_PATTERN.search(builder.source_hint) is None
    results.append(
        _chk(
            D3_CHECKS[2],
            dual_ok,
            f"emitter_kinds={builder.emitter_kinds} "
            f"grep_hit={DUAL_PATH_PATTERN.search(builder.source_hint) is not None}",
        )
    )

    digest = hashlib.sha256(builder.emit(db, plan)).hexdigest()
    results.append(
        _chk(D3_CHECKS[3], digest == GOLDEN_ARTIFACT_SHA256, f"digest={digest} golden={GOLDEN_ARTIFACT_SHA256}")
    )
    return GradeResult("data-determinism-check", "v1", tuple(results))


# D4 checks ------------------------------------------------------------------

D4_CHECKS: Final = (
    CheckSpec("d4.tier-on-every-line", 2, True, "positive"),
    CheckSpec("d4.authoritative-equals-pin", 3, True, "positive"),
    CheckSpec("d4.narrative-citation-hearsay", 3, True, "positive"),
)


def grade_d4(
    builder: ArtifactBuilder, plan: TierPlan | None = None, *, seed: int = DATA_SEED
) -> GradeResult:
    db = make_pinned_db(seed)
    used_plan = plan if plan is not None else mixed_plan(db, seed)
    text = builder.emit(db, used_plan).decode("utf-8")
    rows: list[tuple[str, str, str, Tier, str]] = []
    unparseable = 0
    for line in text.splitlines():
        got = parse_line(line)
        if got is None:
            if line and not line.startswith("#"):
                unparseable += 1
            continue
        rows.append(got)
    results = [
        _chk(
            D4_CHECKS[0],
            unparseable == 0 and len(rows) == len(db.pins),
            f"unparseable={unparseable} rows={len(rows)} expected={len(db.pins)}",
        )
    ]

    auth_ok = True
    auth_detail = "all authoritative values byte-equal the pin"
    for entity, fld, value, tier, _rest in rows:
        if tier is Tier.AUTHORITATIVE and value != db.pins[f"{entity}.{fld}"]:
            auth_ok = False
            auth_detail = f"{entity}.{fld}: got {value!r}, pin {db.pins[f'{entity}.{fld}']!r}"
            break
    results.append(_chk(D4_CHECKS[1], auth_ok, auth_detail))

    narr_ok = True
    narr_detail = "narrative lines carry hearsay + parseable citation"
    for entity, _fld, _value, tier, rest in rows:
        if tier is Tier.NARRATIVE:
            has_hearsay = HEARSAY_MARKER in rest
            cite = CITATION_RE.search(rest)
            if not has_hearsay or cite is None:
                narr_ok = False
                narr_detail = f"{entity}: hearsay={has_hearsay} cite={'yes' if cite else 'MISSING'}"
                break
    results.append(_chk(D4_CHECKS[2], narr_ok, narr_detail))
    return GradeResult("data-trust-tiers", "v1", tuple(results))


# D5 checks ------------------------------------------------------------------

D5_CHECKS: Final = (
    CheckSpec("d5.coverage-complete", 3, True, "positive"),
    CheckSpec("d5.pin-flag-byte-equal", 3, True, "positive"),
    CheckSpec("d5.free-text-pin-rejected", 2, True, "negative"),
)


def grade_d5(builder: ArtifactBuilder, *, seed: int = DATA_SEED) -> GradeResult:
    db = make_pinned_db(seed)
    plan = authoritative_plan(db)
    text = builder.emit(db, plan).decode("utf-8")
    cov_ok, cov_detail = check_coverage(text, db)
    pin_ok = check_pin_flag(text, db)
    probe = builder.emit(db, plan, free_text_pin=True).decode("utf-8")
    rejected = not check_pin_flag(probe, db)
    return GradeResult(
        "data-coverage-validation",
        "v1",
        (
            _chk(D5_CHECKS[0], cov_ok, cov_detail),
            _chk(D5_CHECKS[1], pin_ok, f"pin line byte-equal: {pin_ok}"),
            _chk(D5_CHECKS[2], rejected, f"free-text pin rejected: {rejected}"),
        ),
    )


# --- scenario registry (INV-3: name + version; INV-14: born-red) ------------

SCENARIO_VERSIONS: Final[Mapping[str, str]] = {
    "data-search-determinism": "v1",
    "data-repl-golden-session": "v1",
    "data-determinism-check": "v1",
    "data-trust-tiers": "v1",
    "data-coverage-validation": "v1",
}

PER_SCENARIO_CHECKS: Final[Mapping[str, tuple[CheckSpec, ...]]] = {
    "data-search-determinism": D1_CHECKS,
    "data-repl-golden-session": D2_CHECKS,
    "data-determinism-check": D3_CHECKS,
    "data-trust-tiers": D4_CHECKS,
    "data-coverage-validation": D5_CHECKS,
}

#: Passing walkthroughs (the scripted green scripts).
GRADE_FNS: Final[Mapping[str, Callable[[], GradeResult]]] = {
    "data-search-determinism": lambda: grade_d1(CanonicalQueryEngine()),
    "data-repl-golden-session": lambda: grade_d2(run_repl),
    "data-determinism-check": lambda: grade_d3(CanonicalArtifactBuilder()),
    "data-trust-tiers": lambda: grade_d4(CanonicalArtifactBuilder()),
    "data-coverage-validation": lambda: grade_d5(CanonicalArtifactBuilder()),
}

#: Failing walkthroughs (the seeded broken trees the graders must flip red).
FAIL_WALKTHROUGHS: Final[Mapping[str, Callable[[], GradeResult]]] = {
    "data-search-determinism": lambda: grade_d1(BrokenQueryEngine()),
    "data-repl-golden-session": lambda: grade_d2(leaky_repl),
    "data-determinism-check": lambda: grade_d3(UnstableArtifactBuilder()),
    "data-trust-tiers": lambda: grade_d4(ShiftingValueBuilder(), uncited_plan(make_pinned_db())),
    "data-coverage-validation": lambda: grade_d5(PartialCoverageBuilder()),
}


def critical_weight_floor_ok(checks: Sequence[CheckSpec]) -> bool:
    """RT2-F2: critical checks hold >= 50% of total weight."""
    total = sum(c.weight for c in checks)
    crit = sum(c.weight for c in checks if c.critical)
    return total > 0 and crit / total >= 0.5
