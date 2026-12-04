"""Calibrate the German TABULA type elements against TABULA (issue #850).

Works offline from

- the TABULA snapshot ``data/TABULA_DE_reference_<date>.json``
  (see fetch_tabula_de.py),
- the pre-calibration catalogue and material library in ``data/baseline/``.

and writes, deterministically,

- the updated ``teaser/data/input/inputdata/TypeElements_TABULA_DE.json``,
- new material records in ``MaterialTemplates.json`` and
- the report ``report/TABULA_DE_calibration_report.{md,csv}``.

The baseline files are copied verbatim from BASELINE_COMMIT. Changes to
calibration assumptions belong in this module or the assumptions JSON.
When the output directory already contains a material library, regeneration
updates the calibration's generated records and explicit material corrections.
It preserves other records and rejects changes to shared materials used by
the calibrated catalogue that would invalidate the calibration.

Usage::

    python -m scripts.tabula_de_calibration.calibrate_tabula_de

Run it from the repository root, so that the TEASER of this repository is
imported.

Method (see the module ``ureference`` for the U-value convention and the
mapping of TEASER elements to TABULA element slots):

1. Fix layer structure and materials. Historical insulation and measure
   thicknesses follow TABULA. Modern (2010+) nominal thicknesses and WLS
   follow the building-specific brochure sheets, not generic measure codes.
   All other TEASER layers are kept if plausible; replacements are listed
   in the configuration below and TABULA_DE_construction_assumptions.json.
2. Calibrate the existing state (TABULA variant .001):

   - layers follow the brochure description (LAYER_CORRECTIONS, TEMPLATES);
     structural materials are changed only on construction evidence, never
     to improve U,
   - insulated elements with a TABULA thickness: TABULA gives no
     conductivity, so it is fitted continuously at that thickness within
     the product classes of the period (EXISTING_LAMBDA_MIN/MAX); only if
     the bound is hit, the load-bearing layer is fine-tuned (+-20 %),
   - insulated elements without a TABULA thickness (TEASER source): WLS
     closest to the TABULA U, then insulation thickness / load-bearing layer,
   - uninsulated elements: typical material of the described construction,
     fine-tuning of the load-bearing layer thickness (+-20 %),
   - inhomogeneous layers (insulation between rafters, timber frame):
     bounded equivalent conductivity with the TABULA thickness,
   - modern homogeneous layers: retain the brochure WLS and fit nominal
     insulation thickness to the precise WebTool target.

3. Build the refurbishment states (variants .002, .003) from the calibrated
   existing layers plus the TABULA measure. Refurbishment never makes an
   element worse than its existing state.

Every manual decision is encoded in the configuration section below. Do not
hand-edit the generated JSON.
"""

from __future__ import annotations

import collections
import copy
import csv
import json
import math
import os
import re
import uuid
from typing import Optional, Union

from scripts.tabula_de_calibration import ureference as ur

BASELINE_DIR = os.path.join(ur.DATA, "baseline")
BASELINE_COMMIT = "92ec587c7cb25837879db52e2cd0cd46763ceaf4"
DEFAULT_SNAPSHOT = os.path.join(ur.DATA, "TABULA_DE_reference_2026-12-01.json")

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

#: Thermal conductivity classes (WLS) available for insulation [W/(m K)]
WLS = [0.030, 0.035, 0.040, 0.045, 0.050]
#: Historical TABULA measures use WLS 035 (core fill uses WLS 045).
WLS_MEASURE = 0.035
# Conservative admissible range for an equivalent assembly, not a
# conductivity predicted from the assumed timber mass fraction. In particular
# timber must not make WLS 035 insulation more insulating than pure insulation.
EQUIVALENT_LAMBDA_MIN = WLS_MEASURE
EQUIVALENT_LAMBDA_MAX = 0.08
#: Maximum relative change of the load-bearing layer thickness
CORE_BOUND = 0.20
#: Maximum deviation after the best WLS before an element is left for manual
#: decision
WLS_DEVIATION_LIMIT = 0.05
#: Relative U-value deviation reported as out of tolerance
TOLERANCE = 0.02
#: Thickness rounding [m]
ROUND = 0.001

#: External render of TABULA wall measures: R = r_measure - d/0.035
R_RENDER = 0.019
RENDER_MATERIAL = "lime_cement_plaster"  # lambda 0.8 -> 15 mm
#: Internal lining of TABULA internal wall insulation (Insulation08cm.02/.04)
R_LINING = 0.06
LINING_MATERIAL = "plasterboard"  # lambda 0.2113 -> 13 mm

#: Additional resistance of adjacent unheated spaces (TABULA
#: r_add_unheatedspace, cellar ceilings and ceilings to unheated attics).
#: TABULA's u_actual contains R_add; it is modelled as an explicit outermost
#: layer of still air with R = R_add (decision in #850) so that the other
#: layers can follow the TABULA description.
R_ADD_THICKNESS = 0.1
R_ADD_DENSITY = 1.184
R_ADD_HEAT_CAPAC = 1.005

#: Inhomogeneous layers: share and properties of timber
TIMBER_SHARE = 0.12
TIMBER_DENSITY = 500.0
TIMBER_HEAT_CAPAC = 1.6
# Representative conductivity across the grain (TEASER hardwood record).
TIMBER_THERMAL_CONDUC = 0.13

#: Existing TEASER material per WLS. WLS 032 for modern MFH roofs is added
#: separately with the EPS 035 thermal-mass assumptions. An existing
#: insulation layer keeps its own material if that already has the chosen
#: conductivity (e.g. EPS_040_15 for WLS 040).
WLS_MATERIALS = {
    0.030: "polyurethane_foam_030",
    0.035: "EPS_perimeter_insulation_top_layer",  # also the 2017 measure layer
    0.040: "mineral_wool_040",
    0.045: "Insulation_045_DK",  # mineral wool 045; blown-in core fill
    0.050: "glass_fibre_glass_wool_felt_20",
}
#: Insulation in equivalent (inhomogeneous) records
EQUIVALENT_BASE = WLS_MATERIALS[0.035]

#: Materials recognised as insulation layers of existing constructions
INSULATION_PATTERN = re.compile(
    r"EPS|XPS|glass_fibre|mineral_wool|polyurethane_foam|Insulation_045|"
    r"tabula_de_equivalent|tabula_de_insulation"
)
#: Render layers replaced by RENDER_MATERIAL (R_RENDER)
RENDER_PATTERN = re.compile(r"^insulating_plaster$")
#: Layers never used as load-bearing layer (finishes, membranes, cover)
FINISH_PATTERN = re.compile(
    r"^(oak_old|hardwood|cement_floating_screed.*|bituminized_felt.*|"
    r"solid_brick_extruded|lime_cement_plaster|plasterboard|air_layer|"
    r"tabula_de_unheated_space_.*)$"
)

#: Existing insulation thickness [m] per TABULA construction code.
#: Source: IWU, Deutsche Wohngebaeudetypologie (TABULA typology brochure DE),
#: https://episcope.eu/fileadmin/tabula/public/docs/brochure/
#: DE_TABULA_TypologyBrochure_IWU.pdf, building sheets "Ist-Zustand".
#: 0.0 means: TABULA describes no insulation layer.
EXISTING_INSULATION = {
    # roofs / ceilings
    "DE.Roof.ReEx.01.01": 0.0,  # rafters, empty cavity, plaster lath
    "DE.Roof.ReEx.01.02": 0.0,  # rafters, loam infill
    "DE.Roof.ReEx.03.01": 0.0,  # rafters, empty cavity, wood fibre board
    "DE.Roof.ReEx.03.02": 0.0,  # rafters, masonry infill
    "DE.Roof.ReEx.05.01": 0.05,  # "Steildach mit 5 cm Daemmung"
    "DE.Roof.ReEx.06.01": 0.08,  # "8 cm Daemmung zwischen den Holz-Sparren"
    "DE.Roof.ReEx.06.02": 0.06,  # "Flachdach mit 6 cm Daemmung"
    "DE.Roof.ReEx.08.01": 0.12,  # "12 cm Daemmung zwischen den Holz-Sparren"
    "DE.Ceiling.ReEx.01.01": 0.0,  # timber joists, straw-loam infill
    "DE.Ceiling.ReEx.03.01": 0.0,  # timber joists, loam/sand/slag infill
    "DE.Ceiling.ReEx.04.02": 0.01,  # "Stahlbeton, 1 cm Daemmung, Zementestrich"
    "DE.Ceiling.ReEx.06.01": 0.05,  # "Stahlbeton, oberseitig 5 cm Daemmung"
    "DE.Ceiling.ReEx.07.01": 0.06,  # "Stahlbeton, oberseitig 6 cm Daemmung"
    "DE.Ceiling.ReEx.08.01": 0.10,  # "Stahlbeton, oberseitig 10 cm Daemmung"
    # walls
    "DE.Wall.ReEx.01.01": 0.0,
    "DE.Wall.ReEx.01.02": 0.0,
    "DE.Wall.ReEx.03.01": 0.0,
    "DE.Wall.ReEx.03.02": 0.0,  # two-leaf masonry with air layer
    "DE.Wall.ReEx.04.01": 0.0,
    "DE.Wall.ReEx.06.01": 0.0,
    "DE.Wall.ReEx.07.01": 0.0,
    "DE.Wall.ReEx.08.01": 0.0,
    "DE.Wall.ReEx.08.02": 0.0,
    # floors
    "DE.Floor.ReEx.01.01": 0.0,  # timber joists, straw-loam infill
    "DE.Floor.ReEx.01.02": 0.0,  # stone floor on soil
    "DE.Floor.ReEx.03.02": 0.0,  # jack arch ceiling
    "DE.Floor.ReEx.03.03": 0.0,  # steel beams, in-situ concrete, slag fill
    "DE.Floor.ReEx.04.01": 0.0,  # concrete, screed
    "DE.Floor.ReEx.04.02": 0.0,  # hollow block / ribbed ceiling, screed
    "DE.Floor.ReEx.04.03": 0.0,  # concrete slab with floorboards
    "DE.Floor.ReEx.05.01": 0.01,  # "1 cm Trittschalldaemmung"
    "DE.Floor.ReEx.06.01": 0.02,  # "2 cm Waermedaemmung"
    "DE.Floor.ReEx.07.01": 0.04,  # "4 cm Waermedaemmung"
    "DE.Floor.ReEx.08.01": 0.06,  # "6 cm Waermedaemmung"
}
#: Constructions without a thickness in TABULA or the brochure (classes 09,
#: 10 and some special constructions): the TEASER thickness is kept, see
#: thickness source "TEASER" in the report.

#: Layer templates replacing the TEASER layers of the existing state, keyed
#: by TABULA construction code or (code, construction border) where cellar
#: ceilings (explicit R_add layer, R_s 0.34) and floors on soil (R_s 0.17)
#: need different initial thicknesses. (material, thickness, role) with role
#: "core" = calibrated layer; listed from inside to outside. Initial
#: thicknesses are estimates; the core layer is calibrated.
_TIMBER_JOIST_FLOOR = [
    # "Holzbalken, Strohlehmwickel oder Lehmschlag im Gefach": TEASER 2017
    # left out the straw-loam infill in the floor on soil (variant 2)
    ("oak_old", 0.03, None),
    ("air_layer", 0.01, None),
    ("wood_clay", None, "core"),
    ("vapourpermeable_wood_fibreboard", 0.02, None),
]
_STEEL_BEAM_FLOOR = [
    # "Stahltraeger, Ortbeton, Schlackenschuettung, Dielung auf
    # Lagerhoelzern": floorboards on battens, slag fill, in-situ concrete.
    # Replaces the glass wool layer of TEASER 2017.
    ("oak_old", 0.024, None),
    ("air_layer", 0.04, None),
    ("groundgranulated_blastfurnace_slag_750", None, "core"),
    ("concrete", 0.12, None),
]
_CONCRETE_BOARD_FLOOR = [
    # "Stahlbeton, Schlackenschuettung, Dielung auf Lagerhoelzern" (concrete
    # slab with floorboards). Replaces the glass wool layer of TEASER 2017.
    ("oak_old", 0.024, None),
    ("air_layer", 0.04, None),
    ("groundgranulated_blastfurnace_slag_750", None, "core"),
    ("concrete", 0.16, None),
]


def _template(layers, core_thickness):
    return [(m, core_thickness if role == "core" else d, role) for m, d, role in layers]


TEMPLATES = {
    # one layer set per code for cellar and soil (same R_s, see ureference)
    "DE.Floor.ReEx.01.01": _template(_TIMBER_JOIST_FLOOR, 0.03),
    "DE.Floor.ReEx.03.03": _template(_STEEL_BEAM_FLOOR, 0.08),
    "DE.Floor.ReEx.04.03": _template(_CONCRETE_BOARD_FLOOR, 0.075),
    # "Holz-Sparren, Hohlraum, Holzfaserplatten 3,5 cm, verputzt": lining,
    # cavity, roof tiles. Fixes the layer order of the MFH element of TEASER
    # 2017 (air layer outside the tiles).
    "DE.Roof.ReEx.03.01": [
        ("wood_fibreboard_light_200", 0.02, "core"),
        ("air_layer", 0.04, None),
        ("solid_brick_extruded", 0.02, None),
    ],
    # "Rippendecke, Stahlsteindecke, Gitterträgerdecke ... mit Beton
    # vergossen, Gussasphalt- oder Zementestrich": screed on a ribbed /
    # hollow-block ceiling, modelled as an equivalent concrete slab. Replaces
    # oak_old and the thin EPS layer of TEASER 2017.
    "DE.Floor.ReEx.04.02": [
        ("cement_floating_screed_1_middle", 0.04, None),
        ("concrete", 0.20, "core"),
    ],
}

#: Floors with screed or concrete in TABULA: the timber floor layer oak_old
#: of TEASER 2017 is removed (TABULA describes no timber flooring).
SCREED_FLOORS = {
    "DE.Floor.ReEx.04.01",  # "Stahlbeton, Zementestrich"
    "DE.Floor.ReEx.04.02",  # "... Gussasphalt- oder Zementestrich"
    "DE.Floor.ReEx.05.01",
    "DE.Floor.ReEx.06.01",
    "DE.Floor.ReEx.07.01",
    "DE.Floor.ReEx.08.01",
    "DE.Floor.ReEx.09.01",
    "DE.Floor.ReEx.10.01",
    "DE.Floor.ReEx.10.02",
    "DE.Floor.ReEx.11.01",
}

#: Existing insulation with a TABULA thickness: TABULA gives the thickness
#: ("oberseitig 6 cm Daemmung") but no conductivity. The conductivity is
#: therefore fitted continuously at the TABULA thickness and bounded to the
#: product classes of the period (WLG 035 to 050). Only if the bound is hit,
#: the load-bearing layer absorbs the rest (+-CORE_BOUND), else the residual
#: is accepted and flagged.
EXISTING_LAMBDA_MIN = 0.035
EXISTING_LAMBDA_MAX = 0.050

#: Layer corrections of the existing state per TABULA construction code, so
#: that the layers match the brochure description ("Ist-Zustand").
#: {code: {old material: (new material or None to drop, initial thickness
#: or None to keep the thickness)}}. A replaced load-bearing layer starts at
#: a typical dimension and is then calibrated (+-CORE_BOUND). Idempotent:
#: on a second run the old material is no longer present.
_SCREED = ("cement_floating_screed_1_middle", 0.04)
#: Period masonry records: design values (Rechenwerte) of DIN 4108-4:1981-08,
#: 1985-12 and 1991-11 for vertically perforated brick (HLz) with
#: lightweight mortar (LM), as tabulated in Arbeitsgemeinschaft Mauerziegel,
#: AMz-Bericht 8/2005 (rev. 2013-07), Tabelle 1. Heat capacity of clay
#: masonry 1.0 kJ/(kg K) (DIN EN ISO 10456).
PERIOD_MATERIALS = {
    # HLz A+B, 800 kg/m3, LM: lambda 0.33
    "tabula_de_hlz_ab_800_lm_din4108_1981": (800.0, 0.33, 1.0),
    # HLz W (h >= 238 mm), 700 kg/m3, LM: lambda 0.24
    "tabula_de_hlz_w_700_lm_din4108_1981": (700.0, 0.24, 1.0),
}
LAYER_CORRECTIONS = {
    # "Stahlbeton, [1 cm | oberseitig 5/6/10 cm] Daemmung, Zementestrich":
    # screed on top instead of a roofing membrane
    "DE.Ceiling.ReEx.04.02": {"bituminized_felt_2": _SCREED},
    "DE.Ceiling.ReEx.06.01": {"bituminized_felt_2": _SCREED},
    "DE.Ceiling.ReEx.07.01": {"bituminized_felt_2": _SCREED},
    "DE.Ceiling.ReEx.08.01": {"bituminized_felt_2": _SCREED},
    # timber joist ceilings to the attic: no roofing membrane described
    "DE.Ceiling.ReEx.01.01": {"bituminized_felt_2": (None, None)},
    "DE.Ceiling.ReEx.03.01": {"bituminized_felt_2": (None, None)},
    # "Holz-Sparren, Strohlehmwickel": straw-loam instead of expanded clay,
    # initial thickness: rafter depth
    "DE.Roof.ReEx.01.02": {"expanded_clay_2": ("light_clay_with_straw_1200", 0.16)},
    # "Ausmauerung mit z.B. Bimsvollsteinen": solid lightweight blocks with
    # (Hütten-)Bims aggregate instead of a loose slag fill
    "DE.Roof.ReEx.03.02": {
        "groundgranulated_blastfurnace_slag_750": (
            "slag_and_GGBFS_concrete_1000",
            0.12,
        )
    },
    # "Mauerwerk aus Leicht-Hochlochziegeln / Leichtmoertel": period
    # lightweight brick instead of polystyrene lightweight concrete; 36.5 cm
    "DE.Wall.ReEx.07.01": {
        "polysterene_lightweight_concrete_900": (
            "tabula_de_hlz_ab_800_lm_din4108_1981",
            0.365,
        )
    },
    "DE.Wall.ReEx.08.01": {
        "polysterene_lightweight_concrete_900": (
            "tabula_de_hlz_w_700_lm_din4108_1981",
            0.365,
        )
    },
    # "Mauerwerk aus Porenbetonsteinen / Leichtmoertel" (1984-1994): aerated
    # concrete of the period instead of a modern lambda 0.10 product;
    # initial thickness 30 cm
    "DE.Wall.ReEx.08.02": {
        "autoclaved_aerated_concrete_400": (
            "autoclaved_aerated_concrete_from_1960",
            0.30,
        )
    },
}

#: Load-bearing layer per construction code where the default (thickest
#: non-insulation, non-finish layer) is not appropriate.
CORE_OVERRIDE = {
    # jack arch ceiling ("Stahltraeger, gemauertes Tonnengewoelbe,
    # Dielenfussboden"): the loam fill, not the brick vault, is calibrated
    "DE.Floor.ReEx.03.02": "wood_clay",
}

#: Inhomogeneous walls (timber frame): equivalent conductivity
INHOMOGENEOUS_WALLS = {"DE.Wall.ReEx.05.01"}

#: Wall measures with internal insulation and lining (brochure:
#: "Innendaemmung 8 cm (WLS 035)")
INTERNAL_WALL_MEASURES = {"DE.Wall.Insulation08cm.02", "DE.Wall.Insulation08cm.04"}
#: Core insulation measures: blown-in insulation replacing the air layer.
#: TABULA DE.Wall.Insulation08cm.03 has R 1.797 for 8 cm (lambda 0.045 incl.
#: render) and keeps the resistance of the air layer; TEASER replaces the air
#: layer (accepted deviation).
CORE_FILL_MEASURES = {"DE.Wall.Insulation08cm.03": 0.045}
#: TEASER decision kept from 2017: the core insulation of the standard
#: refurbishment is also part of the advanced refurbishment (TABULA adds 24 cm
#: to the wall with air layer)
CORE_FILL_IN_ADVANCED = {("SFH", "04", "OuterWall")}

#: TABULA classes with nominal brochure constructions derived from target U.
TARGET_U_CLASSES = {"11", "12"}

# The modern WebTool construction/measure codes are generic: e.g. the same
# Ijoists-Insulation30cm code denotes both 25 cm and 39 cm in the brochure.
# Use the building AND performance variant, never the code alone, for these
# nominal thicknesses and WLS specifications. Source pages are stored with
# the data and included in the calibration report.
MODERN_ASSUMPTIONS = ur.load_json(
    os.path.join(ur.DATA, "TABULA_DE_construction_assumptions.json")
)


def modern_spec(group):
    if group["tabula_class"] not in TARGET_U_CLASSES or group["element_type"] not in (
        "Rooftop",
        "OuterWall",
        "GroundFloor",
    ):
        return None
    building = "{}.{}".format(group["bldg_type"], group["tabula_class"])
    state = MODERN_ASSUMPTIONS["buildings"][building][ur.STATES[group["state"]]]
    return dict(state["elements"][group["element_type"]], page=state["page"])


#: Age group corrections {old key: new age group}
AGE_GROUP_FIXES = {
    "OuterWall_[2002, 2010]_tabula_de_retrofit_1_SFH": [2002, 2009],
    "OuterWall_[2002, 2010]_tabula_de_adv_retrofit_1_SFH": [2002, 2009],
    "Rooftop_[2009, 2015]_tabula_de_retrofit_1_SFH": [2010, 2015],
    "Rooftop_[2009, 2015]_tabula_de_adv_retrofit_1_SFH": [2010, 2015],
}

UUID_NAMESPACE = uuid.UUID("6b1b5c2e-8505-4a0e-9d3a-850ab1e5de85")

# ---------------------------------------------------------------------------


def _round(value):
    return round(round(value / ROUND) * ROUND, 6)


class Materials:
    """Material registry by name (MaterialTemplates + new records)."""

    def __init__(self, templates: dict) -> None:
        self.templates = templates
        self.by_name = {}
        for material_id, record in templates.items():
            self.by_name.setdefault(record["name"], material_id)
        self.new = collections.OrderedDict()

    def id(self, name):
        return self.by_name[name]

    def get(self, name):
        return self.templates[self.by_name[name]]

    def lam(self, name):
        return self.get(name)["thermal_conduc"]

    def add(self, name, density, thermal_conduc, heat_capac, thickness_default):
        record = collections.OrderedDict(
            [
                ("name", name),
                ("density", round(density, 4)),
                ("thermal_conduc", round(thermal_conduc, 6)),
                ("heat_capac", round(heat_capac, 4)),
                ("thickness_default", thickness_default),
                ("thickness_list", []),
                ("solar_absorp", 0.5),
            ]
        )
        if name in self.by_name:
            existing = self.get(name)
            if dict(existing) != dict(record):
                raise ValueError(f"Material {name} exists with other values")
            return name
        material_id = str(uuid.uuid5(UUID_NAMESPACE, name))
        self.templates[material_id] = record
        self.by_name[name] = material_id
        self.new[material_id] = record
        return name

    def r_add(self, r_add):
        name = f"tabula_de_unheated_space_r_add_{round(r_add * 100):03d}"
        return self.add(
            name,
            R_ADD_DENSITY,
            R_ADD_THICKNESS / r_add,
            R_ADD_HEAT_CAPAC,
            R_ADD_THICKNESS,
        )

    def wls(self, lam, current=None):
        """Material for a WLS: the current material if it already has this
        conductivity (keeps the TEASER name), else WLS_MATERIALS."""
        if current is not None and abs(self.lam(current) - lam) < 1e-9:
            return current
        if lam == 0.032:
            # Brochure MFH advanced flat roofs explicitly specify WLS 032.
            # Reuse the EPS 035 thermal-mass assumptions; do not use the
            # unrelated expanded_polystyrene_foam record (rho=1450 kg/m3).
            base = self.get(EQUIVALENT_BASE)
            return self.add(
                "tabula_de_insulation_wls_032",
                base["density"],
                lam,
                base["heat_capac"],
                0.1,
            )
        name = WLS_MATERIALS[lam]
        if abs(self.lam(name) - lam) > 1e-9:
            raise ValueError(f"{name} does not have lambda {lam}")
        return name

    def equivalent(self, code, kind, lam, thickness, suffix):
        """One record per TABULA construction / measure code and
        conductivity: tabula_de_equivalent_<kind>_<code>; a suffix
        (building and state) is added only if the same code needs another
        conductivity."""
        base = self.get(EQUIVALENT_BASE)
        rho = TIMBER_SHARE * TIMBER_DENSITY + (1 - TIMBER_SHARE) * base["density"]
        c = (
            TIMBER_SHARE * TIMBER_DENSITY * TIMBER_HEAT_CAPAC
            + (1 - TIMBER_SHARE) * base["density"] * base["heat_capac"]
        ) / rho
        stem = "tabula_de_equivalent_{}_{}".format(kind, code.replace(".", "_"))
        lam = round(lam, 6)
        for name in sorted(self.by_name):
            record = self.get(name)
            if (name == stem or name.startswith(stem + "_")) and (
                record["thermal_conduc"] == lam
                and record["density"] == round(rho, 4)
                and record["heat_capac"] == round(c, 4)
            ):
                return name
        name = stem if stem not in self.by_name else f"{stem}_{suffix}"
        if name in self.by_name:
            # A corrected source assumption can change an already calibrated
            # record. Give it a new identity rather than mutating a material
            # potentially shared by other elements.
            signature = uuid.uuid5(UUID_NAMESPACE, repr((lam, rho, c, thickness)))
            name = f"{name}_{signature.hex[:12]}"
        return self.add(name, rho, lam, c, thickness)

    def existing_insulation(self, code, lam, suffix):
        """Existing insulation with fitted conductivity: one record per
        TABULA construction code and conductivity,
        tabula_de_insulation_existing_<code>; density and heat capacity of
        the WLS product closest to the fitted conductivity (independent of
        the previous material, so a fixed point on rerun)."""
        base = self.get(WLS_MATERIALS[min(WLS, key=lambda w: (abs(w - lam), w))])
        rho, c = base["density"], base["heat_capac"]
        stem = "tabula_de_insulation_existing_{}".format(code.replace(".", "_"))
        lam = round(lam, 6)
        for name in sorted(self.by_name):
            record = self.get(name)
            if (name == stem or name.startswith(stem + "_")) and (
                record["thermal_conduc"] == lam
                and record["density"] == round(rho, 4)
                and record["heat_capac"] == round(c, 4)
            ):
                return name
        name = stem if stem not in self.by_name else f"{stem}_{suffix}"
        if name in self.by_name:
            signature = uuid.uuid5(UUID_NAMESPACE, repr((lam, rho, c)))
            name = f"{name}_{signature.hex[:12]}"
        return self.add(name, rho, lam, c, base.get("thickness_default", 0.1))


def fit_equivalent(thickness, required_resistance, key, modern=False):
    """Fit lambda at fixed thickness; reject incompatible physical inputs.

    Modern roofs also obey the series/parallel mixture bounds for WLS 035
    and 12% timber. Legacy assemblies retain the wider envelope, since their
    fitted lambda also absorbs unresolved construction/thermal-bridge effects.
    Neither replaces a detailed parallel-path/ISO 6946 calculation.
    Do not silently clamp lambda: that would silently miss the target U.
    """
    if not math.isfinite(required_resistance) or required_resistance <= 0:
        raise ValueError(f"{key}: no positive resistance left for insulation")
    lam = thickness / required_resistance
    lower, upper = EQUIVALENT_LAMBDA_MIN, EQUIVALENT_LAMBDA_MAX
    if modern:
        lower = 1 / (
            TIMBER_SHARE / TIMBER_THERMAL_CONDUC + (1 - TIMBER_SHARE) / WLS_MEASURE
        )
        upper = TIMBER_SHARE * TIMBER_THERMAL_CONDUC + (1 - TIMBER_SHARE) * WLS_MEASURE
    if not lower <= lam <= upper:
        raise ValueError(
            f"{key}: equivalent lambda {lam:.6f} outside "
            f"[{lower}, {upper}]; "
            "check the thickness, other layers and target U"
        )
    return round(lam, 5)


def is_insulation(name):
    return bool(INSULATION_PATTERN.search(name))


def resistance(layers, mats):
    return sum(layer["d"] / mats.lam(layer["m"]) for layer in layers)


def uval(layers, mats, r_s):
    return 1.0 / (r_s + resistance(layers, mats))


def layers_from_catalogue(entry, mats_by_id):
    return [
        {
            "m": mats_by_id[layer["material"]["material_id"]]["name"],
            "d": layer["thickness"],
        }
        for _, layer in sorted(entry["layer"].items(), key=lambda kv: int(kv[0]))
    ]


def core_index(layers, code):
    if code in CORE_OVERRIDE:
        names = [layer["m"] for layer in layers]
        return names.index(CORE_OVERRIDE[code])
    for i, layer in enumerate(layers):
        if layer.get("role") == "core":
            return i
    candidates = [
        (layer["d"], i)
        for i, layer in enumerate(layers)
        if not is_insulation(layer["m"]) and not FINISH_PATTERN.match(layer["m"])
    ]
    if not candidates:
        candidates = [
            (layer["d"], i)
            for i, layer in enumerate(layers)
            if not is_insulation(layer["m"])
        ]
    return max(candidates)[1]


def render_layer(mats):
    return {
        "m": RENDER_MATERIAL,
        "d": _round(R_RENDER * mats.lam(RENDER_MATERIAL)),
        "role": "render",
    }


def lining_layer(mats):
    return {
        "m": LINING_MATERIAL,
        "d": _round(R_LINING * mats.lam(LINING_MATERIAL)),
        "role": "lining",
    }


# ---------------------------------------------------------------------------
# Existing state
# ---------------------------------------------------------------------------


def prepare_existing(group, layers, mats, log):
    """Step 1: layer structure and materials of the existing state."""
    code = group["code"]
    etype = group["element_type"]
    template = TEMPLATES.get((code, group["slot_data"].get("code_constructionborder")))
    template = template or TEMPLATES.get(code)
    if template:
        layers = [{"m": m, "d": d, "role": role} for m, d, role in template]
        log.append("rebuilt per TABULA description")
    else:
        layers = [dict(layer) for layer in layers]
    corrections = LAYER_CORRECTIONS.get(code, {})
    corrected = []
    for layer in layers:
        if layer["m"] not in corrections:
            corrected.append(layer)
            continue
        new, d = corrections[layer["m"]]
        if new in PERIOD_MATERIALS:
            rho, lam, c = PERIOD_MATERIALS[new]
            mats.add(new, rho, lam, c, d)
        if new is None:
            log.append(f"removed {layer['m']} (not in TABULA description)")
            continue
        log.append(
            "{} {} -> {} {} m (TABULA description)".format(
                layer["m"], layer["d"], new, d if d is not None else layer["d"]
            )
        )
        corrected.append(dict(layer, m=new, d=d if d is not None else layer["d"]))
    layers = corrected
    if etype == "GroundFloor" and code in SCREED_FLOORS:
        before = len(layers)
        layers = [layer for layer in layers if layer["m"] != "oak_old"]
        if len(layers) != before:
            log.append("removed oak_old (TABULA: screed)")
    if etype == "OuterWall":
        for layer in layers:
            if RENDER_PATTERN.match(layer["m"]):
                layer.update(render_layer(mats))
                log.append(f"insulating_plaster -> render R {R_RENDER}")
    return layers


def _merge_insulation(layers, log):
    ins = [i for i, layer in enumerate(layers) if is_insulation(layer["m"])]
    if len(ins) > 1:
        keep = max(ins, key=lambda i: layers[i]["d"])
        total = sum(layers[i]["d"] for i in ins)
        layers[keep]["d"] = _round(total)
        layers = [layer for i, layer in enumerate(layers) if i == keep or i not in ins]
        log.append(f"merged {len(ins)} insulation layers")
    return layers


def calibrate_existing(group, layers, mats):
    """Steps 1 and 2 for one existing-state element.

    Returns (layers, info) with info keys: log, flags, wls, d_ins_source.
    """
    code = group["code"]
    etype = group["element_type"]
    target = group["u_target"]
    r_s = group["r_s"]
    log, flags = [], []
    layers = prepare_existing(group, layers, mats, log)
    layers = _merge_insulation(layers, log)
    r_add = group["slot_data"].get("r_add_unheatedspace") or 0.0
    if r_add:
        layers.append({"m": mats.r_add(r_add), "d": R_ADD_THICKNESS, "role": "r_add"})
        log.append(f"R_add {r_add} as unheated-space layer")
    ins = [i for i, layer in enumerate(layers) if is_insulation(layer["m"])]

    # existing insulation thickness
    source = None
    d_ins = None
    spec = modern_spec(group)
    if spec:
        d_ins = spec["nominal_thickness"]
        source = "TABULA brochure p. {} (nominal)".format(spec["page"])
    elif code in EXISTING_INSULATION:
        d_ins = EXISTING_INSULATION[code]
        source = "TABULA brochure"
    else:
        source = "TEASER"
    if d_ins == 0.0:
        if ins:
            layers = [layer for i, layer in enumerate(layers) if i not in ins]
            log.append("removed insulation not described by TABULA")
        ins = []
    elif d_ins is not None:
        if not ins:
            raise ValueError("{}: TABULA insulation but no layer".format(group["key"]))
        if abs(layers[ins[0]]["d"] - d_ins) > 1e-9:
            log.append(
                "insulation {} -> {} m (TABULA)".format(layers[ins[0]]["d"], d_ins)
            )
        layers[ins[0]]["d"] = d_ins
    info = {
        "log": log,
        "flags": flags,
        "wls": None,
        "d_ins_source": source if ins else "",
    }

    inhomogeneous = ins and (
        (
            etype == "Rooftop"
            and code.startswith("DE.Roof.")
            and group["rooftype"] != "FR"
        )
        or code in INHOMOGENEOUS_WALLS
    )
    if inhomogeneous:
        i = ins[0]
        other = resistance([layer for j, layer in enumerate(layers) if j != i], mats)
        r_needed = 1.0 / target - r_s - other
        lam = fit_equivalent(layers[i]["d"], r_needed, group["key"], modern=bool(spec))
        kind = "rafter" if etype == "Rooftop" else "timberframe"
        name = mats.equivalent(
            code,
            kind,
            round(lam, 5),
            layers[i]["d"],
            "{}_{}".format(group["bldg_type"], group["tabula_class"]),
        )
        layers[i]["m"] = name
        log.append(f"equivalent lambda {lam:.4f} ({name})")
        info["wls"] = WLS_MEASURE
        return layers, info

    if spec:
        # Modern brochure thicknesses are nominal and derived from U. Keep
        # the specified insulation grade and structural layers; adjust only
        # insulation thickness to the precise WebTool target.
        if not ins:
            raise ValueError(f"{group['key']}: modern construction has no insulation")
        i = ins[0]
        layers[i]["m"] = mats.wls(spec["insulation_lambda"])
        info["wls"] = spec["insulation_lambda"]
        return _fit_insulation(
            layers, i, target, r_s, mats, info, code, tune_core=False
        )

    if ins and source == "TABULA brochure":
        # TABULA thickness, unknown conductivity: fit lambda continuously
        i = ins[0]
        other = resistance([layer for j, layer in enumerate(layers) if j != i], mats)
        r_needed = 1.0 / target - r_s - other
        lam = layers[i]["d"] / r_needed if r_needed > 0 else float("inf")
        lam_used = round(min(max(lam, EXISTING_LAMBDA_MIN), EXISTING_LAMBDA_MAX), 5)
        layers[i]["m"] = mats.existing_insulation(
            code,
            lam_used,
            "{}_{}".format(group["bldg_type"], group["tabula_class"]),
        )
        info["wls"] = lam_used
        log.append(
            "existing insulation lambda {:.4f} fitted at TABULA thickness".format(
                lam_used
            )
        )
        if abs(lam_used - lam) < 1e-5:
            return layers, info
        log.append(
            "lambda {:.4f} outside [{}, {}]: bound, load-bearing layer tuned".format(
                lam, EXISTING_LAMBDA_MIN, EXISTING_LAMBDA_MAX
            )
        )
    elif ins:
        i = ins[0]
        current = layers[i]["m"]
        best = None
        for lam in WLS:
            layers[i]["m"] = mats.wls(lam, current)
            dev = abs(uval(layers, mats, r_s) / target - 1)
            if best is None or dev < best[0] - 1e-12:
                best = (dev, lam)
        layers[i]["m"] = mats.wls(best[1], current)
        info["wls"] = best[1]
        log.append(f"WLS {round(best[1] * 1000):03d}")
        if best[0] > WLS_DEVIATION_LIMIT:
            if source == "TEASER":
                return _fit_insulation(layers, i, target, r_s, mats, info, code)
            flags.append(f"manual: deviation after best WLS {best[0]:.1%}")
            return layers, info

    # fine-tuning of the load-bearing layer
    c = core_index(layers, code)
    other = resistance([layer for j, layer in enumerate(layers) if j != c], mats)
    d_new = (1.0 / target - r_s - other) * mats.lam(layers[c]["m"])
    d_old = layers[c]["d"]
    d_ref = d_old
    if r_add and not template_used(log):
        # TEASER 2017 layers contained R_add implicitly: reference for the
        # plausibility bound is the thickness net of R_add
        net = d_old - r_add * mats.lam(layers[c]["m"])
        if net > 0:
            d_ref = net
    change = d_new / d_ref - 1 if d_ref else float("inf")
    if d_new <= 0 or abs(change) > CORE_BOUND + 1e-9:
        if ins and source == "TEASER":
            return _fit_insulation(layers, ins[0], target, r_s, mats, info, code)
        flags.append(
            "manual: {} {:.3f} -> {:.3f} m ({:+.0%} of {:.3f} m)".format(
                layers[c]["m"], d_old, d_new, change, d_ref
            )
        )
        return layers, info
    d_new = _round(d_new)
    if abs(d_new - d_old) > 1e-9:
        log.append("{} {} -> {} m".format(layers[c]["m"], d_old, d_new))
    layers[c]["d"] = d_new
    return layers, info


def template_used(log):
    return "rebuilt per TABULA description" in log


def _fit_insulation(layers, i, target, r_s, mats, info, code, tune_core=True):
    """Fit insulation thickness at the selected conductivity.

    When tune_core is enabled, reduce residual rounding error with a bounded
    change to the load-bearing layer.
    """
    other = resistance([layer for j, layer in enumerate(layers) if j != i], mats)
    d_new = _round((1.0 / target - r_s - other) * mats.lam(layers[i]["m"]))
    info["log"].append(
        "insulation thickness fitted {} -> {} m ({})".format(
            layers[i]["d"], d_new, info["d_ins_source"]
        )
    )
    if d_new <= 0:
        info["flags"].append("manual: insulation fit impossible")
        return layers, info
    layers[i]["d"] = d_new
    if not tune_core:
        return layers, info
    c = core_index(layers, code)
    other = resistance([layer for j, layer in enumerate(layers) if j != c], mats)
    d_core = _round((1.0 / target - r_s - other) * mats.lam(layers[c]["m"]))
    if d_core > 0 and abs(d_core / layers[c]["d"] - 1) <= CORE_BOUND:
        if abs(d_core - layers[c]["d"]) > 1e-9:
            info["log"].append(
                "{} {} -> {} m".format(layers[c]["m"], layers[c]["d"], d_core)
            )
        layers[c]["d"] = d_core
    return layers, info


# ---------------------------------------------------------------------------
# Refurbishment states
# ---------------------------------------------------------------------------

MEASURE_RE = re.compile(r"DE\.(\w+)\.([\w-]*?)(\d\d)cm\.\d\d")

# IWU, TABULA Scientific Report Germany (2012), Appendix C:
# https://episcope.eu/fileadmin/tabula/public/docs/scientific/DE_TABULA_ScientificReport_IWU.pdf
# DE.Roof.Insulation12cm.01 clears the space between rafters where needed.
# The 30 cm measure also fills that cavity. Only these named cavity fills can
# be removed; the lining and roof cover are retained.
RAFTER_CAVITY_FILL = {
    "DE.Roof.ReEx.01.01": None,  # empty cavity, no explicit layer
    "DE.Roof.ReEx.01.02": "light_clay_with_straw_1200",
    "DE.Roof.ReEx.03.01": "air_layer",
    "DE.Roof.ReEx.03.02": "slag_and_GGBFS_concrete_1000",
}

# Appendix C describes the .01/.03 floor insulation measures below cellar
# ceilings (or above where access requires it). Soil has no underside access.
# The modern slab examples put insulation below the screed, above the slab.
FLOOR_MEASURE_SIDE = {
    ("Cellar", "DE.Floor.Insulation08cm.01"): "below",
    ("Cellar", "DE.Floor.Insulation08cm.03"): "below",
    ("Cellar", "DE.Floor.Insulation12cm.01"): "below",
    ("Cellar", "DE.Floor.Insulation20cm.01"): "below",
    ("Soil", "DE.Floor.Insulation06cm.02"): "above",
    ("Soil", "DE.Floor.Insulation08cm.01"): "above",
    ("Soil", "DE.Floor.Insulation12cm.01"): "above",
    ("Soil", "DE.Floor.Insulation12cm.02"): "above",
    ("Soil", "DE.Floor.Insulation20cm.01"): "above",
    ("Soil", "DE.Floor.Slab-Insulation12cm.01"): "above",
    ("Soil", "DE.Floor.Slab-Insulation24cm.01"): "above",
}


def rafter_cavity(layers: list[dict], construction_code: str) -> slice:
    """Return the replaceable rafter layer or an insertion point for an empty cavity."""
    if construction_code in RAFTER_CAVITY_FILL:
        fill = RAFTER_CAVITY_FILL[construction_code]
        if fill is None:
            cover = [
                i for i, layer in enumerate(layers)
                if layer["m"] == "solid_brick_extruded"
            ]
            has_insulation = any(is_insulation(layer["m"]) for layer in layers)
            if len(cover) == 1 and not has_insulation:
                return slice(cover[0], cover[0])
            raise ValueError(f"{construction_code}: cannot locate empty rafter cavity")
        candidates = [i for i, layer in enumerate(layers) if layer["m"] == fill]
    else:
        candidates = [
            i for i, layer in enumerate(layers)
            if layer["m"].startswith("tabula_de_equivalent_rafter_")
        ]
    if len(candidates) != 1:
        raise ValueError(f"{construction_code}: cannot identify a single rafter cavity")
    i = candidates[0]
    return slice(i, i + 1)


def place_floor_insulation(
    layers: list[dict],
    new: dict,
    group: dict,
    measure: str,
    measure_type: str,
    log: list[str],
    flags: list[str],
) -> None:
    """Place insulation on the specified side, replacing only insulation there."""
    border = group["slot_data"]["code_constructionborder"]
    side = FLOOR_MEASURE_SIDE[border, measure]
    if side == "below":
        pos = len(layers)
    else:
        pos = 1 if FINISH_PATTERN.match(layers[0]["m"]) else 0
    if measure_type == "Replace":
        if group["tabula_class"] not in TARGET_U_CLASSES:
            flags.append("expected: Replace keeps the existing load-bearing layer")
        # All replace measures in the snapshot apply to concrete slabs.
        [slab] = [i for i, layer in enumerate(layers) if layer["m"] == "concrete"]
        insulation = [i for i, layer in enumerate(layers) if is_insulation(layer["m"])]
        same_side = [i for i in insulation if (i < slab) == (side == "above")]
        if same_side:
            pos = same_side[0]
            for i in reversed(same_side):
                del layers[i]
            log.append(f"removed existing insulation {side} the slab")
        if len(insulation) > len(same_side):
            flags.append("expected: insulation on other side of slab retained")
    layers.insert(pos, new)
    log.append(f"placed measure {side} the floor construction")


def parse_measure(code):
    """Return (component, kind, thickness) of a TABULA measure code."""
    match = MEASURE_RE.match(code)
    if not match:
        return None
    component, kind, cm = match.groups()
    return component, kind.rstrip("-"), int(cm) / 100.0


def build_refurbished(group, std_layers, std_u, mats):
    """Step 3: existing layers + TABULA measure. Returns (layers, info)."""
    slot = group["slot_data"]
    target = group["u_target"]
    r_s = group["r_s"]
    etype = group["element_type"]
    log, flags = [], []
    info = {"log": log, "flags": flags, "wls": None, "d_ins_source": ""}
    measure = slot.get("code_measure")
    layers = [dict(layer) for layer in std_layers]
    if not measure:
        log.append("no TABULA measure: existing construction")
        return layers, info
    measure_type = slot.get("code_measuretype")
    parsed = parse_measure(measure)
    if parsed is None:
        raise ValueError(f"Unknown measure {measure}")
    component, kind, d = parsed
    spec = modern_spec(group)
    lam_measure = WLS_MEASURE
    if spec:
        log.append(
            "brochure p. {}: nominal thickness {} m overrides code {} m".format(
                spec["page"], spec["nominal_thickness"], d
            )
        )
        d = spec["nominal_thickness"]
        lam_measure = spec["insulation_lambda"]
        info["d_ins_source"] = "TABULA brochure p. {} (nominal)".format(spec["page"])
    else:
        info["d_ins_source"] = "TABULA measure code"
    info["wls"] = lam_measure
    tail = [
        layer for layer in layers if layer["m"].startswith("tabula_de_unheated_space_")
    ]
    layers = [layer for layer in layers if layer not in tail]
    if (
        group["state"] == "tabula_de_adv_retrofit"
        and (group["bldg_type"], group["tabula_class"], etype) in CORE_FILL_IN_ADVANCED
    ):
        layers = _core_fill(
            layers, CORE_FILL_MEASURES["DE.Wall.Insulation08cm.03"], mats, group
        )
        log.append("core insulation of the standard refurbishment kept")
        flags.append("expected: core insulation replaces air layer")
    ins = [i for i, layer in enumerate(layers) if is_insulation(layer["m"])]
    pitched = etype == "Rooftop" and component == "Roof" and group["rooftype"] != "FR"
    log.append(f"{measure_type} {measure}")

    new = {"m": mats.wls(lam_measure), "d": d, "role": "measure"}

    if pitched and measure_type == "Replace":
        cavity = rafter_cavity(layers, group["code"])
        for layer in layers[cavity]:
            log.append(f"cleared rafter cavity: {layer['m']} ({layer['d']:g} m)")
        other = resistance(layers[:cavity.start] + layers[cavity.stop:] + tail, mats)
        lam = fit_equivalent(
            d, 1.0 / target - r_s - other, group["key"], modern=bool(spec)
        )
        name = mats.equivalent(
            measure,
            "rafter",
            round(lam, 5),
            d,
            "{}_{}_{}".format(
                group["bldg_type"],
                group["tabula_class"],
                group["state"].replace("tabula_de_", ""),
            ),
        )
        layers[cavity] = [dict(new, m=name)]
        log.append(f"equivalent lambda {lam:.4f} ({name})")
    elif component == "Wall" and measure in CORE_FILL_MEASURES:
        layers = _core_fill(layers, CORE_FILL_MEASURES[measure], mats, group)
        info["wls"] = CORE_FILL_MEASURES[measure]
        log.append("air layer -> blown-in insulation WLS 045")
        flags.append("expected: core insulation replaces air layer")
    elif component == "Wall" and measure in INTERNAL_WALL_MEASURES:
        layers = [lining_layer(mats), new] + layers
    elif component == "Wall":
        if measure_type == "Replace":
            if group["tabula_class"] not in TARGET_U_CLASSES:
                flags.append("expected: Replace keeps the existing load-bearing layer")
            # Replace only insulation in the same layer as the measure, i.e.
            # external insulation (outside the outermost structural layer).
            # Insulation between masonry leaves is another layer and stays.
            structural = [
                i
                for i, layer in enumerate(layers)
                if not is_insulation(layer["m"])
                and not FINISH_PATTERN.match(layer["m"])
                and layer["m"] != RENDER_MATERIAL
            ]
            outer = max(structural) if structural else -1
            external = [i for i in ins if i > outer]
            if any(i < outer for i in ins):
                flags.append("expected: insulation inside the wall kept (other layer)")
            layers = [
                layer
                for i, layer in enumerate(layers)
                if i not in external
                and not (i > outer and layer["m"] == RENDER_MATERIAL)
            ]
            if external:
                log.append("removed existing external insulation and render")
        if kind == "Masonry-Insulation" and measure_type == "Add":
            # TABULA's measure resistance exceeds d / 0.035 by about 0.18
            # m2K/W, presumably an outer masonry shell. Only insulation and
            # render are added here.
            flags.append("expected: outer masonry shell of the measure not modelled")
        layers = layers + [new, render_layer(mats)]
    elif component in ("Roof", "Ceiling"):
        if measure_type == "Replace":
            if group["tabula_class"] not in TARGET_U_CLASSES:
                flags.append("expected: Replace keeps the existing load-bearing layer")
            if ins:
                pos = ins[0]
                layers = [layer for i, layer in enumerate(layers) if i not in ins]
                log.append("removed existing insulation")
            else:
                pos = len(layers) - 1
            layers.insert(pos, new)
        elif ins:
            pos = ins[-1]
            if layers[pos]["m"] == new["m"]:
                layers[pos] = dict(layers[pos], d=_round(layers[pos]["d"] + d))
                log.append("measure merged with existing insulation layer")
            else:
                layers.insert(pos + 1, new)
        else:
            layers.insert(len(layers) - 1, new)
    elif component == "Floor":
        place_floor_insulation(layers, new, group, measure, measure_type, log, flags)
    else:
        raise ValueError(f"Unhandled measure {measure}")

    if (
        group["tabula_class"] in TARGET_U_CLASSES
        and measure_type == "Replace"
        and not pitched
    ):
        i = next(j for j, layer in enumerate(layers) if layer.get("role") == "measure")
        other = resistance(
            [layer for j, layer in enumerate(layers) if j != i] + tail, mats
        )
        d_fit = _round((1.0 / target - r_s - other) * lam_measure)
        if d_fit <= 0:
            raise ValueError(
                f"{group['key']}: insulation fit needs non-positive thickness"
            )
        log.append(f"2010+: thickness fitted to target U {d} -> {d_fit} m")
        layers[i]["d"] = d_fit

    layers = layers + tail
    u_new = uval(layers, mats, r_s)
    if u_new > std_u * (1 + 1e-9):
        flags.append(
            f"expected: never worse - existing construction kept (U {u_new:.3f} > {std_u:.3f})"
        )
        return [dict(layer) for layer in std_layers], info
    return layers, info


def _core_fill(layers, lam, mats, group):
    air = [i for i, layer in enumerate(layers) if layer["m"] == "air_layer"]
    if len(air) != 1:
        raise ValueError("{}: core fill needs one air layer".format(group["key"]))
    layers = [dict(layer) for layer in layers]
    layers[air[0]] = {"m": mats.wls(lam), "d": layers[air[0]]["d"], "role": "measure"}
    return layers


# ---------------------------------------------------------------------------
# Catalogue handling
# ---------------------------------------------------------------------------


def fix_age_groups(catalogue):
    """Apply AGE_GROUP_FIXES (renames keys) and check for overlaps/gaps."""
    fixed = collections.OrderedDict()
    renamed = {}
    for key, entry in catalogue.items():
        if key in AGE_GROUP_FIXES:
            entry = copy.deepcopy(entry)
            entry["building_age_group"] = list(AGE_GROUP_FIXES[key])
            new_key = "{}_{}_{}".format(
                key.split("_")[0],
                entry["building_age_group"],
                entry["construction_data"],
            )
            renamed[key] = new_key
            key = new_key
        fixed[key] = entry
    return fixed, renamed


def to_catalogue_layers(layers, mats):
    out = collections.OrderedDict()
    for i, layer in enumerate(layers):
        out[str(i)] = collections.OrderedDict(
            [
                ("thickness", _round(layer["d"])),
                (
                    "material",
                    collections.OrderedDict(
                        [("name", layer["m"]), ("material_id", mats.id(layer["m"]))]
                    ),
                ),
            ]
        )
    return out


def describe(layers):
    return " | ".join("{}:{:g}".format(layer["m"], layer["d"]) for layer in layers)


def merge_material_output(
    current: dict, baseline: dict, calibrated: dict, used: set[str]
) -> dict:
    """Apply calibration-owned changes to an existing shared material library.

    Shared dependencies must match the frozen records, allowing for the
    explicit corrections in the calibrated library. Generated records are
    owned by the calibration through their stable ID and name.
    """
    merged = dict(current)
    current_ids_by_name = collections.defaultdict(set)
    for material_id, record in current.items():
        if isinstance(record, dict):
            current_ids_by_name[record["name"]].add(material_id)

    for material_id, record in calibrated.items():
        name = record["name"]
        if material_id not in baseline:
            conflicting_ids = current_ids_by_name[name] - {material_id}
            if conflicting_ids or (
                material_id in current and current[material_id]["name"] != name
            ):
                raise ValueError(f"Generated material conflicts with existing record: {name}")
            merged[material_id] = record
            continue

        original = baseline[material_id]
        corrected = record != original
        if material_id not in used and not corrected:
            continue
        if material_id not in current or current[material_id] not in (original, record):
            raise ValueError(
                f"Shared material differs from the calibration baseline: {name} "
                f"({material_id}). Reconcile the material before regenerating."
            )
        if corrected:
            merged[material_id] = record

    return merged


def run(
    snapshot_path: Optional[Union[str, os.PathLike]] = None,
    out_dir: Union[str, os.PathLike] = ur.INPUTDATA,
    write: bool = True,
    report_dir: Optional[Union[str, os.PathLike]] = None,
) -> tuple[dict, dict, list, Materials]:
    """Calibrate from frozen inputs and optionally write the regenerated artifacts.

    The catalogue and material library are written to out_dir, the report to
    report_dir (default: ur.REPORT_DIR if out_dir is the TEASER input data,
    otherwise out_dir).
    """
    from teaser.data.dataclass import DataClass
    from teaser.data.utilities import ConstructionData

    if write and os.path.realpath(out_dir) == os.path.realpath(BASELINE_DIR):
        raise ValueError("Calibration outputs cannot overwrite the frozen baseline")
    snapshot = ur.load_snapshot(DEFAULT_SNAPSHOT if snapshot_path is None else snapshot_path)
    baseline_catalogue = os.path.join(BASELINE_DIR, "TypeElements_TABULA_DE.json")
    baseline_materials = os.path.join(BASELINE_DIR, "MaterialTemplates.json")
    with open(baseline_catalogue, encoding="utf-8") as file:
        catalogue = json.load(file, object_pairs_hook=collections.OrderedDict)
    with open(baseline_materials, encoding="utf-8") as file:
        templates = json.load(file, object_pairs_hook=collections.OrderedDict)
    original = copy.deepcopy(catalogue)
    original_materials = copy.deepcopy(templates)
    for record in templates.values():
        correction = MODERN_ASSUMPTIONS.get("material_corrections", {}).get(
            record["name"]
        )
        if correction:
            record["thermal_conduc"] = correction["thermal_conduc"]
    mats = Materials(templates)
    area_data = DataClass(
        ConstructionData.custom,
        custom_path_type_elements=baseline_catalogue,
        custom_path_material_templates=baseline_materials,
    )

    catalogue, renamed = fix_age_groups(catalogue)
    problems = ur.age_group_overlaps(catalogue)
    rows = ur.build_mapping(snapshot, catalogue, area_data=area_data)
    problems += ur.age_group_gaps(catalogue, rows)
    if problems:
        raise ValueError(f"Age group problems: {problems}")
    groups = collections.OrderedDict()
    for row in rows:
        row["code"] = row["slot_data_existing"].get("code")
        gid = (
            row["bldg_type"],
            row["tabula_class"],
            row["element_type"],
            row["variant"],
        )
        groups.setdefault(gid, {})[row["variant_tabula"]] = row

    results = collections.OrderedDict()  # key -> (layers, info, row)
    inherited_reversals = {}
    old_key = {v: k for k, v in renamed.items()}

    def u_before(key, r_s):
        entry = original[old_key.get(key, key)]
        return ur.u_value(entry["layer"], original_materials, r_s)

    # opaque elements: existing state first
    for gid, variants in groups.items():
        row = variants["001"]
        if row["element_type"] in ("Window", "Door"):
            continue
        key = row["key"]
        if key in results:
            prev = results[key][2]
            if (
                abs(prev["u_target"] - row["u_target"]) > 1e-9
                or prev["r_s"] != row["r_s"]
            ):
                raise ValueError(f"{key} mapped to different targets")
            continue
        layers0 = layers_from_catalogue(catalogue[key], original_materials)
        layers, info = calibrate_existing(row, layers0, mats)
        results[key] = (layers, info, row)

    for gid, variants in groups.items():
        std = variants["001"]
        if std["element_type"] in ("Window", "Door"):
            continue
        std_layers = results[std["key"]][0]
        std_u = uval(std_layers, mats, std["r_s"])
        for tabula_variant in ("002", "003"):
            row = variants[tabula_variant]
            key = row["key"]
            if row["r_s"] != std["r_s"]:
                raise ValueError(f"R_s differs for {key}")
            layers, info = build_refurbished(row, std_layers, std_u, mats)
            if key in results:
                prev_layers = results[key][0]
                if describe(prev_layers) != describe(layers):
                    raise ValueError(f"{key} built differently by two archetypes")
                continue
            results[key] = (layers, info, row)
        ordinary, advanced = variants["002"], variants["003"]
        if advanced["u_target"] > ordinary["u_target"]:
            inherited_reversals[advanced["key"]] = (
                f"TABULA advanced target {advanced['u_target']:.4f} exceeds "
                f"standard retrofit {ordinary['u_target']:.4f}"
            )

    # windows and doors: verify only
    for gid, variants in groups.items():
        for row in variants.values():
            if row["element_type"] in ("Window", "Door") and row["key"] not in results:
                layers = layers_from_catalogue(catalogue[row["key"]], original_materials)
                results[row["key"]] = (
                    layers,
                    {
                        "log": ["verified only"],
                        "flags": [],
                        "wls": None,
                        "d_ins_source": "",
                    },
                    row,
                )

    # write catalogue
    for key, (layers, info, row) in results.items():
        if row["element_type"] in ("Window", "Door"):
            continue
        catalogue[key]["layer"] = to_catalogue_layers(layers, mats)

    report = []
    for key, (layers, info, row) in results.items():
        u_after = ur.u_value(catalogue[key]["layer"], templates, row["r_s"])
        dev = u_after / row["u_target"] - 1
        flags = list(info["flags"])
        if abs(dev) > TOLERANCE and not any(
            f.startswith(("expected", "manual")) for f in flags
        ):
            flags.append(f"deviation > {TOLERANCE:.0%}")
        if abs(row["area_deviation"]) > ur.AREA_WARN:
            flags.append("area deviation {:+.1%}".format(row["area_deviation"]))
        if key in inherited_reversals:
            flags.append(inherited_reversals[key])
        report.append(
            collections.OrderedDict(
                [
                    ("key", key),
                    ("previous_key", old_key.get(key, "")),
                    ("building", "{}.{}".format(row["bldg_type"], row["tabula_class"])),
                    ("tabula_variant", row["variant_tabula"]),
                    ("slot", row["slot"]),
                    ("tabula_code", row["slot_data_existing"].get("code") or ""),
                    ("tabula_measure", row["slot_data"].get("code_measure") or ""),
                    ("measure_type", row["slot_data"].get("code_measuretype") or ""),
                    ("area_deviation", "{:+.4f}".format(row["area_deviation"])),
                    ("r_s", row["r_s"]),
                    ("u_target", "{:.4f}".format(row["u_target"])),
                    ("u_before", "{:.4f}".format(u_before(key, row["r_s"]))),
                    ("u_after", f"{u_after:.4f}"),
                    ("deviation", f"{dev:+.4f}"),
                    (
                        "insulation_wls",
                        "{:.3f}".format(info["wls"]) if info["wls"] else "",
                    ),
                    ("insulation_thickness_source", info["d_ins_source"]),
                    (
                        "nominal_insulation_thickness",
                        (
                            modern_spec(row)["nominal_thickness"]
                            if modern_spec(row)
                            else ""
                        ),
                    ),
                    ("changes", "; ".join(info["log"])),
                    ("flags", "; ".join(flags)),
                    ("group", deviation_groups(flags)),
                    ("layers", describe(layers)),
                ]
            )
        )
    report.sort(key=lambda r: r["key"])

    # Keep the entire shared baseline library and only the new records used
    # by the generated catalogue.
    used = {
        layer["material"]["material_id"]
        for entry in catalogue.values()
        for layer in entry["layer"].values()
    }
    for material_id in list(mats.new):
        if material_id not in used:
            del templates[material_id]
            del mats.new[material_id]

    if write:
        materials_output = os.path.join(out_dir, os.path.basename(ur.materials_path()))
        if os.path.exists(materials_output):
            published_materials = merge_material_output(
                ur.load_json(materials_output), original_materials, templates, used
            )
        else:
            published_materials = templates
        os.makedirs(out_dir, exist_ok=True)
        _write_json(
            os.path.join(out_dir, os.path.basename(ur.catalogue_path())), catalogue
        )
        _write_json(materials_output, published_materials)
        if report_dir is None:
            same = os.path.realpath(out_dir) == os.path.realpath(ur.INPUTDATA)
            report_dir = ur.REPORT_DIR if same else out_dir
        os.makedirs(report_dir, exist_ok=True)
        _write_report(report, mats, report_dir, snapshot)
    return catalogue, templates, report, mats


def _write_json(path, data):
    with open(path, "w", encoding="utf-8") as file:
        file.write(json.dumps(data, indent=4))
        file.write("\n")


REPORT_NAME = "TABULA_DE_calibration_report"

#: Causes of documented deviations from TABULA. A flag (prefix) assigns an
#: element to a group; an element can belong to several groups.
DEVIATION_GROUPS = collections.OrderedDict(
    [
        (
            "A",
            (
                "TABULA Replace arithmetic: TABULA computes U from the measure "
                "(and R_add) alone; TEASER keeps the layers that remain "
                "(slab, masonry, screed)",
                ("expected: Replace keeps the existing load-bearing layer",),
            ),
        ),
        (
            "B",
            (
                "TEASER layer decision: insulation on the other side of the slab "
                "or between masonry leaves is kept; outer masonry shell of a "
                "measure not modelled",
                (
                    "expected: insulation on other side of slab retained",
                    "expected: insulation inside the wall kept",
                    "expected: outer masonry shell of the measure not modelled",
                ),
            ),
        ),
        (
            "C",
            (
                "TABULA retrofit worse than the existing state: the existing "
                "construction is kept (never worse)",
                ("expected: never worse",),
            ),
        ),
        (
            "D",
            (
                "TABULA U not reachable with the described layers within the "
                "plausibility bounds",
                ("manual:",),
            ),
        ),
        (
            "E",
            (
                "Core insulation replaces the air layer of a cavity wall; "
                "TABULA keeps the air-layer resistance",
                ("expected: core insulation replaces air layer",),
            ),
        ),
    ]
)


def deviation_groups(flags):
    """Return the deviation groups (e.g. "A, B") of a list of flags."""
    return ", ".join(
        group
        for group, (_text, prefixes) in DEVIATION_GROUPS.items()
        if any(flag.startswith(prefixes) for flag in flags)
    )


def _write_report(report, mats, out_dir, snapshot):
    path_csv = os.path.join(out_dir, REPORT_NAME + ".csv")
    with open(path_csv, "w", encoding="utf-8", newline="") as file:
        writer = csv.DictWriter(
            file, fieldnames=list(report[0].keys()), lineterminator="\n"
        )
        writer.writeheader()
        writer.writerows(report)

    devs = [abs(float(r["deviation"])) for r in report]
    opaque_devs = [
        abs(float(r["deviation"]))
        for r in report
        if not r["key"].startswith(("Window_", "Door_"))
    ]
    lines = [
        "# TABULA DE type elements: calibration report",
        "",
        (
            "Generated by `scripts/tabula_de_calibration/calibrate_tabula_de.py` "
            "(issue #850). Do not edit by hand."
        ),
        "",
        "- TABULA snapshot: retrieved {} ({})".format(
            snapshot["header"]["retrieval_date"], snapshot["header"]["source"]
        ),
        (
            f"- TEASER baseline: commit `{BASELINE_COMMIT}`. The Before column "
            "uses the baseline layers and material data with the same surface "
            "resistance as the regenerated value."
        ),
        (
            "- U = 1 / (R_s + sum(d/lambda)); R_s 0.17 (walls, windows, doors, flat roofs, "
            "most floors on soil), 0.21 (pitched roofs, ceilings to unheated attics), "
            "0.34 (floors to unheated cellars and soil floors sharing a cellar construction)"
        ),
        f"- Elements: {len(report)}; max. |deviation| {max(devs):.1%}; elements within +-{TOLERANCE:.0%}: {sum(d <= TOLERANCE for d in devs)}",
        f"- Opaque elements (walls, roofs, floors) within +-{TOLERANCE:.0%}: "
        f"{sum(d <= TOLERANCE for d in opaque_devs)} of {len(opaque_devs)}",
        "",
        (
            "- Existing insulation with a TABULA thickness: conductivity fitted "
            f"continuously at that thickness, bounded to {EXISTING_LAMBDA_MIN}-"
            f"{EXISTING_LAMBDA_MAX} W/(m K) (records tabula_de_insulation_existing_*); "
            "TABULA specifies no conductivity for existing insulation."
        ),
        (
            "- Modern constructions: nominal insulation thickness and WLS from "
            "`TABULA_DE_construction_assumptions.json` (IWU 2015, Gas variants). "
            "Homogeneous layers keep the specified WLS and fit thickness; pitched "
            "roofs keep nominal thickness and fit bounded equivalent conductivity."
        ),
        (
            "- Bituminous felt: lambda 0.17 W/(m K), DIN 4108-4:2020-11, "
            "table 1, rows 7.3.1/7.3.2 (source URL in the assumptions file)."
        ),
        (
            "- Pitched roof measures clear only the designated cavity layer. For "
            "the named solid infills, this removes their thermal mass in line with "
            "the assumed cavity clearance. Advanced cellar insulation is installed "
            "below the slab and preserves insulation above it. This can yield lower "
            "U-values than TABULA's replacement target."
        ),
        "",
        "## Calibration material records",
        "",
        "| name | lambda W/(m K) | density kg/m3 | heat capacity kJ/(kg K) |",
        "|---|---|---|---|",
    ]
    for record in sorted(mats.templates.values(), key=lambda record: record["name"]):
        if not record["name"].startswith("tabula_de_"):
            continue
        lines.append(
            "| {} | {} | {} | {} |".format(
                record["name"],
                record["thermal_conduc"],
                record["density"],
                record["heat_capac"],
            )
        )
    lines += [
        "",
        (
            "Equivalent records (`tabula_de_equivalent_*`): inhomogeneous layers "
            f"(insulation between rafters / in timber frame) with {TIMBER_SHARE:.0%} timber "
            f"(density {TIMBER_DENSITY:g} kg/m3, heat capacity {TIMBER_HEAT_CAPAC:g} kJ/(kg K)) and insulation WLS 035; "
            "density area-weighted, heat capacity mass-weighted; conductivity "
            "calibrated to the TABULA U-value with the TABULA thickness. "
            f"Admissible equivalent lambda: {EQUIVALENT_LAMBDA_MIN} to "
            f"{EQUIVALENT_LAMBDA_MAX} W/(m K). These are conservative assembly "
            "plausibility bounds, not a detailed thermal-bridge calculation; "
            "the timber fraction is an assumption for thermal mass. Modern "
            "roofs additionally obey the series/parallel mixture bounds "
            f"using timber lambda {TIMBER_THERMAL_CONDUC} W/(m K)."
        ),
        "",
    ]
    lines += [
        "## Deviation groups",
        "",
        "Every element outside +-{:.0%} is assigned to at least one group. "
        "Groups A, C and D occur with layers as described by TABULA; B and E "
        "are TEASER layer decisions.".format(TOLERANCE),
        "",
        "| group | cause | flagged elements | outside +-{:.0%} |".format(TOLERANCE),
        "|---|---|---|---|",
    ]
    for group, (text, _prefixes) in DEVIATION_GROUPS.items():
        members = [r for r in report if group in r["group"].split(", ")]
        outside = [r for r in members if abs(float(r["deviation"])) > TOLERANCE]
        lines.append(
            "| {} | {} | {} | {} |".format(group, text, len(members), len(outside))
        )
    flagged = [r for r in report if r["flags"]]
    lines += [
        "",
        "## Flagged elements",
        "",
        "| key | target | after | dev. | group | flags |",
        "|---|---|---|---|---|---|",
    ]
    for r in flagged:
        lines.append(
            "| {} | {} | {} | {:+.1%} | {} | {} |".format(
                r["key"],
                r["u_target"],
                r["u_after"],
                float(r["deviation"]),
                r["group"],
                r["flags"],
            )
        )
    lines += [
        "",
        "## All elements",
        "",
        "| key | building | var. | slot | target | before | after | dev. | changes |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for r in report:
        lines.append(
            "| {} | {} | {} | {} | {} | {} | {} | {:+.1%} | {} |".format(
                r["key"],
                r["building"],
                r["tabula_variant"],
                r["slot"],
                r["u_target"],
                r["u_before"],
                r["u_after"],
                float(r["deviation"]),
                r["changes"],
            )
        )
    with open(
        os.path.join(out_dir, REPORT_NAME + ".md"), "w", encoding="utf-8"
    ) as file:
        file.write("\n".join(lines) + "\n")


if __name__ == "__main__":
    run()
