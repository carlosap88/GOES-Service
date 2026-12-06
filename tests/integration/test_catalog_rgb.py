from datetime import datetime, timezone

import numpy as np
import pytest
from PIL import Image

from goes_service.application.services import ProcessingService
from goes_service.domain.exceptions import RecoverableProductError
from goes_service.domain.models import RunStatus, Scan
from goes_service.products.multispectral_rgb_composites import product
from goes_service.products.multispectral_rgb_composites.catalog import RGB_RECIPES
from goes_service.products.registry import ProductRegistry


def test_dust_applies_band_order_gamma_and_missing_data():
    bands = {band: np.full((1, 2), value, dtype=np.float32) for band, value in {
        11: 250.0, 13: 274.95, 14: 259.75, 15: 272.90,
    }.items()}
    bands[11][0, 1] = np.nan
    rgb = product.compose_rgb(bands, RGB_RECIPES["dust_eumetsat"])
    np.testing.assert_allclose(rgb[0, 0], (0.5, 0.5 ** 0.4, 0.5), atol=1e-5)
    np.testing.assert_array_equal(rgb[0, 1], (0, 0, 0))


@pytest.mark.parametrize("name", RGB_RECIPES)
def test_catalog_registers_and_renders_each_product(tmp_path, monkeypatch, name):
    external_id = f"GOES_{name.upper()}"
    definition = ProcessingService._product_definition({"product": {"id": external_id}})
    plugin = ProductRegistry(tmp_path, tmp_path).create(definition["plugin_name"])
    timestamp = datetime(2026, 12, 5, 5 if plugin.recipe.illumination == "night" else 18,
                         tzinfo=timezone.utc)
    files = [tmp_path / f"OR_ABI-L1b-RadF-M6C{band:02d}_G19_test.nc"
             for band in plugin.required_channels]
    scan = Scan("test", tmp_path, satellite="G19", observed_at=timestamp,
                metadata={"files": files})
    monkeypatch.setattr("goes_service.products.truecolor.product.read_projection", lambda path: path)
    monkeypatch.setattr(product, "read_projection", lambda path: path)
    seen = set()

    def remap(path, domain, resolution, navigation):
        assert navigation == path
        band = int(path.name.split("M6C")[1][:2])
        seen.add(band)
        return np.full((8, 10), 270.0 if band > 6 else 0.4, dtype=np.float32)

    monkeypatch.setattr(product, "remap_brightness_temperature", remap)
    monkeypatch.setattr(product, "remap_reflectance", remap)
    config = {
        "_domain": {"id": "PERU", "left": -80, "bottom": -18, "right": -68, "top": -1},
        "_output_layout": "dirma",
        "show_boundaries": False,
    }
    result = plugin.process(scan, config)
    assert result.status == RunStatus.SUCCEEDED
    archive, latest = result.outputs
    assert seen == set(plugin.required_channels)
    assert archive.parent == tmp_path / "G19" / "PERU" / external_id
    assert latest.name.endswith("_latest.png")
    with Image.open(latest) as image:
        assert image.width == 10
    if plugin.recipe.illumination == "day":
        with pytest.raises(RecoverableProductError, match="iluminación incompatible"):
            plugin._compose(dict(zip(plugin.required_channels, files)), [-80, -18, -68, -1],
                            2.0, timestamp.replace(hour=5), files[0], config)


@pytest.mark.parametrize("name", RGB_RECIPES)
@pytest.mark.parametrize("width", [918, 160])
def test_product_legend_appends_black_footer(tmp_path, monkeypatch, name, width):
    from PIL import ImageChops, ImageDraw

    from goes_service.products.multispectral_rgb_composites.legends import LEGENDS

    positions = []
    labels = []
    text = ImageDraw.ImageDraw.text
    rectangle = ImageDraw.ImageDraw.rectangle

    def record_swatch(draw, xy, fill=None, outline=None, width=1):
        positions.append((xy[0], xy[1], fill))
        return rectangle(draw, xy, fill, outline, width)

    def record_label(draw, xy, label, *args, **kwargs):
        labels.append(label)
        return text(draw, xy, label, *args, **kwargs)

    monkeypatch.setattr(ImageDraw.ImageDraw, "rectangle", record_swatch)
    monkeypatch.setattr(ImageDraw.ImageDraw, "text", record_label)

    plugin = ProductRegistry(tmp_path, tmp_path).create(name)
    base = Image.new("RGB", (width, 600), (90, 100, 110))
    decorated = plugin._decorate(base, {})
    assert decorated.width == width and decorated.height > base.height
    assert ImageChops.difference(base, decorated.crop((0, 0, width, 600))).getbbox() is None
    footer = decorated.crop((0, 600, width, decorated.height))
    assert footer.getpixel((0, 0)) == (0, 0, 0)
    assert footer.getbbox() is not None
    entries = LEGENDS[name]
    assert labels == [label for _, label in entries]
    assert [fill for _, _, fill in positions] == [
        shade for colors, _ in entries for shade in colors.split("/")
    ]
    assert len({y for _, y, _ in positions}) == 2
    first_y = positions[0][1]
    columns = (len(entries) + 1) // 2
    assert sum(y == first_y for _, y, _ in positions) == sum(
        len(colors.split("/")) for colors, _ in entries[:columns]
    )
    assert columns <= (5 if len(entries) > 8 else 4)


def test_overshooting_tops_matches_cira_goes_abi_recipe():
    bands = {8: np.array([[250.0, 243.0, 216.5, 190.0, 180.0, np.nan]]),
             12: np.array([[240.0, 238.0, 224.0, 210.0, 215.0, 224.0]]),
             13: np.array([[280.0, 268.0, 226.5, 185.0, 170.0, 226.5]])}
    rgb = product.compose_rgb(bands, RGB_RECIPES["overshooting_tops_rgb"])
    np.testing.assert_allclose(rgb[0], [
        [0, 0, 0],
        [0, 0, 0],
        [0.5, 0.5 ** (1 / 2.5), 0.5],
        [1, 1, 1],
        [1, 1, 1],
        [0, 0, 0],
    ])


def test_overshooting_tops_display_suppresses_green_cast(tmp_path, monkeypatch):
    rgb = np.array([[[0, 0, 0], [0.0, 0.52, 0.0], [0.83, 0.89, 0.76], [1, 1, 1]]])
    monkeypatch.setattr(product, "compose_rgb", lambda bands, recipe: rgb.copy())
    monkeypatch.setattr(product, "read_projection", lambda path: None)
    monkeypatch.setattr(product, "remap_brightness_temperature", lambda *args: None)
    registry = ProductRegistry(tmp_path, tmp_path)
    files = {band: tmp_path / str(band) for band in (8, 11, 12, 13, 14, 15)}
    rendered = registry.create("overshooting_tops_rgb")._compose(files, None, None, None, None, {})
    np.testing.assert_array_equal(rendered[:, [0, 3]], rgb[:, [0, 3]])
    previous = rgb * rgb.max(axis=-1, keepdims=True) ** 0.45
    np.testing.assert_allclose(rendered[..., 0], previous[..., 0])
    assert 0.02 < rendered[0, 1, 1] < 0.08
    assert rendered[0, 2, 2] < previous[0, 2, 2]
    assert rendered[0, 2, 0] > rendered[0, 2, 2] > rendered[0, 2, 1]
    dust = registry.create("dust_eumetsat")._compose(files, None, None, None, None, {})
    np.testing.assert_array_equal(dust, rgb)



def test_overshooting_tops_display_preserves_neutral_highlights_and_blue_shadows():
    image = np.array([[[0.0, 0.0, 0.0], [0.98, 0.98, 0.98], [0.0, 0.0, 0.18]]])
    expected = image.copy()
    product._balance_overshooting_tops_colors(image)
    np.testing.assert_array_equal(image, expected)
