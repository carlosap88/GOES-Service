"""SLIDER Full Disk product identifiers (official rendered imagery, not retrievals)."""

from dataclasses import dataclass


@dataclass(frozen=True)
class CiraDefinition:
    product_id: str
    slug: str
    title: str

    @property
    def stream(self):
        return "CIRA-" + self.slug

    @property
    def output_id(self):
        # Double underscore is reserved for label layers.
        return self.product_id.replace("___", "_")


_DEFINITIONS = (
    ("GOES_GEOSST_CIRA", "cira_geosst", "GeoSST"),
    ("GOES_PROXYVIS_CIRA", "cira_proxy_visible", "Proxy Visible"),
    (
        "GOES_SINGLE_CHANNEL_PROXYVIS",
        "cira_single_channel_proxyvis",
        "Single-channel Proxy Visible",
    ),
    ("GOES_GEOPROXY_CIRA", "cira_geoproxy", "GeoProxy"),
    ("GOES_SHORTWAVE_ALBEDO_CIRA", "shortwave_albedo_cira", "Shortwave Albedo"),
    ("GOES_DUST___DEBRA_CIRA", "cira_debra_dust", "DEBRA Dust"),
    ("GOES_GEODEBRA_CIRA", "cira_geodebra", "GeoDEBRA"),
    ("GOES_SNOW_CLOUD_CIRA", "cira_cloud_snow_discriminator", "Cloud/Snow Discriminator"),
    ("GOES_SNOW_CLOUD_LAYERS_CIRA", "cira_high_low_cloud_and_snow", "High/Low Cloud and Snow"),
    (
        "GOES_SPLIT_WINDOW_DIFFERENCE",
        "split_window_difference_10_3-12_3",
        "Split Window Difference (10.3-12.3 um)",
    ),
    (
        "GOES_SPLIT_WINDOW_DIFFERENCE_DUST",
        "split_window_difference_dust",
        "Split Window Difference Dust",
    ),
    ("GOES_GEODUST_CIRA", "cira_geodust", "GeoDust"),
    (
        "GOES_SPLIT_WINDOW_DIFFERENCE_GRAYSCALE",
        "split_window_difference_grayscale",
        "Split Window Difference Grayscale",
    ),
    ("GOES_GEOFIRE_CIRA", "cira_geofire", "GeoFire"),
    (
        "GOES_DAY_CLOUD_PHASE_MICROPHYSICS",
        "day_cloud_phase_microphysics_rgb",
        "Day Cloud Phase Microphysics RGB",
    ),
    ("GOES_ACSPO_SST", "acspo_sst", "ACSPO SST - visualizacion"),
    ("GOES_GREMLIN", "gremlin", "GREMLIN - radar sintetico (no radar observado)"),
)
CIRA_PRODUCTS = {row[0].removeprefix("GOES_").lower(): CiraDefinition(*row) for row in _DEFINITIONS}
CIRA_STREAMS = {definition.stream: definition for definition in CIRA_PRODUCTS.values()}
