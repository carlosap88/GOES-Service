"""FLS official probability, CSPP FED and conservative DIRMA daytime LWP."""
from pathlib import Path
from datetime import timezone
import numpy as np
from netCDF4 import Dataset
from scipy.spatial import cKDTree

from goes_service.download.auxiliary import FED_STREAM, FLS_STREAM, LWP_INPUTS, level2_identity
from goes_service.products.common.remap import dcomp_day_good_code, geographic_pixel_centers, remap_variable
from .cloud_top_phase import read_cloud_phase


def platform_g19(ds, path, stream):
    platform = str(getattr(ds, "platform_ID", "")).upper()
    if platform:
        if platform not in {"G19", "GOES-19", "GOES19"}:
            raise ValueError("Plataforma distinta de GOES-19")
    elif not level2_identity(Path(path).name, stream):
        raise ValueError("No se puede verificar la plataforma GOES-19")


def good_quality_zero(variable):
    flags = np.atleast_1d(getattr(variable, "flag_values", []))
    meanings = str(getattr(variable, "flag_meanings", "")).lower().split()
    return len(flags) == len(meanings) and any(
        value == 0 and ("good" in label or label == "nominal")
        and not any(word in label for word in ("not_good", "no_good", "less_than_good", "non_good"))
        for value, label in zip(flags, meanings)
    )


def _float(var, key=slice(None)):
    return np.ma.asarray(var[key], dtype=np.float32).filled(np.nan)


def _xyz(lon, lat):
    lon, lat = np.deg2rad(lon), np.deg2rad(lat)
    return np.column_stack((np.cos(lat) * np.cos(lon), np.cos(lat) * np.sin(lon), np.sin(lat)))


def _probability_values(ds, variable, key=slice(None)):
    data = _float(variable, key)
    quality = ds.variables.get("granule_level_quality_flag")
    if quality is not None:
        if quality.size == 1:
            flags = np.ma.asarray(quality[:])
        elif quality.shape == variable.shape:
            flags = np.ma.asarray(quality[key])
        else:
            raise ValueError("FLS: dimensiones de bandera de degradación no reconocidas")
        # EUM table 3-3: any set degradation flag warrants conservative rejection.
        data = np.where(np.ma.getmaskarray(flags) | (flags.data != 0), np.nan, data)
    return data


def _geolocated_probability(ds, variable, domain, resolution):
    # Native FLS EUM table 1-3 provides two-dimensional Latitude/Longitude.
    # Geolocation includes missing probability cells in the search, so no-data
    # is preserved instead of finding and spreading a distant valid pixel.
    if domain is None:
        raise ValueError("FLS con lat/lon 2D requiere un dominio geográfico")
    west, south, east, north = domain
    if not (-180 <= west < east <= 180 and -90 <= south < north <= 90
            and np.isfinite(resolution) and resolution > 0):
        raise ValueError("Dominio/resolución FLS inválidos")
    width = max(1, int((east - west) * 111.32 / resolution))
    height = max(1, int((north - south) * 111.32 / resolution))
    if width * height > 25_000_000:
        raise ValueError("Dominio FLS demasiado grande")
    lat_var, lon_var = ds.variables["Latitude"], ds.variables["Longitude"]
    if lat_var.shape != variable.shape or lon_var.shape != variable.shape or variable.ndim != 2:
        raise ValueError("FLS: navegación lat/lon y probabilidad incompatibles")
    coords, values = [], []
    # 80 km bound is intentionally conservative near the limb; interior
    # radius is constrained further by the native local pixel spacing.
    spacings = []
    for row0 in range(0, variable.shape[0], 128):
        row1 = min(row0 + 128, variable.shape[0])
        lat, lon = _float(lat_var, np.s_[row0:row1]), _float(lon_var, np.s_[row0:row1])
        valid = np.isfinite(lat) & np.isfinite(lon) & (abs(lat) <= 90) & (abs(lon) <= 180)
        selected = valid & (lat >= south - 1) & (lat <= north + 1)
        # Do not use longitude subset at the poles or near the dateline.
        if max(abs(south), abs(north)) < 70 and west > -179 and east < 179:
            selected &= (lon >= west - 3) & (lon <= east + 3)
        if not selected.any():
            continue
        # Determine native spacing from neighboring geolocated pixels.
        # Use maximum horizontal/vertical adjacent chord distance per pixel.
        spacing = np.full(lat.shape, np.nan, dtype=np.float32)
        for axis in (0, 1):
            a, b = (np.s_[1:, :], np.s_[:-1, :]) if axis == 0 else (np.s_[:, 1:], np.s_[:, :-1])
            if lat[a].size == 0:
                continue
            usable = valid[a] & valid[b]
            distance = np.full(lat[a].shape, np.nan, dtype=np.float32)
            if usable.any():
                distance[usable] = np.linalg.norm(
                    _xyz(lon[a][usable], lat[a][usable]) - _xyz(lon[b][usable], lat[b][usable]), axis=1)
            spacing[a] = np.fmax(spacing[a], distance)
            spacing[b] = np.fmax(spacing[b], distance)
        selected &= np.isfinite(spacing) & (spacing > 0)
        if selected.any():
            coords.append(_xyz(lon[selected], lat[selected]))
            values.append(_probability_values(ds, variable, np.s_[row0:row1])[selected])
            spacings.append(np.minimum(spacing[selected] * 0.8, 80 / 6371))
    out = np.full((height, width), np.nan, dtype=np.float32)
    if not coords:
        return out
    xyz, source, radius = np.concatenate(coords), np.concatenate(values), np.concatenate(spacings)
    tree = cKDTree(xyz)
    lon, lat = geographic_pixel_centers(domain, out.shape)
    for a in range(0, height, 128):
        b = min(a + 128, height)
        llon, llat = np.meshgrid(lon, lat[a:b])
        distance, indices = tree.query(_xyz(llon.ravel(), llat.ravel()))
        valid = distance <= radius[indices]
        out[a:b].ravel()[valid] = source[indices[valid]]
    return out


def read_fls(path, domain, resolution):
    with Dataset(path) as ds:
        platform_g19(ds, path, FLS_STREAM)
        variable = ds.variables.get("IFR_Fog_Prob")
        if variable is None or str(getattr(variable, "units", "")).lower().strip() not in {"%", "percent", "percentage"}:
            raise ValueError("FLS: se requiere IFR_Fog_Prob en porcentaje")
        if "goes_imager_projection" in ds.variables and variable.dimensions == ("y", "x"):
            data = remap_variable(path, "IFR_Fog_Prob", domain, resolution, None)
        else:
            data = _geolocated_probability(ds, variable, domain, resolution)
    data[(data < 0) | (data > 100)] = np.nan
    return data


def read_fed(path, domain, resolution):
    identity = level2_identity(Path(path).name, FED_STREAM)
    if not identity or (identity[1] - identity[0]).total_seconds() != 60:
        raise ValueError("FED: se requiere una grilla CSPP Full Disk de exactamente un minuto")
    with Dataset(path) as ds:
        platform_g19(ds, path, FED_STREAM)
        variable = ds.variables.get("flash_extent_density")
        if variable is None or variable.dimensions != ("y", "x") or "goes_imager_projection" not in ds.variables:
            raise ValueError("FED: no corresponde a una grilla CSPP con navegación ABI")
        # Do not interpret masked zero as proof that there were no flashes.
    data = remap_variable(path, "flash_extent_density", domain, resolution, None)
    data[(data < 0) | (data != np.floor(data))] = np.nan
    return data


def liquid_water_path(cod, radius, phase, sza):
    """NOAA DCOMP ATBD eq. 4: 5/9 * optical depth * radius in um => g/m²."""
    valid = (np.isfinite(cod) & np.isfinite(radius) & (cod > 0) & (radius > 0)
             & np.isin(phase, (1, 2)) & np.isfinite(sza) & (sza <= 65))
    return np.where(valid, (5.0 / 9.0) * cod * radius, np.nan).astype(np.float32)


def read_lwp(paths, domain, resolution, observed):
    if domain is None:
        raise ValueError("LWP requiere dominio geográfico y máscara solar")
    identities = [level2_identity(Path(path).name, stream) for path, stream in zip(paths, LWP_INPUTS, strict=True)]
    if (any(identity is None for identity in identities)
            or any(identity[:2] != identities[0][:2] for identity in identities)
            or identities[0][0] != observed):
        raise ValueError("LWP: COD, CPS y ACTP no representan el mismo escaneo")
    for path, stream, name, units in zip(paths[:2], LWP_INPUTS[:2], ("COD", "CPS"),
                                        ({"1", "unitless", "dimensionless"}, {"um", "µm", "μm", "micrometers", "micrometer"}), strict=True):
        with Dataset(path) as ds:
            platform_g19(ds, path, stream)
            var, dqf = ds.variables.get(name), ds.variables.get("DQF")
            if (var is None or str(getattr(var, "units", "")).strip().lower() not in units
                    or dqf is None or var.dimensions != ("y", "x")
                    or dqf.shape != var.shape or dqf.dimensions != var.dimensions):
                raise ValueError(f"LWP: esquema, unidades o DQF {name} no verificados")
            dcomp_day_good_code(dqf)
    with Dataset(paths[2]) as ds:
        platform_g19(ds, paths[2], LWP_INPUTS[2])
    cod = remap_variable(paths[0], "COD", domain, resolution, None)
    radius = remap_variable(paths[1], "CPS", domain, resolution, None)
    phase = read_cloud_phase(paths[2], domain, resolution)
    from pyorbital.astronomy import sun_zenith_angle
    lon, lat = geographic_pixel_centers(domain, cod.shape)
    output = np.full(cod.shape, np.nan, dtype=np.float32)
    for i in range(0, cod.shape[0], 128):
        j = min(i + 128, cod.shape[0])
        lons, lats = np.meshgrid(lon, lat[i:j])
        sza = sun_zenith_angle(observed.astimezone(timezone.utc).replace(tzinfo=None), lons, lats)
        output[i:j] = liquid_water_path(cod[i:j], radius[i:j], phase[i:j], sza)
    return output
