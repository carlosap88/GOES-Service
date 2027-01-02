import numpy as np
from PIL import Image
from goes_service.products.level2_products.scalar import (
    HEIGHT_LEVELS, HEIGHT_COLORS, NODATA, height_colors,
    colorize_scalar, add_scalar_legend,
)

def test_height_levels():
    assert HEIGHT_LEVELS.tolist() == list(range(10, 411, 10)) + list(range(430, 591, 20)) + [600]
    assert HEIGHT_COLORS.shape == (51, 3)
    np.testing.assert_array_equal(height_colors(HEIGHT_LEVELS * 100), HEIGHT_COLORS)

def test_height_color_and_nodata():
    data = np.array([[3000 * 0.3048, np.nan]])
    pixels = np.asarray(colorize_scalar(data, "cloud_top_height"))
    np.testing.assert_array_equal(pixels[0, 0], height_colors(3000))
    np.testing.assert_array_equal(pixels[0, 1], NODATA)

def test_height_legend():
    image = Image.new("RGB", (640, 640))
    result = add_scalar_legend(image, "cloud_top_height")
    assert result.width > image.width
    assert result.height >= image.height
