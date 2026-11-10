"""
Created November 2026

@author: TEASER Development Team
"""

import os
import re

import pytest

from teaser.data.output import modelica_output
from teaser.project import Project

PRJ_NAME = "PoolExportTest"
BLDG_NAME = "SwimmingFacility"
# Pool record expected for each renamed zone; the space in the pool name
# "Teaching pool" must not reach the Modelica name
RECORDS = {
    "Swimmer_area": "Swimmer_area_Swimmer_pool",
    "Teaching_pool_hall": "Teaching_pool_hall_Teachingpool",
}


def _array_entries(text, name):
    """Return the entries of a ``name={...}`` array in the Multizone model.

    Nested braces are kept inside their entry, so ``poolParam`` yields one
    string per zone.
    """
    start = re.search(r"\b" + name + r"\s*=\s*\{", text).end()
    depth, entry, entries = 0, "", []
    for char in text[start:]:
        if char == "{":
            depth += 1
        elif char == "}":
            if depth == 0:
                break
            depth -= 1
        if char == "," and depth == 0:
            entries.append(entry.strip())
            entry = ""
        else:
            entry += char
    entries.append(entry.strip())
    return [re.sub(r"\s+", "", entry) for entry in entries]


@pytest.fixture(scope="module")
def exported_project(tmp_path_factory):
    """Export a swimming facility with two renamed pool zones, one pool each."""
    prj = Project()
    prj.name = PRJ_NAME
    prj.add_non_residential(
        construction_data="iwu_heavy",
        geometry_data="swimming_facility",
        name=BLDG_NAME,
        year_of_construction=1980,
        number_of_floors=2,
        height_of_floors=3.5,
        net_leased_area=412.5,
        with_ahu=True,
        internal_gains_mode=3,
    )
    bldg = prj.buildings[0]
    hall, second = bldg.thermal_zones[0], bldg.thermal_zones[1]
    assert len(hall.pools) == 2

    hall.name = "Swimmer_area"
    second.name = "Teaching_pool_hall"
    moved = hall.pools.pop()
    moved.parent = second
    moved.name = "Teaching pool"
    hall.pools[0].name = "Swimmer_pool"

    prj.used_library_calc = "AixLib"
    prj.number_of_elements_calc = 4
    prj.calc_all_buildings()

    path = str(tmp_path_factory.mktemp("export"))
    prj.export_aixlib(path=path)
    return bldg, os.path.join(path, PRJ_NAME)


def _db_path(prj_path):
    return os.path.join(prj_path, BLDG_NAME, BLDG_NAME + "_DataBase")


class Test_pool_export(object):
    """Unit Tests for the export of pool records"""

    def test_each_pool_zone_has_its_own_package(self, exported_project):
        """Each pool zone gets a <Zone>_DataBase package with its record."""
        _, prj_path = exported_project
        db = _db_path(prj_path)
        for zone_name, record in RECORDS.items():
            pool_db = os.path.join(db, zone_name + "_DataBase")

            assert sorted(os.listdir(pool_db)) == sorted(
                ["package.mo", "package.order", record + ".mo"])

            with open(os.path.join(pool_db, "package.mo")) as f:
                package = f.read()
            assert "within {}.{}.{}_DataBase;".format(
                PRJ_NAME, BLDG_NAME, BLDG_NAME) in package
            assert "package {}_DataBase".format(zone_name) in package

            with open(os.path.join(pool_db, "package.order")) as f:
                assert f.read().split() == [record]

            with open(os.path.join(pool_db, record + ".mo")) as f:
                text = f.read()
            assert "within {}.{}.{}_DataBase.{}_DataBase;".format(
                PRJ_NAME, BLDG_NAME, BLDG_NAME, zone_name) in text
            assert re.search(r"^record {} ".format(record), text, re.M)
            assert text.rstrip().endswith("end {};".format(record))

    def test_zone_package_order_lists_pool_packages(self, exported_project):
        """The zone database lists each pool package before its zone record."""
        bldg, prj_path = exported_project
        with open(os.path.join(_db_path(prj_path), "package.order")) as f:
            order = f.read().split()

        expected = []
        for zone in bldg.thermal_zones:
            if zone.name in RECORDS:
                expected.append(zone.name + "_DataBase")
            expected.append(BLDG_NAME + "_" + zone.name)
        assert order == expected

    def test_package_order_without_pool_packages(
            self, exported_project, tmp_path):
        """Exports that create no pool packages do not list them."""
        bldg, _ = exported_project
        modelica_output.create_package_order(
            path=str(tmp_path),
            package_list=bldg.thermal_zones,
            addition=BLDG_NAME + "_")
        with open(os.path.join(str(tmp_path), "package.order")) as f:
            order = f.read().split()

        assert order == [BLDG_NAME + "_" + z.name for z in bldg.thermal_zones]

    def test_zones_without_pools_have_no_pool_package(self, exported_project):
        """Zones without pools get no pool package."""
        bldg, prj_path = exported_project
        entries = os.listdir(_db_path(prj_path))
        for zone in bldg.thermal_zones[2:]:
            assert not zone.pools
            assert zone.name + "_DataBase" not in entries

    def test_multizone_parameters_follow_each_zones_pools(
            self, exported_project):
        """use_pools, nPools and poolParam come from each zone's own pools."""
        bldg, prj_path = exported_project
        with open(os.path.join(prj_path, BLDG_NAME, BLDG_NAME + ".mo")) as f:
            model = f.read()

        zones = bldg.thermal_zones
        assert _array_entries(model, "use_pools") == [
            "true" if z.name in RECORDS else "false" for z in zones]
        assert _array_entries(model, "nPools") == ["1" for z in zones]

        pool_param = _array_entries(model, "poolParam")
        for zone, entry in zip(zones, pool_param):
            if zone.name in RECORDS:
                assert entry == "{{{}_DataBase.{}_DataBase.{}()}}".format(
                    BLDG_NAME, zone.name, RECORDS[zone.name])
            else:
                assert entry == \
                    "{AixLib.DataBase.Pools.IndoorSwimmingPoolDummy()}"

        assert len(_array_entries(model, "poolWallParam")) == len(zones)

    def test_no_hard_coded_hall_name_in_export(self, exported_project):
        """No exported file refers to the old fixed zone name."""
        _, prj_path = exported_project
        for root, _, files in os.walk(prj_path):
            for name in files:
                if name.endswith((".mo", ".order")):
                    with open(os.path.join(root, name)) as f:
                        assert "Swimming_hall" not in f.read(), name
