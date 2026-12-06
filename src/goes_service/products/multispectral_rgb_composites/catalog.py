"""Published GOES ABI RGB recipes, independent of scientific dependencies."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Component:
    band: int
    low: float
    high: float
    gamma: float = 1.0
    subtract: int | None = None


@dataclass(frozen=True)
class Recipe:
    title: str
    components: tuple[Component, Component, Component]
    illumination: str = "any"
    correct_solar_path: bool = False

    @property
    def channels(self) -> tuple[int, ...]:
        channels = {component.band for component in self.components}
        channels.update(
            component.subtract for component in self.components
            if component.subtract is not None
        )
        return tuple(sorted(channels))


# Absolute temperatures in K, temperature differences in K, reflectance as a
# fraction. Descending bounds encode inverted components.
RGB_RECIPES = {
    "airmass": Recipe("RGB MASAS DE AIRE", (
        Component(8, -26.2, 0.6, subtract=10),
        Component(12, -43.2, 6.7, subtract=13),
        Component(8, 243.9, 208.5),
    )),
    "dust_eumetsat": Recipe("RGB POLVO", (
        Component(15, -6.7, 2.6, subtract=13),
        Component(14, -0.5, 20.0, 2.5, subtract=11),
        Component(13, 261.2, 288.7),
    )),
    "ash_eumetsat": Recipe("RGB CENIZA VOLCÁNICA", (
        Component(15, -6.7, 2.6, subtract=13),
        Component(14, -6.0, 6.3, subtract=11),
        Component(13, 243.6, 302.4),
    )),
    "nighttime_microphysics": Recipe("RGB MICROFÍSICA NOCTURNA", (
        Component(15, -6.7, 2.6, subtract=13),
        Component(13, -3.1, 5.2, subtract=7),
        Component(13, 243.55, 292.65),
    ), "night"),
    "day_cloud_phase_distinction": Recipe("RGB FASE DE NUBES DIURNA", (
        Component(13, 280.65, 219.65),
        Component(2, 0.0, 0.78),
        Component(5, 0.01, 0.59),
    ), "day"),
    "day_cloud_type_rgb": Recipe("RGB TIPOS DE NUBE DIURNOS", (
        Component(4, 0.0, 0.10, 1.5),
        Component(2, 0.0, 0.78),
        Component(5, 0.0, 0.59),
    ), "day", correct_solar_path=True),
    "blowing_snow_rgb": Recipe("RGB NIEVE LEVANTADA POR EL VIENTO", (
        Component(2, 0.0, 0.50, 0.7),
        Component(5, 0.02, 0.20),
        Component(7, 0.0, 30.0, 0.7, subtract=13),
    ), "day"),
    "day_land_cloud": Recipe("RGB SUPERFICIE Y NUBES", (
        Component(5, 0.0, 0.975),
        Component(3, 0.0, 1.086),
        Component(2, 0.0, 1.0),
    ), "day"),
    "day_snow_fog": Recipe("RGB NIEVE Y NIEBLA DIURNA", (
        Component(3, 0.0, 1.0, 1.7),
        Component(5, 0.0, 0.7, 1.7),
        Component(7, 0.0, 30.0, 1.7, subtract=13),
    ), "day"),
    "fire_temperature_cira": Recipe("RGB TEMPERATURA DE INCENDIOS", (
        Component(7, 273.15, 333.15, 0.4),
        Component(6, 0.0, 1.0),
        Component(5, 0.0, 0.75),
    )),
    "day_land_cloud_fire": Recipe("RGB NUBES E INCENDIOS DIURNO", (
        Component(6, 0.0, 1.0),
        Component(3, 0.0, 1.0),
        Component(2, 0.0, 1.0),
    ), "day"),
    "volcanic_emissions_so2_rgb": Recipe("RGB EMISIONES VOLCÁNICAS SO2", (
        Component(9, -4.0, 2.0, subtract=10),
        Component(13, -4.0, 5.0, subtract=11),
        Component(13, 243.05, 302.95),
    )),
    "severe_storms_rgb": Recipe("RGB CONVECCIÓN DIURNA", (
        Component(8, -35.0, 5.0, subtract=10),
        Component(7, -5.0, 60.0, subtract=13),
        Component(5, -0.75, 0.25, subtract=2),
    ), "day"),
    "day_cloud_convection": Recipe("RGB NUBES CONVECTIVAS", (
        Component(2, 0.0, 1.0, 1.7),
        Component(2, 0.0, 1.0, 1.7),
        Component(13, 323.0, 203.0),
    ), "day"),
    # GOES-ABI recipe from CIRA/RAMSDIS. Green uses the 1/gamma exponent.
    "overshooting_tops_rgb": Recipe("RGB TOPES CONVECTIVOS TROPICALES", (
        Component(8, -25.0, 5.0, subtract=13),
        Component(12, -30.0, 25.0, gamma=2.5, subtract=13),
        Component(8, 243.0, 190.0),
    )),
}
