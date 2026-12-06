from datetime import datetime, timezone
from pathlib import Path

import cartopy.crs as ccrs
from PIL import Image, ImageChops
from shapely.geometry import LineString

from goes_service.domain.models import Scan
from goes_service.products.common import boundaries
from goes_service.products.common.branding import logo_box
from goes_service.products.common.header import add_product_header


def test_header_preserves_map_pixels_and_width():
    scan = Scan(
        scan_id="G19_TEST",
        path=Path("G19_TEST.ready"),
        satellite="G19",
        observed_at=datetime(2026, 12, 3, 21, 50, tzinfo=timezone.utc),
    )
    for width, height in ((180, 100), (944, 540), (500, 985)):
        original = Image.new("RGB", (width, height), (30, 70, 110))
        output = add_product_header(original, scan, "RGB TRUE COLOR")
        offset = output.height - original.height
        assert output.width == width and offset > 0
        left, top, right, bottom = logo_box(output, original.height)
        assert abs((right - left) * (bottom - top) / (output.width * output.height) - 0.02) < 0.001
        raster = output.crop((0, offset, width, output.height))
        difference = ImageChops.difference(raster, original).getbbox()
        assert difference is not None
        assert left <= difference[0] < difference[2] <= right
        assert top - offset <= difference[1] < difference[3] <= bottom - offset
        assert output.getpixel((left, top)) == original.getpixel((0, 0))
        assert output.crop((0, 0, width, offset)).getextrema()[0] == (0, 255)


def test_boundary_width_increases_with_size_and_respects_hierarchy():
    levels = ("coastline", "country", "state", "province", "district")
    small = [boundaries._style(level, {}, {}, (480, 300))["linewidth"] for level in levels]
    large = [boundaries._style(level, {}, {}, (1800, 1400))["linewidth"] for level in levels]
    assert all(a > b for a, b in zip(small, small[1:]))
    assert all(a > b for a, b in zip(large, large[1:]))
    assert all(b > a for a, b in zip(small, large))


def test_boundary_overlay_keeps_original_raster_size_and_background(tmp_path, monkeypatch):
    def draw_line(axis, levels, overrides, config, image_size):
        style = boundaries._style("country", overrides, config, image_size)
        axis.add_geometries(
            [LineString([(0, -4), (0, 4)])], crs=ccrs.PlateCarree(), **style
        )
        return 1

    monkeypatch.setattr(boundaries, "_add_natural_earth_layers", draw_line)
    original = Image.new("RGB", (451, 299), (30, 70, 110))
    output = boundaries.apply_boundaries(original, [-10, -5, 10, 5], tmp_path, {})
    assert output.size == original.size
    assert output.getpixel((10, 10)) == original.getpixel((10, 10))
    changed = ImageChops.difference(original, output).getbbox()
    assert changed is not None
    assert 223 <= changed[0] < changed[2] <= 229


def test_abi_colorbar_leaves_logo_corner_clear():
    project = Path(__file__).resolve().parents[2]
    original = Image.new("RGB", (900, 540), (30, 70, 110))
    box = logo_box(original, original.height)
    result = boundaries.apply_raster_colorbar(
        original, project, {"channel": 9, "product_id": "GOES_CH09_ALT"}, logo_box=box,
    )
    assert result.crop(box).tobytes() == original.crop(box).tobytes()
    assert result.crop((0, 0, original.width, original.height)).tobytes() == original.tobytes()
    assert result.height > original.height
    assert result.getpixel((0, result.height - 1)) != result.getpixel((result.width - 1, result.height - 1))


def test_abi_colorbar_scales_with_image_width():
    project = Path(__file__).resolve().parents[2]
    config = {"channel": 13}
    heights = []
    for width in (1000, 3000):
        original = Image.new("RGB", (width, 300), (30, 70, 110))
        result = boundaries.apply_raster_colorbar(original, project, config)
        assert result.width == width
        heights.append(result.height - original.height)
    assert heights[1] == 3 * heights[0]
