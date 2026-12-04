import json
from pathlib import Path

import pytest

from teaser.data.input.tabula_de_calibration import calibrate_tabula_de as cal
from teaser.data.input.tabula_de_calibration import ureference as ur


@pytest.fixture(scope="module")
def regenerated(tmp_path_factory: pytest.TempPathFactory) -> Path:
    output = tmp_path_factory.mktemp("tabula-de-calibration")
    cal.run(out_dir=output)
    return output


@pytest.mark.parametrize(
    "filename",
    [
        "TypeElements_TABULA_DE.json",
        "MaterialTemplates.json",
        "TABULA_DE_calibration_report.csv",
        "TABULA_DE_calibration_report.md",
    ],
)
def test_frozen_baseline_reproduces_shipped_artifacts(
    regenerated: Path, filename: str
) -> None:
    assert (regenerated / filename).read_bytes() == (
        Path(ur.INPUTDATA) / filename
    ).read_bytes()


def test_regeneration_preserves_unrelated_shared_materials(
    regenerated: Path, tmp_path: Path
) -> None:
    filename = "MaterialTemplates.json"
    materials = ur.load_json(regenerated / filename)
    catalogue = ur.load_json(regenerated / "TypeElements_TABULA_DE.json")
    used = {
        layer["material"]["material_id"]
        for element in catalogue.values()
        for layer in element["layer"].values()
    }
    unused_id = next(material_id for material_id in materials if material_id not in used)
    felt_id = next(
        material_id
        for material_id, record in materials.items()
        if record["name"] == "bituminized_felt_2"
    )
    existing = dict(materials)
    existing[unused_id] = dict(materials[unused_id], thermal_conduc=0.1234)
    existing[felt_id] = dict(materials[felt_id], thermal_conduc=5.0)
    existing["custom-id"] = dict(materials[unused_id], name="custom material")
    path = tmp_path / filename
    path.write_text(json.dumps(existing), encoding="utf-8")

    cal.run(out_dir=tmp_path)

    expected = dict(materials)
    expected[unused_id] = existing[unused_id]
    expected["custom-id"] = existing["custom-id"]
    assert ur.load_json(path) == expected


def test_regeneration_rejects_conflicting_shared_dependency(
    regenerated: Path, tmp_path: Path
) -> None:
    filename = "MaterialTemplates.json"
    materials = ur.load_json(regenerated / filename)
    concrete = next(
        record for record in materials.values() if record["name"] == "concrete"
    )
    concrete["thermal_conduc"] = 2.5
    existing = json.dumps(materials)
    path = tmp_path / filename
    path.write_text(existing, encoding="utf-8")

    with pytest.raises(
        ValueError, match="Shared material differs from the calibration baseline: concrete"
    ):
        cal.run(out_dir=tmp_path)

    assert list(tmp_path.iterdir()) == [path]
    assert path.read_text(encoding="utf-8") == existing


def test_cellar_retrofit_preserves_insulation_above_slab(regenerated: Path) -> None:
    catalogue = ur.load_json(regenerated / "TypeElements_TABULA_DE.json")
    existing_entry = catalogue["GroundFloor_[1995, 2001]_tabula_de_standard_1_SFH"]
    advanced_entry = catalogue["GroundFloor_[1995, 2001]_tabula_de_adv_retrofit_1_SFH"]
    existing = list(existing_entry["layer"].values())
    advanced = list(advanced_entry["layer"].values())
    assert advanced[:3] == existing[:3]
    assert advanced[3]["material"]["name"] == "EPS_perimeter_insulation_top_layer"
    assert advanced[3]["thickness"] == pytest.approx(0.20)
    assert advanced[4:] == existing[3:]


def test_pitched_roof_retrofit_clears_documented_infill(regenerated: Path) -> None:
    catalogue = ur.load_json(regenerated / "TypeElements_TABULA_DE.json")
    existing_entry = catalogue["Rooftop_[1949, 1957]_tabula_de_standard_1_SFH"]
    standard_entry = catalogue["Rooftop_[1949, 1957]_tabula_de_retrofit_1_SFH"]
    existing = list(existing_entry["layer"].values())
    standard = list(standard_entry["layer"].values())
    assert existing[1]["material"]["name"] == "slag_and_GGBFS_concrete_1000"
    assert standard[0] == existing[0]
    assert standard[2:] == existing[2:]
    assert standard[1]["material"]["name"].startswith("tabula_de_equivalent_rafter_")
    assert standard[1]["thickness"] == pytest.approx(0.12)
