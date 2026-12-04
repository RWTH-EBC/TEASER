# created April 2017
# by TEASER Development Team
import teaser.data.utilities as datahandling
from teaser.logic.archetypebuildings.residential import Residential
from teaser.logic.buildingobjects.useconditions import UseConditions as UseCond
from teaser.logic.buildingobjects.buildingphysics.ceiling import Ceiling
from teaser.logic.buildingobjects.buildingphysics.floor import Floor
from teaser.logic.buildingobjects.buildingphysics.groundfloor import GroundFloor
from teaser.logic.buildingobjects.buildingphysics.innerwall import InnerWall
from teaser.logic.buildingobjects.buildingphysics.outerwall import OuterWall
from teaser.logic.buildingobjects.buildingphysics.rooftop import Rooftop
from teaser.logic.buildingobjects.buildingphysics.window import Window
from teaser.logic.buildingobjects.buildingphysics.door import Door
from teaser.logic.buildingobjects.thermalzone import ThermalZone


class SingleFamilyHouse(Residential):
    """Archetype for German TABULA Single Family House.

    This is an archetype building for german single family house according to
    TABULA building typology (http://webtool.building-typology.eu/#bm). As
    TABULA defines one reference building, whereas TEASER wants to provide a
    methodology to generate individual building information, this archetype
    underlies some assumptions. The made assumptions are explained in the
    following:

    Each building has four orientations for outer walls and windows (north,
    east, south and west), two orientations for rooftops (south and north), with
    tilt of 35 degree and one orientation for ground floors and one door (
    default
    orientation is west). The area of each surface is calculated using the
    product of the given net_leased_area and specific estimation factors. These
    estimation factors where build by dividing the given 'surface area' by the
    'reference floor area' in TABULA. The estimation factors are calculated for
    each building period ('construction year class'). Please note that the
    number and height of the floors given in TEASER does not have any effect on
    the surface area for heat transmission, but is only used to calculate the
    interior wall area, which is not specified in TABULA at all. Further, TABULA
    does not specify any specific user profile, by default the SingleFamilyHouse
    class has exactly one usage zone, which is 'Living'. The constructions of
    the type elements
    ('teaser.data.input.inputdata.TypeElements_TABULA_DE.json') are
    calibrated against the U-values of the TABULA WebTool
    (scripts/tabula_de_calibration in the TEASER repository, issue #850).
    The layers follow the construction descriptions of the TABULA typology
    brochure. Existing
    insulation keeps the TABULA thickness; its conductivity, which TABULA
    does not specify, is fitted within 0.035-0.050 W/(m K). Uninsulated
    constructions use typical materials of the period and a fine-tuned
    load-bearing layer (+-20 %). Inhomogeneous layers (insulation between
    rafters, timber frame) use equivalent conductivities bounded to
    0.035-0.08 W/(m K). For 2010+ constructions the building-specific
    brochure sheets supply nominal thicknesses and WLS. The additional
    resistance of adjacent unheated spaces (TABULA R_add, cellar ceilings and
    ceilings to unheated attics) is modelled as an outermost layer. The
    refurbishment states apply the TABULA measures (WLS 035, wall measures
    with external render) to the existing layers: a measure replaces existing
    insulation at the measure location and is added otherwise. Cellar
    underside measures preserve insulation above the slab. Pitched roof
    measures clear the designated rafter cavity, including historic infill
    where applicable, and retain the other roof layers. Refurbishment is
    never worse than the existing state. The U-value is evaluated with
    combined constant surface resistances: 0.17 (m2*K)/W for outer walls,
    windows, flat roofs, doors and floors on soil; 0.34 (m2*K)/W for floors
    to unheated cellars (and floors on soil whose construction TABULA also
    uses above a cellar) and 0.21 (m2*K)/W for pitched roofs and ceilings to
    unheated attics. The report
    'scripts/tabula_de_calibration/report/TABULA_DE_calibration_report.md'
    lists the U-value of every element and the remaining deviations.

    Parameters
    ----------

    parent: Project()
        The parent class of this object, the Project the Building belongs to.
        Allows for better control of hierarchical structures. If not None it
        adds this Building instance to Project.buildings.
        (default: None)
    name : str
        Individual name
    year_of_construction : int
        Year of first construction
    height_of_floors : float [m]
        Average height of the buildings' floors
    number_of_floors : int
        Number of building's floors above ground
    net_leased_area : float [m2]
        Total net leased area of building. This is area is NOT the footprint
        of a building
    with_ahu : Boolean
        If set to True, an empty instance of BuildingAHU is instantiated and
        assigned to attribute central_ahu. This instance holds information for
        central Air Handling units. Default is False.
    internal_gains_mode: int [1, 2, 3]
        mode for the internal gains calculation done in AixLib:

        1. Temperature and activity degree dependent heat flux calculation for persons. The
           calculation is based on  SIA 2024 (default)
        2. Temperature and activity degree independent heat flux calculation for persons, the max.
           heatflowrate is prescribed by the parameter
           fixed_heat_flow_rate_persons.
        3. Temperature and activity degree dependent calculation with
           consideration of moisture and co2. The moisture calculation is
           based on SIA 2024 (2015) and regards persons and non-persons, the co2 calculation is based on
           Engineering ToolBox (2004) and regards only persons.
    inner_wall_approximation_approach : str
        'teaser_default' (default) sets length of inner walls = typical
            length * height of floors + 2 * typical width * height of floors
        'typical_minus_outer' sets length of inner walls = 2 * typical
            length * height of floors + 2 * typical width * height of floors
            - length of outer or interzonal walls
        'typical_minus_outer_extended' like 'typical_minus_outer', but also
            considers that
            a) a non-complete "average room" reduces its circumference
              proportional to the square root of the area
            b) rooftops, windows and ground floors (= walls with border to
                soil) may have a vertical share

    construction_data : str
        Construction type of used wall constructions default is "existing
        state"

        - existing state:
          construction of walls according to existing state in TABULA
        - usual refurbishment:
          construction of walls according to usual refurbishment in TABULA
        - advanced refurbishment:
          construction of walls according to advanced refurbishment in
          TABULA

"""

    def __init__(
        self,
        parent,
        name=None,
        year_of_construction=None,
        number_of_floors=None,
        height_of_floors=None,
        net_leased_area=None,
        with_ahu=False,
        internal_gains_mode=1,
        inner_wall_approximation_approach='teaser_default',
        construction_data=None,
    ):

        super(SingleFamilyHouse, self).__init__(
            parent,
            name,
            year_of_construction,
            net_leased_area,
            with_ahu,
            internal_gains_mode,
            inner_wall_approximation_approach
        )

        self.construction_data = construction_data
        self.number_of_floors = number_of_floors
        self.height_of_floors = height_of_floors

        if self.construction_data.is_kfw():
            self._construction_data_1 = self.construction_data.value
            self._construction_data_2 = self.construction_data.value
        else:
            self._construction_data_1 = self.construction_data.value + "_1_SFH"
            self._construction_data_2 = self.construction_data.value + "_2_SFH"

        self.zone_area_factors = {"SingleDwelling": [1, "Living"]}

        self._outer_wall_names_1 = {
            "ExteriorFacadeNorth_1": [90.0, 0.0],
            "ExteriorFacadeEast_1": [90.0, 90.0],
            "ExteriorFacadeSouth_1": [90.0, 180.0],
            "ExteriorFacadeWest_1": [90.0, 270.0],
        }

        self._outer_wall_names_2 = {
            "ExteriorFacadeNorth_2": [90.0, 0.0],
            "ExteriorFacadeEast_2": [90.0, 90.0],
            "ExteriorFacadeSouth_2": [90.0, 180.0],
            "ExteriorFacadeWest_2": [90.0, 270.0],
        }

        self.roof_names_1 = {
            "RooftopNorth_1": [35.0, 0.0],
            "RooftopSouth_1": [35.0, 90.0],
        }

        self.roof_names_2 = {
            "RooftopNorth_2": [35.0, 0.0],
            "RooftopSouth_2": [35.0, 90.0],
        }

        self.ground_floor_names_1 = {"GroundFloor_1": [0, -2]}

        self.ground_floor_names_2 = {"GroundFloor_2": [0, -2]}

        self.door_names = {"Door": [90.0, 270]}

        self.window_names_1 = {
            "WindowFacadeNorth_1": [90.0, 0.0],
            "WindowFacadeEast_1": [90.0, 90.0],
            "WindowFacadeSouth_1": [90.0, 180.0],
            "WindowFacadeWest_1": [90.0, 270.0],
        }
        self.window_names_2 = {
            "WindowFacadeNorth_2": [90.0, 0.0],
            "WindowFacadeEast_2": [90.0, 90.0],
            "WindowFacadeSouth_2": [90.0, 180.0],
            "WindowFacadeWest_2": [90.0, 270.0],
        }

        # [tilt, orientation]

        self.inner_wall_names = {"InnerWall": [90.0, 0.0]}

        self.ceiling_names = {"Ceiling": [0.0, -1]}

        self.floor_names = {"Floor": [0.0, -2]}

        # Rooftop1, Rooftop2, Wall1, Wall2, GroundFloor1, GroundFloor2,
        # Window1, Window2, Door
        # Area/ReferenceFloorArea
        self.facade_estimation_factors = {
            (0, 1859): {
                "rt1": 0.613,
                "rt2": 0.0,
                "ow1": 0.7753,
                "ow2": 0.0,
                "gf1": 0.0,
                "gf2": 0.3904,
                "win1": 0.1315,
                "win2": 0.0,
                "door": 0.009,
            },
            (1860, 1918): {
                "rt1": 0.585,
                "rt2": 0.0,
                "ow1": 1.366,
                "ow2": 0.0,
                "gf1": 0.3211,
                "gf2": 0.2303,
                "win1": 0.157,
                "win2": 0.0,
                "door": 0.014,
            },
            (1919, 1948): {
                "rt1": 0.7063,
                "rt2": 0.0,
                "ow1": 0.7766,
                "ow2": 0.0,
                "gf1": 0.47822,
                "gf2": 0.0,
                "win1": 0.173,
                "win2": 0.0,
                "door": 0.0066,
            },
            (1949, 1957): {
                "rt1": 1.13,
                "rt2": 0.0,
                "ow1": 1.0613,
                "ow2": 0.0,
                "gf1": 0.559,
                "gf2": 0.161,
                "win1": 0.166,
                "win2": 0.0,
                "door": 0.018,
            },
            (1958, 1968): {
                "rt1": 1.396,
                "rt2": 0.0,
                "ow1": 1.167,
                "ow2": 0.072,
                "gf1": 0.957,
                "gf2": 0.0,
                "win1": 0.224,
                "win2": 0.0,
                "door": 0.017,
            },
            (1969, 1978): {
                "rt1": 1.05838,
                "rt2": 0.0,
                "ow1": 1.0266,
                "ow2": 0.0,
                "gf1": 0.4526,
                "gf2": 0.4277,
                "win1": 0.1977,
                "win2": 0.0,
                "door": 0.01156,
            },
            (1979, 1983): {
                "rt1": 0.46667,
                "rt2": 0.0,
                "ow1": 0.738,
                "ow2": 0.0,
                "gf1": 0.386,
                "gf2": 0.0,
                "win1": 0.125,
                "win2": 0.0,
                "door": 0.00926,
            },
            (1984, 1994): {
                "rt1": 0.8213,
                "rt2": 0.0,
                "ow1": 1.409,
                "ow2": 0.0,
                "gf1": 0.502,
                "gf2": 0.0,
                "win1": 0.198,
                "win2": 0.0,
                "door": 0.01333,
            },
            (1995, 2001): {
                "rt1": 0.947,
                "rt2": 0.0,
                "ow1": 1.038,
                "ow2": 0.0,
                "gf1": 0.691,
                "gf2": 0.0,
                "win1": 0.266,
                "win2": 0.0,
                "door": 0.016,
            },
            (2002, 2009): {
                "rt1": 0.58435,
                "rt2": 0.0,
                "ow1": 1.285,
                "ow2": 0.0,
                "gf1": 0.543,
                "gf2": 0.0,
                "win1": 0.1925,
                "win2": 0.0,
                "door": 0.0136,
            },
            (2010, 2015): {
                "rt1": 0.70535,
                "rt2": 0.0,
                "ow1": 1.217,
                "ow2": 0.0,
                "gf1": 0.57647,
                "gf2": 0.0,
                "win1": 0.2246,
                "win2": 0.0,
                "door": 0.014,
            },
            (2016, 2100): {
                "rt1": 0.70535,
                "rt2": 0.0,
                "ow1": 1.217,
                "ow2": 0.0,
                "gf1": 0.57647,
                "gf2": 0.0,
                "win1": 0.2246,
                "win2": 0.0,
                "door": 0.014,
            },
        }

        self.building_age_group = None

        if self.with_ahu is True:
            self.central_ahu.temperature_profile = (
                7 * [293.15] + 12 * [295.15] + 5 * [293.15]
            )
            self.central_ahu.min_relative_humidity_profile = 24 * [0.45]
            self.central_ahu.max_relative_humidity_profile = 24 * [0.55]
            self.central_ahu.v_flow_profile = 7 * [0.0] + 12 * [1.0] + 5 * [0.0]

        self.internal_gains_mode = internal_gains_mode

    def _check_year_of_construction(self):
        """Assigns the bldg age group according to year of construction"""

        for key in self.facade_estimation_factors:
            if (
                self.year_of_construction in range(key[0], key[1])
                or self.year_of_construction == key[1]
            ):
                self.building_age_group = (key[0], key[1])

        if self.building_age_group is None:
            raise RuntimeError(
                "Year of construction not supported for this archetype" "building"
            )

    def generate_archetype(self):
        """Generates a SingleFamilyHouse archetype buildings

        With given values, this function generates an archetype building for
        Tabula Single Family House.
        """
        self.thermal_zones = None
        self._check_year_of_construction()
        # help area for the correct building area setting while using typeBldgs
        type_bldg_area = self.net_leased_area
        self.net_leased_area = 0.0

        for key, value in self.zone_area_factors.items():
            zone = ThermalZone(parent=self)
            zone.name = key
            zone.area = type_bldg_area * value[0]
            try:
                zone.number_of_floors = value[2]['number_of_floors']
            except (KeyError, IndexError):
                pass
            try:
                zone.height_of_floors = value[2]['height_of_floors']
            except (KeyError, IndexError):
                pass
            use_cond = UseCond(parent=zone)
            use_cond.load_use_conditions(zone_usage=value[1])
            zone.use_conditions = use_cond

            zone.use_conditions.with_ahu = False

        if self.facade_estimation_factors[self.building_age_group]["ow1"] != 0:
            for key, value in self._outer_wall_names_1.items():
                for zone in self.thermal_zones:
                    outer_wall = OuterWall(zone)
                    outer_wall.load_type_element(
                        year=self.year_of_construction,
                        construction=self._construction_data_1,
                        data_class=self.parent.data,
                    )
                    outer_wall.name = key
                    outer_wall.tilt = value[0]
                    outer_wall.orientation = value[1]
                    outer_wall.area = (
                        self.facade_estimation_factors[self.building_age_group]["ow1"]
                        * zone.area
                    ) / len(self._outer_wall_names_1)

        if self.facade_estimation_factors[self.building_age_group]["ow2"] != 0:
            for key, value in self._outer_wall_names_2.items():
                for zone in self.thermal_zones:
                    outer_wall = OuterWall(zone)
                    outer_wall.load_type_element(
                        year=self.year_of_construction,
                        construction=self._construction_data_2,
                        data_class=self.parent.data,
                    )
                    outer_wall.name = key
                    outer_wall.tilt = value[0]
                    outer_wall.orientation = value[1]
                    outer_wall.area = (
                        self.facade_estimation_factors[self.building_age_group]["ow2"]
                        * zone.area
                    ) / len(self._outer_wall_names_2)

        if self.facade_estimation_factors[self.building_age_group]["win1"] != 0:
            for key, value in self.window_names_1.items():
                for zone in self.thermal_zones:
                    window = Window(zone)
                    construction = (
                        "Waermeschutzverglasung, dreifach"
                        if self.construction_data.is_kfw()
                        else self._construction_data_1
                    )
                    window.load_type_element(
                        self.year_of_construction,
                        construction=construction,
                        data_class=self.parent.data,
                    )
                    window.name = key
                    window.tilt = value[0]
                    window.orientation = value[1]
                    window.area = (
                        self.facade_estimation_factors[self.building_age_group]["win1"]
                        * zone.area
                    ) / len(self.window_names_1)

        if self.facade_estimation_factors[self.building_age_group]["win2"] != 0:
            for key, value in self.window_names_2.items():
                for zone in self.thermal_zones:
                    window = Window(zone)
                    construction = (
                        "Waermeschutzverglasung, dreifach"
                        if self.construction_data.is_kfw()
                        else self._construction_data_2
                    )
                    window.load_type_element(
                        self.year_of_construction,
                        construction=construction,
                        data_class=self.parent.data,
                    )
                    window.name = key
                    window.tilt = value[0]
                    window.orientation = value[1]
                    window.area = (
                        self.facade_estimation_factors[self.building_age_group]["win2"]
                        * zone.area
                    ) / len(self.window_names_2)

        if self.facade_estimation_factors[self.building_age_group]["gf1"] != 0:
            for key, value in self.ground_floor_names_1.items():

                for zone in self.thermal_zones:
                    gf = GroundFloor(zone)
                    gf.load_type_element(
                        year=self.year_of_construction,
                        construction=self._construction_data_1,
                        data_class=self.parent.data,
                    )
                    gf.name = key
                    gf.tilt = value[0]
                    gf.orientation = value[1]
                    gf.area = (
                        self.facade_estimation_factors[self.building_age_group]["gf1"]
                        * zone.area
                    ) / len(self.ground_floor_names_1)

        if self.facade_estimation_factors[self.building_age_group]["gf2"] != 0:
            for key, value in self.ground_floor_names_2.items():

                for zone in self.thermal_zones:
                    gf = GroundFloor(zone)
                    gf.load_type_element(
                        year=self.year_of_construction,
                        construction=self._construction_data_2,
                        data_class=self.parent.data,
                    )
                    gf.name = key
                    gf.tilt = value[0]
                    gf.orientation = value[1]
                    gf.area = (
                        self.facade_estimation_factors[self.building_age_group]["gf2"]
                        * zone.area
                    ) / len(self.ground_floor_names_2)

        if self.facade_estimation_factors[self.building_age_group]["rt1"] != 0:
            for key, value in self.roof_names_1.items():

                for zone in self.thermal_zones:
                    rt = Rooftop(zone)
                    rt.load_type_element(
                        year=self.year_of_construction,
                        construction=self._construction_data_1,
                        data_class=self.parent.data,
                    )
                    rt.name = key
                    rt.tilt = value[0]
                    rt.orientation = value[1]
                    rt.area = (
                        self.facade_estimation_factors[self.building_age_group]["rt1"]
                        * zone.area
                    ) / len(self.roof_names_1)

        if self.facade_estimation_factors[self.building_age_group]["rt2"] != 0:
            for key, value in self.roof_names_2.items():

                for zone in self.thermal_zones:
                    rt = Rooftop(zone)
                    rt.load_type_element(
                        year=self.year_of_construction,
                        construction=self._construction_data_2,
                        data_class=self.parent.data,
                    )
                    rt.name = key
                    rt.tilt = value[0]
                    rt.orientation = value[1]
                    rt.area = (
                        self.facade_estimation_factors[self.building_age_group]["rt2"]
                        * zone.area
                    ) / len(self.roof_names_2)

        if self.facade_estimation_factors[self.building_age_group]["door"] != 0:
            for key, value in self.door_names.items():

                for zone in self.thermal_zones:
                    door = Door(zone)
                    door.load_type_element(
                        year=self.year_of_construction,
                        construction=self._construction_data_1,
                        data_class=self.parent.data,
                    )
                    door.name = key
                    door.tilt = value[0]
                    door.orientation = value[1]
                    door.area = (
                        self.facade_estimation_factors[self.building_age_group]["door"]
                        * zone.area
                    ) / len(self.door_names)

        for key, value in self.inner_wall_names.items():

            for zone in self.thermal_zones:
                inner_wall = InnerWall(zone)
                if self.construction_data.is_tabula_de():
                    inner_wall.load_type_element(
                        year=self.year_of_construction,
                        construction="tabula_de_standard",
                        data_class=self.parent.data,
                    )
                else:
                    inner_wall.load_type_element(
                        year=self.year_of_construction,
                        construction=self.construction_data.value,
                        data_class=self.parent.data,
                    )
                inner_wall.name = key
                inner_wall.tilt = value[0]
                inner_wall.orientation = value[1]

        if self.number_of_floors > 1:

            for key, value in self.ceiling_names.items():

                for zone in self.thermal_zones:
                    ceiling = Ceiling(zone)
                    if self.construction_data.is_tabula_de():
                        ceiling.load_type_element(
                            year=self.year_of_construction,
                            construction="tabula_de_standard",
                            data_class=self.parent.data,
                        )
                    else:
                        ceiling.load_type_element(
                            year=self.year_of_construction,
                            construction=self.construction_data.value,
                            data_class=self.parent.data,
                        )
                    ceiling.name = key
                    ceiling.tilt = value[0]
                    ceiling.orientation = value[1]

            for key, value in self.floor_names.items():

                for zone in self.thermal_zones:
                    floor = Floor(zone)
                    if self.construction_data.is_tabula_de():
                        floor.load_type_element(
                            year=self.year_of_construction,
                            construction="tabula_de_standard",
                            data_class=self.parent.data,
                        )
                    else:
                        floor.load_type_element(
                            year=self.year_of_construction,
                            construction=self.construction_data.value,
                            data_class=self.parent.data,
                        )
                    floor.name = key
                    floor.tilt = value[0]
                    floor.orientation = value[1]

        for zone in self.thermal_zones:
            zone.set_inner_wall_area()
            zone.set_volume_zone()

    @property
    def construction_data(self):
        return self._construction_data

    @construction_data.setter
    def construction_data(self, value):
        self._construction_data = datahandling.check_construction_data_setter_tabula_de(value)
