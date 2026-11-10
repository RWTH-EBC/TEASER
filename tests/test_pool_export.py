"""Export of pool records for thermal zones with arbitrary names.

Every zone with pools gets its own ``<Zone>_DataBase`` package holding one
record per pool, and the Multizone model takes ``use_pools``, ``nPools`` and
``poolParam`` from each zone's own pools.
"""

import os
import re

import pytest

from teaser.project import Project

PRJ_NAME = "PoolExportTest"
BLDG_NAME = "SwimmingFacility"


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
    return [re.sub(r"\s+", "", e) for e in entries]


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
    moved.name = "Teaching_pool"

    prj.used_library_calc = "AixLib"
    prj.number_of_elements_calc = 4
    prj.calc_all_buildings()

    path = str(tmp_path_factory.mktemp("export"))
    prj.export_aixlib(path=path)
    return bldg, os.path.join(path, PRJ_NAME)


def _db_path(prj_path):
    return os.path.join(prj_path, BLDG_NAME, BLDG_NAME + "_DataBase")


def test_each_pool_zone_has_its_own_package(exported_project):
    """Each pool zone gets a <Zone>_DataBase package with its records."""
    bldg, prj_path = exported_project
    db = _db_path(prj_path)
    for zone in bldg.thermal_zones[:2]:
        (pool,) = zone.pools
        pool_db = os.path.join(db, zone.name + "_DataBase")
        record = zone.name + "_" + pool.name

        assert sorted(os.listdir(pool_db)) == sorted(
            ["package.mo", "package.order", record + ".mo"])

        with open(os.path.join(pool_db, "package.mo")) as f:
            package = f.read()
        assert "within {}.{}.{}_DataBase;".format(
            PRJ_NAME, BLDG_NAME, BLDG_NAME) in package
        assert "package {}_DataBase".format(zone.name) in package

        with open(os.path.join(pool_db, "package.order")) as f:
            assert f.read().split() == [record]

        with open(os.path.join(pool_db, record + ".mo")) as f:
            text = f.read()
        assert "within {}.{}.{}_DataBase.{}_DataBase;".format(
            PRJ_NAME, BLDG_NAME, BLDG_NAME, zone.name) in text
        assert re.search(r"^record {} ".format(record), text, re.M)
        assert text.rstrip().endswith("end {};".format(record))


def test_zone_package_order_lists_pool_packages(exported_project):
    """The zone database lists each pool package before its zone record."""
    bldg, prj_path = exported_project
    with open(os.path.join(_db_path(prj_path), "package.order")) as f:
        order = f.read().split()

    expected = []
    for zone in bldg.thermal_zones:
        if zone.pools:
            expected.append(zone.name + "_DataBase")
        expected.append(BLDG_NAME + "_" + zone.name)
    assert order == expected


def test_zones_without_pools_have_no_pool_package(exported_project):
    """Zones without pools get no pool package."""
    bldg, prj_path = exported_project
    entries = os.listdir(_db_path(prj_path))
    for zone in bldg.thermal_zones[2:]:
        assert not zone.pools
        assert zone.name + "_DataBase" not in entries


def test_multizone_parameters_follow_each_zones_pools(exported_project):
    """use_pools, nPools and poolParam come from each zone's own pools."""
    bldg, prj_path = exported_project
    with open(os.path.join(prj_path, BLDG_NAME, BLDG_NAME + ".mo")) as f:
        model = f.read()

    zones = bldg.thermal_zones
    assert _array_entries(model, "use_pools") == [
        "true" if z.pools else "false" for z in zones]
    assert _array_entries(model, "nPools") == [
        str(len(z.pools)) if z.pools else "1" for z in zones]

    pool_param = _array_entries(model, "poolParam")
    for zone, entry in zip(zones, pool_param):
        if zone.pools:
            (pool,) = zone.pools
            assert entry == "{{{}_DataBase.{}_DataBase.{}_{}()}}".format(
                BLDG_NAME, zone.name, zone.name, pool.name)
        else:
            assert entry == "{AixLib.DataBase.Pools.IndoorSwimmingPoolDummy()}"

    assert len(_array_entries(model, "poolWallParam")) == len(zones)


def test_no_hard_coded_hall_name_in_export(exported_project):
    """No exported file refers to the old fixed zone name."""
    _, prj_path = exported_project
    for root, _, files in os.walk(prj_path):
        for name in files:
            if name.endswith((".mo", ".order")):
                with open(os.path.join(root, name)) as f:
                    assert "Swimming_hall" not in f.read(), name
