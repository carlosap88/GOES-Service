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
    assert directory == output / "G19" / "PERU" / folder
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
    assert result.outputs[1] == tmp_path / "GOES" / "G19" / "PERU" / "B01" / "G19_CH01_latest.png"


def test_utc_png_names_use_satellite_product_and_minutes(tmp_path):
    from datetime import datetime, timedelta, timezone

    source = Path("OR_ABI-L1b-RadF-M6C01_G19_s20263382245000.nc")
    lima = timezone(timedelta(hours=-5))
    scan = Scan(
        "example", source, satellite="G19",
        observed_at=datetime(2026, 12, 3, 19, 10, 21, tzinfo=lima),
        metadata={"files": [str(source)]},
    )
    result = SingleChannelProduct(tmp_path, tmp_path / "GOES").process(
        scan, {"_output_layout": "dirma", "domain": {"id": "PERU"}, "channel": 1},
        dry_run=True,
    )
    assert [path.name for path in result.outputs] == ["G19_CH01_20261204T0010Z.png", "G19_CH01_latest.png"]


def test_quicklook_output_uses_the_same_naming_convention(tmp_path):
    from datetime import datetime, timezone
    from goes_service.products.bands.product import BandsProduct

    source = Path("OR_ABI-L1b-RadF-M6C01_G19_s20263380010000.nc")
    scan = Scan("example", source, satellite="G19",
                observed_at=datetime(2026, 12, 4, 0, 10, tzinfo=timezone.utc),
                metadata={"files": [str(source)]})
    root = tmp_path / "GOES"
    result = BandsProduct(tmp_path, root).process(
        scan, {"_product_name": "goes_bands@peru", "_output_layout": "dirma",
               "domain": {"id": "PERU"}}, dry_run=True,
    )
    base = root / "G19" / "PERU" / "Bands_C01"
    assert result.product == "goes_bands@peru"
    assert result.outputs == (base / "G19_BANDS_C01_20261204T0010Z.png", base / "G19_BANDS_C01_latest.png")


@pytest.mark.parametrize(
    "layout, folders",
    [
        ("standard", ("GOES19", "PERU", "GOES_CH13")),
        ("standard", ("G19", "Lima", "B13")),
        ("dirma", ("PERU", "GOES19", "GOES_CH13")),
    ],
)
def test_mixed_layout_never_swaps_satellite_and_domain(tmp_path, layout, folders):
    root = tmp_path / "output"
    archive = root.joinpath(*folders, "G19_CH13_20261230T1600Z.png")
    archive.parent.mkdir(parents=True)
    Image.new("RGB", (8, 8)).save(archive)
    publisher = FilesystemPublisher(
        tmp_path / "published", root, source_layout=layout, flat_latest=True
    )
    domain = "LIMA" if "Lima" in folders else "PERU"
    item, = publisher.latest_publications([archive])
    assert item.series.parts == (domain, "GOES19", "GOES_CH13")
    assert item.image.name == f"G19_CH13_{domain}_latest.png"
    assert publisher.publish([archive]) == [item.image]
