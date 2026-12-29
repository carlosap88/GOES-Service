from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import Mock

from goes_service.download.auxiliary import clean_level2
from goes_service.download.config import default_download_config


def _level2_file(root: Path, scan_id: str, *, product: str = "GLM-L2-LCFA") -> Path:
    year, day, hour = scan_id[:4], scan_id[4:7], scan_id[7:9]
    name = f"OR_{product}_G19_s{scan_id}_e{scan_id}_c{scan_id}.nc"
    return root / year / day / hour / name


def test_level2_retention_uses_configured_age_and_keeps_recent_files(tmp_path):
    config = replace(default_download_config(tmp_path), netcdf_max_age_hours=12)
    root = config.input_dir / "G19" / "GLM-L2-LCFA"
    old = _level2_file(root, "20263401100000")
    recent = _level2_file(root, "20263402300000")
    unrelated = old.with_name(old.name.replace("OR_GLM-L2-LCFA", "custom"))
    for path in (old, recent, unrelated):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.touch()

    now = datetime(2026, 12, 7, 0, tzinfo=timezone.utc)
    assert clean_level2(config, now, Mock()) == 1
    assert not old.exists()
    assert recent.is_file()
    assert unrelated.is_file()


def test_level2_retention_does_not_invent_age_when_unconfigured(tmp_path):
    config = default_download_config(tmp_path)
    old = _level2_file(
        config.input_dir / "G19" / "GLM-L2-LCFA", "20263401100000"
    )
    old.parent.mkdir(parents=True)
    old.touch()

    now = datetime(2026, 12, 7, 0, tzinfo=timezone.utc)
    assert clean_level2(config, now, Mock()) == 0
    assert old.is_file()


def test_level2_retention_respects_global_retention_switch(tmp_path):
    config = replace(
        default_download_config(tmp_path),
        netcdf_max_age_hours=12,
        netcdf_retention_enabled=False,
    )
    old = _level2_file(
        config.input_dir / "G19" / "GLM-L2-LCFA", "20263401100000"
    )
    old.parent.mkdir(parents=True)
    old.touch()

    now = datetime(2026, 12, 7, 0, tzinfo=timezone.utc)
    assert clean_level2(config, now, Mock()) == 0
    assert old.is_file()


def test_level2_retention_does_not_follow_product_root_symlink(tmp_path):
    config = replace(default_download_config(tmp_path), netcdf_max_age_hours=12)
    outside = tmp_path / "outside"
    old = _level2_file(outside, "20263401100000")
    old.parent.mkdir(parents=True)
    old.touch()
    g19 = config.input_dir / "G19"
    g19.mkdir(parents=True)
    (g19 / "GLM-L2-LCFA").symlink_to(outside, target_is_directory=True)

    now = datetime(2026, 12, 7, 0, tzinfo=timezone.utc)
    assert clean_level2(config, now, Mock()) == 0
    assert old.is_file()


def test_empty_level2_windows_are_not_reported_as_download_failures(tmp_path):
    from datetime import datetime, timezone
    from unittest.mock import patch

    from goes_service.download.auxiliary import sync_level2

    config = default_download_config(tmp_path)
    reference = datetime(2026, 12, 7, 0, tzinfo=timezone.utc)
    # An empty NOAA listing is a healthy result, not a failed download.
    # Exercise the real stream implementation instead of mocking its status.
    s3 = Mock()
    s3.list_nc_files.return_value = []
    assert sync_level2(s3, config, reference, Mock()) == 0


def test_level2_retention_plan_is_non_destructive(tmp_path):
    from datetime import datetime, timezone

    from goes_service.download.auxiliary import plan_level2

    config = replace(default_download_config(tmp_path), netcdf_max_age_hours=12)
    old = _level2_file(
        config.input_dir / "G19" / "GLM-L2-LCFA", "20263401100000"
    )
    old.parent.mkdir(parents=True)
    old.touch()

    plan = plan_level2(
        config,
        datetime(2026, 12, 7, 0, tzinfo=timezone.utc),
        Mock(),
    )
    assert plan == [old]
    assert old.is_file()


def test_level2_retention_does_not_traverse_nested_directory_symlinks(tmp_path):
    config = replace(default_download_config(tmp_path), netcdf_max_age_hours=12)
    root = config.input_dir / "G19" / "GLM-L2-LCFA"
    outside = tmp_path / "outside"
    old = _level2_file(outside, "20263401100000")
    old.parent.mkdir(parents=True)
    old.touch()
    nested = root / "2026" / "340"
    nested.mkdir(parents=True)
    (nested / "11").symlink_to(old.parent, target_is_directory=True)

    now = datetime(2026, 12, 7, 0, tzinfo=timezone.utc)
    assert clean_level2(config, now, Mock()) == 0
    assert old.is_file()
