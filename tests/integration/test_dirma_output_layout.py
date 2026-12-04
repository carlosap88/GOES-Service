from pathlib import Path

import pytest
from PIL import Image

from goes_service.adapters.publishers.filesystem import FilesystemPublisher
from goes_service.domain.models import Scan
from goes_service.products.abi_bands.product import SingleChannelProduct
from goes_service.products.common.output_paths import latest_filename, product_directory


@pytest.mark.parametrize(
    ("product", "folder"),
    [
        ("GOES_CH01", "B01"),
        ("GOES_CH16", "B16"),
        ("GOES_CH09_ALT", "B09_ALT"),
        ("GOES_TRUECOLOR", "TrueColor"),
        ("GOES_SIMPLE_WATER_VAPOR", "Simple_Water_Vapor"),
    ],
)
def test_dirma_output_maps_back_to_stable_publication_tree(tmp_path, product, folder):
    output = tmp_path / "GOES"
    legacy = tmp_path / "project" / "data" / "output"
    publisher = FilesystemPublisher(
        tmp_path / "published", output, source_layout="dirma", legacy_source_root=legacy,
    )
    directory = product_directory(output, "PERU", "GOES19", product, "dirma")
    assert directory == output / "G19" / "Peru" / folder
    archive = directory / f"GOES19_{product}_20261204T000000Z.png"
    directory.mkdir(parents=True)
    Image.new("RGB", (8, 8)).save(archive)
    latest = directory / "latest.png"
    expected = tmp_path / "published" / "PERU" / "GOES19" / product
    named = expected / latest_filename("GOES19", product)
    assert publisher.publish((archive, latest)) == [expected / archive.name, named]
    assert named.read_bytes() == archive.read_bytes()
    assert publisher.destination_for(legacy / "PERU" / "GOES19" / product / "latest.png") == named


def test_channel_1_targets_peru_band_directory(tmp_path):
    source = Path("OR_ABI-L1b-RadF-M6C01_G19_s20263382245000.nc")
    scan = Scan("example", source, satellite="G19", metadata={"files": [str(source)]})
    result = SingleChannelProduct(tmp_path, tmp_path / "GOES").process(
        scan, {
            "_output_layout": "dirma",
            "domain": {"id": "PERU"},
            "channel": 1,
        }, dry_run=True,
    )
    assert result.outputs[1] == tmp_path / "GOES" / "G19" / "Peru" / "B01" / "GOES19_CH01_latest.png"
