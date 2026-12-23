"""Tests for the layer order of the KfW type elements."""

import json
from pathlib import Path

import pytest

import teaser

KFW_STANDARDS = ["kfw_40", "kfw_55", "kfw_70", "kfw_85", "kfw_100"]

# Materials allowed as the innermost layer, which faces the zone
INNER_FINISHES = {
    "OuterWall": {"plasterboard", "gypsum_fiberboard", "lime_gypsum_plaster"},
    "Rooftop": {"plasterboard", "spruce"},
    "GroundFloor": {"parquet"},
    "Floor": {"cement_floating_screed_2_bottom"},
}


@pytest.fixture(scope="module")
def type_elements():
    path = (Path(teaser.__file__).parent / "data" / "input" / "inputdata"
            / "TypeElements_KFW.json")
    with open(path, encoding="utf-8") as file:
        return json.load(file)


def _layers(type_elements, element, standard):
    """Return (material name, thickness) of all layers, starting at layer 0."""
    layers = type_elements[f"{element}_[2016, 2100]_{standard}"]["layer"]
    # Layers are loaded in file order, so it has to match the layer ids
    assert list(layers) == [str(i) for i in range(len(layers))]
    return [(layer["material"]["name"], layer["thickness"])
            for layer in layers.values()]


@pytest.mark.parametrize("standard", KFW_STANDARDS)
@pytest.mark.parametrize("element", INNER_FINISHES)
def test_layer_0_is_inner_side(type_elements, element, standard):
    """TEASER expects layer 0 on the inner side of the building element."""
    material, _ = _layers(type_elements, element, standard)[0]
    assert material in INNER_FINISHES[element]


@pytest.mark.parametrize("standard", KFW_STANDARDS)
def test_floor_is_reversed_ceiling(type_elements, standard):
    """Floor and ceiling are the same construction seen from both sides."""
    floor = _layers(type_elements, "Floor", standard)
    ceiling = _layers(type_elements, "Ceiling", standard)
    assert floor == ceiling[::-1]
