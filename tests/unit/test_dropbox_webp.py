from io import BytesIO
import random

import pytest
from PIL import Image

from goes_service.adapters.publishers.dropbox import DropboxPublisher


def _pattern_png():
    rng = random.Random(20261229)
    image = Image.new("RGB", (640, 480))
    image.putdata([
        (rng.randrange(256), rng.randrange(256), rng.randrange(256))
        for _ in range(640 * 480)
    ])
    stream = BytesIO()
    image.save(stream, format="PNG", optimize=True)
    return image, stream.getvalue()


def test_lossy_webp_quality_85_reduces_dropbox_copy_size():
    original, png_bytes = _pattern_png()

    encoded = DropboxPublisher._encode_webp(
        BytesIO(png_bytes),
        lossless=False,
        quality=85,
    )

    assert encoded.getvalue()[:4] == b"RIFF"
    assert len(encoded.getvalue()) <= len(png_bytes) * 0.8
    assert original.size == (640, 480)


def test_lossless_webp_remains_pixel_exact_for_rollback():
    original, png_bytes = _pattern_png()

    encoded = DropboxPublisher._encode_webp(
        BytesIO(png_bytes),
        lossless=True,
        quality=85,
    )

    with Image.open(encoded) as decoded:
        assert decoded.convert("RGBA").tobytes() == original.convert("RGBA").tobytes()


def test_dropbox_publisher_validates_webp_quality_and_mode():
    publisher = DropboxPublisher(
        object(),
        image_format="webp",
        webp_lossless=False,
        webp_quality=85,
    )
    assert publisher.webp_quality == 85
    assert publisher.webp_lossless is False

    for invalid in (0, 101, True, "85"):
        with pytest.raises(ValueError, match="webp_quality"):
            DropboxPublisher(object(), webp_quality=invalid)

    with pytest.raises(ValueError, match="webp_lossless"):
        DropboxPublisher(object(), webp_lossless="false")
