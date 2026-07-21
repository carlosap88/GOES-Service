def test_settings_paths(settings):
    assert settings.path("input").name == "input"
