"""Download the German TABULA reference data from the TABULA WebTool.

One request per building variant::

    https://webtool.building-typology.eu/data/adv/building/detail/
        DE.N.<TYPE>.<CLASS>.Gen.ReEx.001/bv/<VARIANT>/dc/1

with TYPE in (SFH, TH, MFH, AB), CLASS in 01 ... 12 and VARIANT in
001 (existing state), 002 (standard refurbishment) and 003 (advanced
refurbishment). Classes that do not exist for a type are skipped and logged.

The server declares ``charset=ISO-8859-1``; the body is decoded accordingly.
Only the fields listed in ``FIELDS_GLOBAL`` and ``FIELDS_SLOT`` are kept.

Usage::

    python -m teaser.data.input.tabula_de_calibration.fetch_tabula_de

The snapshot is written to
``teaser/data/input/inputdata/TABULA_DE_reference_<YYYY-MM-DD>.json``.
The calibration itself (calibrate_tabula_de.py) works offline from this
snapshot.
"""

import datetime
import json
import logging
import os
import re
import time
import urllib.error
import urllib.request

URL_PATTERN = (
    "https://webtool.building-typology.eu/data/adv/building/detail/"
    "DE.N.{type}.{cls}.Gen.ReEx.001/bv/{variant}/dc/1"
)
SOURCE_NOTE = (
    "Source: TABULA/EPISCOPE WebTool (IEE projects TABULA and EPISCOPE), "
    "https://webtool.building-typology.eu"
)
TYPES = ["SFH", "TH", "MFH", "AB"]
CLASSES = [f"{i:02d}" for i in range(1, 13)]
VARIANTS = ["001", "002", "003"]
SLOTS = [
    "roof_1",
    "roof_2",
    "wall_1",
    "wall_2",
    "wall_3",
    "floor_1",
    "floor_2",
    "window_1",
    "window_2",
    "door_1",
]
FIELDS_GLOBAL = [
    "code_buildingvariant",
    "a_c_ref",
    "code_rooftype",
    "delta_u_thermalbridging",
]
FIELDS_SLOT = [
    "a_{slot}",
    "u_actual_{slot}",
    "b_transmission_{slot}",
    "code_constructionborder_{slot}",
    "code_{slot}",
    "d_insulation_{slot}",
    "code_measure_{slot}",
    "code_measuretype_{slot}",
    "r_before_{slot}",
    "r_measure_{slot}",
    "r_add_unheatedspace_{slot}",
]
# The WebTool spells some b-factor fields "b_tranmission_*"; they are stored
# under the correctly spelled name.
FIELD_ALIASES = {"b_tranmission_": "b_transmission_"}

logger = logging.getLogger(__name__)

INPUTDATA = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "inputdata"
)


def _decode(raw, content_type):
    match = re.search(r"charset=([\w-]+)", content_type or "", re.IGNORECASE)
    charset = match.group(1) if match else "ISO-8859-1"
    return raw.decode(charset)


def _to_number(value):
    """WebTool returns some numbers as strings ('2.4365...')."""
    if isinstance(value, str):
        try:
            return float(value)
        except ValueError:
            return value
    return value


def fetch_variant(bldg_type, cls, variant, timeout=60):
    """Return the var/val dict of one building variant or None (404)."""
    url = URL_PATTERN.format(type=bldg_type, cls=cls, variant=variant)
    request = urllib.request.Request(
        url, headers={"User-Agent": "teaser-tabula-de-calibration"}
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            text = _decode(response.read(), response.headers.get("Content-Type"))
    except urllib.error.HTTPError as err:
        if err.code == 404:
            return None
        raise
    try:
        data = json.loads(text)
    except json.JSONDecodeError as err:
        # A proxy/server error must not masquerade as an absent archetype
        # and silently remove buildings from the next reference snapshot.
        raise ValueError(f"Invalid JSON returned by TABULA: {url}") from err
    if not data.get("data"):
        return None
    raw = {}
    for entry in data["data"]:
        var = entry["var"]
        for wrong, right in FIELD_ALIASES.items():
            if var.startswith(wrong):
                var = right + var[len(wrong) :]
        raw[var] = entry["val"]
    # r_add_unheatedspace_* is spelled "roof1" instead of "roof_1"
    for var in list(raw):
        match = re.match(r"(r_add_unheatedspace_[a-z]+)(\d)$", var)
        if match:
            raw["{}_{}".format(*match.groups())] = raw.pop(var)
    record = {}
    for field in FIELDS_GLOBAL:
        if field in raw:
            record[field] = _to_number(raw[field])
    elements = {}
    for slot in SLOTS:
        element = {}
        for pattern in FIELDS_SLOT:
            field = pattern.format(slot=slot)
            if field in raw:
                element[pattern.replace("_{slot}", "")] = _to_number(raw[field])
        elements[slot] = element
    record["elements"] = elements
    return record


def fetch_all(pause=0.2):
    buildings = {}
    for bldg_type in TYPES:
        for cls in CLASSES:
            variants = {}
            for variant in VARIANTS:
                record = fetch_variant(bldg_type, cls, variant)
                time.sleep(pause)
                if record is None:
                    if variants:
                        raise ValueError(
                            f"Incomplete TABULA building {bldg_type}.{cls}: "
                            f"missing variant {variant}"
                        )
                    break
                variants[variant] = record
            if variants:
                buildings[f"{bldg_type}.{cls}"] = variants
                logger.info("%s.%s: %d variants", bldg_type, cls, len(variants))
            else:
                logger.info("%s.%s: not available", bldg_type, cls)
    if not buildings:
        raise ValueError("TABULA returned no buildings; refusing an empty snapshot")
    return buildings


def main(out_dir=INPUTDATA):
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    date = datetime.date.today().isoformat()
    buildings = fetch_all()
    snapshot = {
        "header": {
            "source": SOURCE_NOTE,
            "url_pattern": URL_PATTERN.format(
                type="<TYPE>", cls="<CLASS>", variant="<VARIANT>"
            ),
            "retrieval_date": date,
            "encoding_note": "Server declares charset ISO-8859-1.",
            "variants": {
                "001": "existing state",
                "002": "standard refurbishment",
                "003": "advanced refurbishment",
            },
            "fields_building": FIELDS_GLOBAL,
            "fields_per_slot": [f.replace("_{slot}", "") for f in FIELDS_SLOT],
            "slots": SLOTS,
            "note": "Fields not returned by the WebTool are omitted (e.g. "
            "d_insulation is not part of the expert building data). "
            "b_transmission is spelled b_tranmission for some slots in the "
            "WebTool and was renamed; r_add_unheatedspace (additional "
            "resistance of an adjacent unheated space, already contained in "
            "u_actual) is spelled e.g. r_add_unheatedspace_roof1 and was "
            "renamed to the slot naming.",
        },
        "buildings": buildings,
    }
    path = os.path.join(out_dir, f"TABULA_DE_reference_{date}.json")
    with open(path, "w", encoding="utf-8") as file:
        json.dump(snapshot, file, indent=1, ensure_ascii=False)
        file.write("\n")
    logger.info("Snapshot written to %s", path)
    return path


if __name__ == "__main__":
    main()
