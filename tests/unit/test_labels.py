from PIL import Image, ImageDraw

from goes_service.products.common.labels import (
    _SUPPORTED_MARKERS,
    _draw_marker,
    read_labels,
)


def _write_ini(path, body):
    path.write_text(f"[point]\n{body}\n", encoding="utf-8")
    return path


def test_legacy_ini_defaults_to_gold_text_and_red_marker(tmp_path):
    path = _write_ini(
        tmp_path / "legacy.ini",
        "label = Estación\nlon = -75\nlat = -12",
    )

    point = read_labels(path)[0]

    assert point.text_color == (255, 215, 0, 255)
    assert point.marker_color == (255, 0, 0, 255)
    assert point.marker == "o"
    assert point.marker_size == 3


def test_ini_configures_text_and_marker_colors_independently(tmp_path):
    path = _write_ini(
        tmp_path / "custom.ini",
        "label = Aeropuerto\nlon = -75\nlat = -12\n"
        "color = cyan\nmarker_color = #123456\n"
        "marker_type = *\nmarker_size = 6\n"
        "x_offset = 0.1\ny_offset = 0.2",
    )

    point = read_labels(path)[0]

    assert point.text_color == (0, 255, 255, 255)
    assert point.marker_color == (18, 52, 86, 255)
    assert point.marker == "*"
    assert point.marker_size == 6
    assert (point.offset_x, point.offset_y) == (0.1, 0.2)


def test_all_supported_ini_marker_shapes_can_be_rendered():
    image = Image.new("RGBA", (440, 100), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image, mode="RGBA")

    for index, marker in enumerate(sorted(_SUPPORTED_MARKERS)):
        _draw_marker(
            draw,
            marker,
            20 + index * 38,
            50,
            10,
            (255, 215, 0, 255),
            1.0,
        )

    assert image.getbbox() is not None
