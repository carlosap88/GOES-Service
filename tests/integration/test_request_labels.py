from datetime import datetime, timezone
from hashlib import md5
from pathlib import Path

from PIL import Image

from goes_service.application.container import build_container
from goes_service.application.orchestrator import Orchestrator
from goes_service.domain.models import ProductResult, RunStatus, Scan
from goes_service.products.abi_bands.product import SingleChannelProduct
from goes_service.products.common.boundaries import apply_boundaries
from goes_service.products.common.labels import apply_native_labels
from goes_service.products.common.output_paths import publication_relative_path
from goes_service.products.common.remap import AbiProjection
from goes_service.repositories.drive_labels import DriveLabels
from goes_service.repositories.google_sheets_repository import GoogleSheetsRepository
from tests.conftest import create_scan


INI = b"""[label_1]
label = SPME
lon = -80.42504
lat = -3.55839
x_offset = 0.05
y_offset = 0.05
size = 7
color = gold
marker_type = o
marker_color = red
marker_size = 3
"""


def test_appsheet_file_resolves_from_spreadsheet_folder_and_reuses_cache(tmp_path):
    requests = []

    class Response:
        def __init__(self, json_data=None):
            self.json_data = json_data

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def raise_for_status(self):
            pass

        def json(self):
            return self.json_data

        def iter_content(self, _size):
            yield INI

    class Drive:
        def get(self, url, params, **kwargs):
            requests.append((url, params))
            if url.endswith("/spreadsheet"):
                return Response({"parents": ["parent"]})
            if params.get("alt") == "media":
                assert url.endswith("/file_ini")
                return Response()
            if "name = 'SOLICITUDES_Files'" in params["q"]:
                assert "'parent' in parents" in params["q"]
                return Response({"files": [{"id": "uploaded"}]})
            assert "'uploaded' in parents" in params["q"]
            return Response({"files": [{
                "id": "file_ini", "name": "costa_norte.ini", "size": str(len(INI)),
                "md5Checksum": md5(INI, usedforsecurity=False).hexdigest(),
            }]})

    loader = DriveLabels(Drive(), "spreadsheet", tmp_path / "utils" / "labels")
    path = loader.download("SOLICITUDES_Files/costa_norte.ini")
    assert path.read_bytes() == INI
    assert loader.download("SOLICITUDES_Files/costa_norte.ini") == path
    assert sum(params.get("alt") == "media" for _, params in requests) == 1


def test_ini_point_is_drawn_at_expected_map_position_even_without_boundaries(tmp_path):
    path = tmp_path / "labels.ini"
    path.write_bytes(INI)
    domain = (-85, -10, -75, 0)
    image = apply_boundaries(
        Image.new("RGB", (501, 301)), domain, tmp_path,
        {"show_boundaries": False, "_labels_file": path},
    )
    x = round((-80.42504 + 85) / 10 * 500)
    y = round((0 + 3.55839) / 10 * 300)
    assert image.getpixel((x, y)) == (255, 0, 0)


def test_native_abi_label_at_satellite_subpoint(tmp_path):
    path = tmp_path / "native.ini"
    path.write_text("[point]\nlabel=Centro\nlon=-75\nlat=0\n", encoding="utf-8")
    projection = AbiProjection("G19", -75, 6378137, 6356752, 35786023,
                               -5500000, -5500000, 5500000, 5500000)
    image = apply_native_labels(Image.new("RGB", (301, 301)), projection, path)
    assert image.getpixel((150, 150)) == (255, 0, 0)


def test_separate_requests_for_same_product_use_unique_paths_and_runs(settings, tmp_path, monkeypatch):
    create_scan(settings)
    container = build_container(settings)
    path = tmp_path / "test.ini"
    path.write_bytes(INI)
    request = GoogleSheetsRepository._build_request(
        request={"SOLICITUD_ID": "SOL-101", "ARCHIVO_PUNTOS": "uploads/test.ini"},
        domain={"DOMINIO_ID": "PERU", "TOP": 0, "LEFT": -85, "RIGHT": -75, "BOTTOM": -10},
        product={"PRODUCTO_ID": "GOES_CH01", "FUENTE": "GOES"},
    )
    monkeypatch.setattr(container.request_service, "get_active_requests", lambda: [
        request, dict(request, request_id="SOL-102"),
    ])
    resolved = []

    def resolve(ref):
        resolved.append(ref)
        return path

    monkeypatch.setattr(container.request_service, "resolve_labels", resolve)
    processor = container.processing_service
    processor.products["single_channel"] = {"enabled": True}
    layers = []

    class Plugin:
        def process(self, scan, config, *, dry_run=False):
            assert config["_labels_file"] == path
            layers.append(config["_label_layer"])
            return ProductResult(config["_product_name"], scan.scan_id, RunStatus.SUCCEEDED)

    monkeypatch.setattr(processor.registry, "create", lambda plugin: Plugin())
    _, results = Orchestrator(container).run(skip_download=True)
    assert {result.product.split(":")[0] for result in results} == {"goes_ch01@peru#sol-101", "goes_ch01@peru#sol-102"}
    assert layers == ["SOL-101", "SOL-102"]
    assert resolved == ["uploads/test.ini"]
    assert Orchestrator(container).run(skip_download=True)[1] == []

    request["labels_attachment"] = "uploads/replaced.ini"
    _, updated = Orchestrator(container).run(skip_download=True)
    assert len(updated) == 2
    assert {result.product for result in updated}.isdisjoint(result.product for result in results)
    assert layers[-2:] == ["SOL-101", "SOL-102"]
    assert resolved[-1] == "uploads/replaced.ini"

    source = Path("OR_ABI-L1b-RadF-M6C01_G19_s20263380010000.nc")
    scan = Scan("test", source, satellite="G19", observed_at=datetime(2026, 12, 4, tzinfo=timezone.utc),
                metadata={"files": [str(source)]})
    result = SingleChannelProduct(tmp_path, tmp_path).process(
        scan, {"_output_layout": "dirma", "_label_layer": "SOL-101",
               "domain": {"id": "PERU"}, "channel": 1}, dry_run=True,
    )
    relative = result.outputs[0].relative_to(tmp_path)
    assert relative.parent.as_posix() == "G19/PERU/B01"
    assert publication_relative_path(relative).parent.as_posix() == "PERU/GOES19/GOES_CH01__SOL-101"


def test_standard_attachment_column_survives_legacy_custom_setting():
    for column in ("ARCHIVO_ETIQUETAS", "ARCHIVO_PUNTOS"):
        row = GoogleSheetsRepository._build_request(
            request={"CONFIGURACION_ID": "120429bc", column: "uploads/vraem.ini"},
            domain={"DOMINIO_ID": "VRAEM", "TOP": -9.7, "BOTTOM": -13.7, "LEFT": -77.7, "RIGHT": -70.7},
            product={"PRODUCTO_ID": "GOES_RGB_DIA_NOCHE_DIRMA", "FUENTE": "GOES"},
            labels_column="ETIQUETAS_LEGADO",
        )
        assert row["labels_attachment"] == "uploads/vraem.ini"


def test_ini_supports_individual_text_color_offsets_and_marker_style(tmp_path):
    from goes_service.products.common.labels import read_labels

    path = tmp_path / "custom_style.ini"
    path.write_text(
        "[label_1]\n"
        "label = SPLP\n"
        "lon = -76.99947\n"
        "lat = -12.15740\n"
        "x_offset = 0.005\n"
        "y_offset = 0.005\n"
        "size = 11\n"
        "color = gold\n"
        "marker_type = o\n"
        "marker_color = red\n"
        "marker_size = 7\n",
        encoding="utf-8",
    )

    point = read_labels(path)[0]
    assert point.text == "SPLP"
    assert point.lon == -76.99947
    assert point.lat == -12.15740
    assert point.offset_x == 0.005
    assert point.offset_y == 0.005
    assert point.font_size == 11
    assert point.text_color == (255, 215, 0, 255)
    assert point.marker == "o"
    assert point.marker_color == (255, 0, 0, 255)
    assert point.marker_size == 7


def test_ini_keeps_legacy_defaults_and_accepts_extended_markers(tmp_path):
    from goes_service.products.common.labels import read_labels

    path = tmp_path / "legacy_and_extended.ini"
    path.write_text(
        "[legacy]\nlabel=OLD\nlon=-75\nlat=0\n\n"
        "[star]\nlabel=NEW\nlon=-74\nlat=1\nmarker_type=*\ncolor=cyan\n",
        encoding="utf-8",
    )

    legacy, extended = read_labels(path)
    assert legacy.text_color == (255, 215, 0, 255)
    assert legacy.marker == "o"
    assert legacy.offset_x == 0.05
    assert extended.marker == "*"
    assert extended.text_color == (0, 255, 255, 255)
