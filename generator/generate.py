#!/usr/bin/env python3
"""Generate the offline holiday data bundle from python-holidays (MIT license).

The output is deterministic: the same library version, --base-year and --generated date always
produce byte-identical files. Run it with a pinned library version, for example:

    uv run --no-project --with holidays==0.110 python -I generator/generate.py \
        --base-year 2026 --generated 2026-12-06 --out data

Layout of the output directory:

    index.json        schema, data version, generation date, source and one entry per calendar
                      ("y" lists the years that really have data; the library may end earlier)
    <CODE>.json       holidays of a country, e.g. CZ.json
    <CODE>-<REGION>.json  holidays of a region, e.g. US-CA.json

Each calendar file is {"h": [[date, name, nameEn, type, estimated], ...], "w": [workday, ...]}.
`nameEn` is "" when it equals `name`. `type` is "p" (public), "b" (bank) or "o" (other).
`estimated` is 1 for dates that follow a lunar/Islamic calendar and are not confirmed yet.
`w` lists weekend days that are normal working days. python-holidays does not know them, so
they come from the hand-maintained generator/extra_workdays.json (see the README).
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import sys
from pathlib import Path

import holidays

SCHEMA = 1

# Countries named in docs/SPEC.md: CZ, SK, EU + EEA, UK, CH, USA, Canada, Australia, NZ, JP, KR,
# CN, TW, HK, SG, IN, PH, VN, TH, MY, ID.
EU_EEA = (
    "AT BE BG HR CY CZ DK EE FI FR DE GR HU IE IT LV LT LU MT NL PL PT RO SK SI ES SE "
    "IS LI NO"
).split()
COUNTRIES = sorted(
    set(EU_EEA)
    | {"GB", "CH", "US", "CA", "AU", "NZ", "JP", "KR", "CN", "TW", "HK", "SG", "IN", "PH", "VN", "TH", "MY", "ID"}
)

# Countries that get one calendar per region on top of the country-wide one.
REGIONAL = {"US", "CA", "AU", "GB", "DE"}
# US territories are not states; skip them.
US_TERRITORIES = {"AS", "GU", "MP", "PR", "UM", "VI"}
# The library also lists sub-state areas (e.g. Australian cities); keep the real first-level regions.
ALLOWED_REGIONS = {
    "AU": {"ACT", "NSW", "NT", "QLD", "SA", "TAS", "VIC", "WA"},
    "GB": {"ENG", "NIR", "SCT", "WLS"},
    "DE": set("BB BE BW BY HB HE HH MV NI NW RP SH SL SN ST TH".split()),
}

TYPE_BY_CATEGORY = {"public": "p", "bank": "b", "optional": "o"}
ESTIMATED = re.compile(r"\s*\(estimated\)", re.IGNORECASE)


def regions_of(country: str) -> list[str | None]:
    """Region codes to generate for `country` (always including the country-wide calendar)."""
    result: list[str | None] = [None]
    if country in REGIONAL:
        subdivisions = sorted(holidays.country_holidays(country).subdivisions)
        allowed = ALLOWED_REGIONS.get(country)
        result += [
            s
            for s in subdivisions
            if not (country == "US" and s in US_TERRITORIES) and (allowed is None or s in allowed)
        ]
    return result


def lookup(country: str, region: str | None, years: list[int], category: str, language: str | None):
    """Holidays of one category, or None if the library does not support it for this country."""
    kwargs: dict = {"years": years}
    if region:
        kwargs["subdiv"] = region
    if language:
        kwargs["language"] = language
    base = holidays.country_holidays(country, **kwargs)
    if category not in base.supported_categories:
        return None
    if category == "public":
        return base
    return holidays.country_holidays(country, categories=(category,), **kwargs)


def entries(country: str, region: str | None, years: list[int]) -> list[list]:
    seen: set[tuple[str, str]] = set()
    rows: list[list] = []
    for category, type_char in TYPE_BY_CATEGORY.items():
        local = lookup(country, region, years, category, None)
        if local is None:
            continue
        english = lookup(country, region, years, category, "en_US") or local
        for day in sorted(local):
            local_names = local.get_list(day)
            english_names = english.get_list(day)
            for index, name in enumerate(local_names):
                name_en = english_names[index] if index < len(english_names) else english_names[-1]
                estimated = bool(ESTIMATED.search(name_en) or ESTIMATED.search(name))
                name = ESTIMATED.sub("", name).strip()
                name_en = ESTIMATED.sub("", name_en).strip()
                key = (day.isoformat(), name)
                if key in seen:
                    continue  # the same holiday listed in an earlier category wins
                seen.add(key)
                rows.append([day.isoformat(), name, "" if name_en == name else name_en, type_char, int(estimated)])
    rows.sort(key=lambda r: (r[0], r[3], r[1]))
    return rows


def load_extra_workdays(path: Path) -> dict[str, list[str]]:
    if not path.is_file():
        return {}
    data = json.loads(path.read_text(encoding="utf-8"))
    return {key: sorted(set(value)) for key, value in data.items() if not key.startswith("_")}


def file_name(country: str, region: str | None) -> str:
    return f"{country}-{region}.json" if region else f"{country}.json"


def dump(value) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--base-year", type=int, required=True, help="current year; data covers base-1 .. base+10")
    parser.add_argument("--generated", required=True, help="generation date, yyyy-mm-dd (kept explicit for determinism)")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--extra-workdays", type=Path, default=Path(__file__).with_name("extra_workdays.json"))
    args = parser.parse_args()

    years = list(range(args.base_year - 1, args.base_year + 11))
    extra = load_extra_workdays(args.extra_workdays)

    if args.out.exists():
        shutil.rmtree(args.out)
    args.out.mkdir(parents=True)

    index = []
    for country in COUNTRIES:
        for region in regions_of(country):
            rows = entries(country, region, years)
            workdays = extra.get(f"{country}-{region}" if region else country, [])
            (args.out / file_name(country, region)).write_text(dump({"h": rows, "w": workdays}), encoding="utf-8")
            # Cover only years the library really returned data for (some countries end earlier).
            covered = sorted({int(row[0][:4]) for row in rows})
            entry = {"c": country, "y": covered}
            if region:
                entry["r"] = region
            index.append(entry)
            if covered != years:
                missing = sorted(set(years) - set(covered))
                print(f"warning: {country} {region or ''} has no data for {missing}", file=sys.stderr)

    index.sort(key=lambda e: (e["c"], e.get("r", "")))
    version = f"{holidays.__version__}-{args.base_year}"
    document = {
        "schema": SCHEMA,
        "version": version,
        "generated": args.generated,
        "source": f"python-holidays {holidays.__version__} (MIT)",
        "calendars": index,
    }
    (args.out / "index.json").write_text(dump(document), encoding="utf-8")
    print(f"wrote {len(index)} calendars, version {version}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
