"""U-value convention and TABULA slot mapping for the TABULA DE elements.

The U-value of a TEASER type element is evaluated as

    U = 1 / (R_s + sum(d_i / lambda_i))

with the combined surface resistance R_s documented in the TABULA DE
archetype classes (teaser.logic.archetypebuildings.tabula.de):

=====================================================  ==========
Element                                                R_s m2K/W
=====================================================  ==========
Walls, windows, doors, flat roofs                      0.17
Pitched roofs and ceilings to unheated attics          0.21
Floors to unheated cellars                             0.34
Floors on soil                                         0.17
Floors on soil, construction also used above a cellar  0.34
=====================================================  ==========

TEASER's simulation surface coefficients are not used here. For elements
adjacent to unheated spaces, the TABULA U-value u_actual already contains
TABULA's additional resistance R_add; it is used unchanged as target.

TEASER elements are matched to TABULA element slots by area: every archetype
is generated with net_leased_area equal to the TABULA reference area and each
TEASER element group (element type, variant _1/_2) is assigned to the TABULA
slot of the same kind with the closest area.
"""

import glob
import json
import os
from typing import Optional, TYPE_CHECKING

if TYPE_CHECKING:
    from teaser.data.dataclass import DataClass

#: Directory of this script folder (scripts/tabula_de_calibration)
HERE = os.path.dirname(os.path.abspath(__file__))
#: Calibration inputs: TABULA snapshot, construction assumptions, baseline
DATA = os.path.join(HERE, "data")
#: Calibration report (md, csv)
REPORT_DIR = os.path.join(HERE, "report")
#: TEASER input data of this repository, target of the calibrated JSONs
INPUTDATA = os.path.join(
    os.path.dirname(os.path.dirname(HERE)), "teaser", "data", "input", "inputdata"
)

STATES = {
    "tabula_de_standard": "001",
    "tabula_de_retrofit": "002",
    "tabula_de_adv_retrofit": "003",
}

# TABULA DE construction year classes (shared by all building types)
CLASS_YEARS = {
    "01": (0, 1859),
    "02": (1860, 1918),
    "03": (1919, 1948),
    "04": (1949, 1957),
    "05": (1958, 1968),
    "06": (1969, 1978),
    "07": (1979, 1983),
    "08": (1984, 1994),
    "09": (1995, 2001),
    "10": (2002, 2009),
    "11": (2010, 2015),
    "12": (2016, 2100),
}

GEOMETRY = {
    "SFH": "tabula_de_single_family_house",
    "TH": "tabula_de_terraced_house",
    "MFH": "tabula_de_multi_family_house",
    "AB": "tabula_de_apartment_block",
}

ELEMENT_SLOTS = {
    "OuterWall": ["wall_1", "wall_2", "wall_3"],
    "Rooftop": ["roof_1", "roof_2"],
    "GroundFloor": ["floor_1", "floor_2"],
    "Window": ["window_1", "window_2"],
    "Door": ["door_1"],
}

ZONE_ATTRIBUTE = {
    "OuterWall": "outer_walls",
    "Rooftop": "rooftops",
    "GroundFloor": "ground_floors",
    "Window": "windows",
    "Door": "doors",
}

AREA_WARN = 0.03


def latest_snapshot_path():
    """Return the path of the newest TABULA_DE_reference_*.json."""
    paths = sorted(glob.glob(os.path.join(DATA, "TABULA_DE_reference_*.json")))
    if not paths:
        raise FileNotFoundError(f"No TABULA_DE_reference_*.json in {DATA}")
    return paths[-1]


def load_snapshot(path=None):
    with open(path or latest_snapshot_path(), encoding="utf-8") as file:
        return json.load(file)


def cellar_floor_codes(snapshot):
    """Floor construction codes that TABULA DE uses above an unheated cellar."""
    return {
        element["code"]
        for variants in snapshot["buildings"].values()
        for data in variants.values()
        for slot, element in data["elements"].items()
        if slot.startswith("floor_")
        and element.get("code_constructionborder") == "Cellar"
        and element.get("code")
    }


def surface_resistance(element_type, slot_data, rooftype, cellar_codes=()):
    """Combined surface resistance R_s (see module docstring).

    TABULA assigns one construction U-value per construction code,
    independent of the boundary (e.g. DE.Floor.ReEx.06.01: cellar U 0.769 =
    1/(1.0 + R_add 0.3), soil U 1.0 = 1/1.0). A floor construction that
    TABULA also uses above a cellar therefore gets the cellar R_s on soil as
    well, so that one code yields one layer set.
    """
    if element_type == "Rooftop":
        # A ceiling to an unheated attic is identified by its construction
        # code, not by the roof type of the building (TABULA tags e.g. AB.04
        # "FR" although roof_2 is DE.Ceiling.ReEx.04.02 to an unheated space)
        if (slot_data.get("code") or "").startswith("DE.Ceiling."):
            return 0.21
        return 0.17 if rooftype == "FR" else 0.21
    if element_type == "GroundFloor":
        if (
            slot_data.get("code_constructionborder") == "Cellar"
            or slot_data.get("code") in cellar_codes
        ):
            return 0.34
        return 0.17
    return 0.17


def layer_resistance(layers, materials):
    """Sum of d/lambda over the layers of a catalogue entry.

    layers : dict as stored in TypeElements_TABULA_DE.json ("layer")
    materials : dict material_id -> material record (MaterialTemplates)
    """
    return sum(
        layer["thickness"]
        / materials[layer["material"]["material_id"]]["thermal_conduc"]
        for layer in layers.values()
    )


def u_value(layers, materials, r_s):
    return 1.0 / (r_s + layer_resistance(layers, materials))


def catalogue_path():
    return os.path.join(INPUTDATA, "TypeElements_TABULA_DE.json")


def materials_path():
    return os.path.join(INPUTDATA, "MaterialTemplates.json")


def load_json(path):
    with open(path, encoding="utf-8") as file:
        return json.load(file)


def lookup_key(catalogue, element_type, year, construction_data):
    """Return the catalogue key TEASER loads (see load_type_element)."""
    for key, element in catalogue.items():
        if (
            element["building_age_group"][0] <= year <= element["building_age_group"][1]
            and element["construction_data"] == construction_data
            and key.startswith(element_type)
        ):
            return key
    return None


def archetype_areas(
    bldg_type: str,
    tabula_class: str,
    state: str,
    net_leased_area: float,
    area_data: Optional["DataClass"] = None,
) -> dict:
    """Element areas of one generated TABULA DE archetype.

    Returns dict (element_type, variant) -> area, with variant "1" or "2"
    (suffix of construction_data). Areas depend only on the archetype's area
    factors, not on the constructions.
    """
    import logging

    from teaser.data.dataclass import DataClass
    from teaser.data.utilities import ConstructionData, GeometryData, geometries
    from teaser.project import Project

    logger = logging.getLogger()
    level = logger.level
    logger.setLevel(logging.ERROR)
    try:
        prj = Project()
        construction_data = ConstructionData(state)
        prj.data = DataClass(construction_data) if area_data is None else area_data
        archetype = geometries[GeometryData(GEOMETRY[bldg_type])](
            prj,
            construction_data=construction_data,
            name="calib",
            year_of_construction=class_year(tabula_class),
            number_of_floors=2,
            height_of_floors=3.0,
            net_leased_area=net_leased_area,
        )
        archetype.generate_archetype()
    finally:
        logger.setLevel(level)
    zone = prj.buildings[-1].thermal_zones[0]
    areas = {}
    for element_type, attribute in ZONE_ATTRIBUTE.items():
        for element in getattr(zone, attribute):
            variant = element.construction_data.split("_")[-2]
            areas[(element_type, variant)] = (
                areas.get((element_type, variant), 0.0) + element.area
            )
    return areas


def class_year(tabula_class):
    """Representative year of construction of a TABULA class (its last
    year; 2020 for the open-ended class 12)."""
    year = CLASS_YEARS[tabula_class][1]
    return 2020 if year == 2100 else year


def build_mapping(
    snapshot: Optional[dict] = None,
    catalogue: Optional[dict] = None,
    *,
    area_data: Optional["DataClass"] = None,
) -> list:
    """Map each archetype element group to its TABULA slot by area.

    Every archetype is generated with net_leased_area = TABULA reference
    area. Each TEASER element group (element type, variant _1/_2) is
    assigned to the TABULA slot of the same kind with the closest area.
    Pass area_data to instantiate archetypes with a specific data binding
    instead of the installed catalogue and materials.

    Returns a list of dicts with keys: bldg_type, tabula_class, state,
    variant_tabula, element_type, variant, key, area_teaser, slot,
    area_tabula, area_deviation, u_target, r_s, rooftype, slot_data,
    slot_data_existing.
    """
    snapshot = snapshot or load_snapshot()
    catalogue = catalogue if catalogue is not None else load_json(catalogue_path())
    cellar_codes = cellar_floor_codes(snapshot)
    rows = []
    for name, variants in sorted(snapshot["buildings"].items()):
        bldg_type, tabula_class = name.split(".")
        ref = variants["001"]
        areas = None
        for state, tabula_variant in STATES.items():
            data = variants[tabula_variant]
            if areas is None:
                # area factors are identical for all states
                areas = archetype_areas(
                    bldg_type, tabula_class, state, ref["a_c_ref"], area_data
                )
            for (element_type, variant), area in sorted(areas.items()):
                candidates = [
                    (abs(data["elements"][slot]["a"] - area), slot)
                    for slot in ELEMENT_SLOTS[element_type]
                    if (data["elements"][slot].get("a") or 0.0) > 0.0
                ]
                if not candidates:
                    raise ValueError(
                        f"No TABULA slot for {name} {element_type} {variant}"
                    )
                _, slot = min(candidates)
                slot_data = data["elements"][slot]
                construction_data = f"{state}_{variant}_{bldg_type}"
                rows.append(
                    {
                        "bldg_type": bldg_type,
                        "tabula_class": tabula_class,
                        "state": state,
                        "variant_tabula": tabula_variant,
                        "element_type": element_type,
                        "variant": variant,
                        "key": lookup_key(
                            catalogue,
                            element_type,
                            class_year(tabula_class),
                            construction_data,
                        ),
                        "area_teaser": area,
                        "slot": slot,
                        "area_tabula": slot_data["a"],
                        "area_deviation": area / slot_data["a"] - 1.0,
                        "u_target": slot_data["u_actual"],
                        "rooftype": ref.get("code_rooftype"),
                        "r_s": surface_resistance(
                            element_type,
                            slot_data,
                            ref.get("code_rooftype"),
                            cellar_codes,
                        ),
                        "slot_data": slot_data,
                        "slot_data_existing": ref["elements"][slot],
                    }
                )
    return rows


def age_group_overlaps(catalogue):
    """Overlapping age groups per (element type, construction_data)."""
    import collections

    groups = collections.defaultdict(list)
    for key, entry in catalogue.items():
        if entry["construction_data"].startswith("tabula_de_"):
            groups[(key.split("_")[0], entry["construction_data"])].append(
                (tuple(entry["building_age_group"]), key)
            )
    problems = []
    for _, ranges in sorted(groups.items()):
        ranges.sort()
        for ((a0, a1), key_a), ((b0, b1), key_b) in zip(ranges, ranges[1:]):  # noqa: RUF007 -- supports Python < 3.10
            if b0 <= a1:
                problems.append(f"overlap: {key_a} / {key_b}")
    return problems


def age_group_gaps(catalogue, mapping_rows):
    """Years of a TABULA class not covered by the catalogue.

    Checks every (building type, class, state, element type, variant) that an
    archetype uses: the age groups of the matching entries must cover the
    whole class (class 12 up to 2100).
    """
    problems = []
    seen = set()
    for row in mapping_rows:
        construction_data = "{}_{}_{}".format(
            row["state"], row["variant"], row["bldg_type"]
        )
        key = (row["element_type"], construction_data, row["tabula_class"])
        if key in seen:
            continue
        seen.add(key)
        c0, c1 = CLASS_YEARS[row["tabula_class"]]
        ranges = sorted(
            tuple(entry["building_age_group"])
            for k, entry in catalogue.items()
            if entry["construction_data"] == construction_data
            and k.startswith(row["element_type"])
            and entry["building_age_group"][1] >= c0
            and entry["building_age_group"][0] <= c1
        )
        covered = c0 - 1
        for a0, a1 in ranges:
            if a0 > covered + 1:
                break
            covered = max(covered, a1)
        if covered < c1:
            problems.append(
                "gap: {} {} class {} ({}-{}) covered up to {}".format(
                    row["element_type"],
                    construction_data,
                    row["tabula_class"],
                    c0,
                    c1,
                    covered,
                )
            )
    return problems
