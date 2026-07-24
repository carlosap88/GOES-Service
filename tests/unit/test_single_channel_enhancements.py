from __future__ import annotations

from pathlib import Path

import numpy as np

from goes_service.products.single_channel.enhancements import _load_cpt, apply_cpt


def test_load_cpt_accepts_decimal_temperature_nodes(tmp_path: Path) -> None:
    cpt = tmp_path / "decimal_nodes.cpt"
    cpt.write_text(
        "\n".join(
            (
                "# COLOR_MODEL = RGB",
                "-103.15 0 0 0 -63.15 255 255 255",
                "-63.15 255 255 255 56.85 128 0 255",
                "B 0 0 0",
                "F 128 0 255",
                "N 0 0 0",
            )
        ),
        encoding="utf-8",
    )

    positions, colors = _load_cpt(str(cpt.resolve()))

    assert np.allclose(positions, [-103.15, -63.15, 56.85])
    assert colors.shape == (3, 3)
    assert np.all((0.0 <= colors) & (colors <= 1.0))


def test_apply_cpt_handles_band09_alt_range(tmp_path: Path) -> None:
    cpt = tmp_path / "band09_alt.cpt"
    cpt.write_text(
        "\n".join(
            (
                "-103.15 0 0 0 -63.15 255 255 255",
                "-63.15 255 255 255 56.85 128 0 255",
            )
        ),
        encoding="utf-8",
    )

    values = np.asarray([[-103.15, -63.15, 56.85]], dtype=np.float32)
    rgb = apply_cpt(
        values,
        cpt,
        value_min=-103.15,
        value_max=56.85,
    )

    assert rgb.shape == (1, 3, 3)
    assert np.all(np.isfinite(rgb))
    assert np.all((0.0 <= rgb) & (rgb <= 1.0))
