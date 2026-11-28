"""Configuration, database and profile tests."""

from __future__ import annotations

from pathlib import Path

import pytest

from handwriting.core.config import (
    AppConfig,
    DataConfig,
    GenerationConfig,
    PageSettings,
    load_config,
    validate_config,
)
from handwriting.core.errors import ConfigError, ProfileError, ProfileNotFoundError
from handwriting.core.paths import project_root
from handwriting.utils.fs import slugify


def test_default_configs_are_valid():
    AppConfig()
    GenerationConfig()


@pytest.mark.parametrize("name", ["app.yaml", "data.yaml", "generate.yaml"])
def test_repository_config_files_validate(name):
    path = project_root() / "configs" / name
    model = {"app.yaml": AppConfig, "data.yaml": DataConfig, "generate.yaml": GenerationConfig}[name]
    load_config(model, path)


def test_config_rejects_unknown_keys_and_bad_values():
    with pytest.raises(ConfigError):
        validate_config(GenerationConfig, {"page": {"dpii": 300}})
    with pytest.raises(ConfigError):
        validate_config(GenerationConfig, {"page": {"dpi": 10}})
    with pytest.raises(ConfigError):
        validate_config(AppConfig, {"runtime": {"device": "cuda"}})  # model settings were removed
    with pytest.raises(ConfigError):
        validate_config(GenerationConfig, {"backend": "diffusionpen"})


def test_page_settings_validation():
    assert PageSettings(size="A5").size_mm() == (148.0, 210.0)
    assert PageSettings(orientation="landscape").size_mm() == (297.0, 210.0)
    with pytest.raises(Exception):
        PageSettings(margin_left_mm=150, margin_right_mm=60)
    with pytest.raises(Exception):
        PageSettings(ink_color="blue")


def test_yaml_file_errors(tmp_path: Path):
    bad = tmp_path / "bad.yaml"
    bad.write_text("page: [1, 2", encoding="utf-8")
    with pytest.raises(ConfigError):
        load_config(GenerationConfig, bad)
    with pytest.raises(ConfigError):
        load_config(GenerationConfig, tmp_path / "missing.yaml")


def test_slugify_polish():
    assert slugify("Moje pismo – staranne!") == "moje_pismo_staranne"
    assert slugify("Żółć") == "zolc"


def test_profile_lifecycle(ctx):
    p = ctx.profiles.create("Moje pismo")
    assert p.id == "moje_pismo"
    assert ctx.workspace.profile_paths(p.id).raw.exists()
    q = ctx.profiles.create("Pismo szybkie")
    assert {x.id for x in ctx.profiles.list()} == {"moje_pismo", "pismo_szybkie"}
    with pytest.raises(ProfileError):
        ctx.profiles.create("moje pismo")  # case-insensitive duplicate
    renamed = ctx.profiles.rename(q.id, "Pismo staranne")
    assert renamed.name == "Pismo staranne" and renamed.id == q.id
    with pytest.raises(ProfileError):
        ctx.profiles.rename(q.id, "Moje pismo")
    ctx.profiles.update_settings(p.id, generation={"seed": 7})
    assert ctx.profiles.get(p.id).settings.generation == {"seed": 7}
    trash = ctx.profiles.delete(p.id)
    assert trash is not None and (trash / "data").exists()
    with pytest.raises(ProfileNotFoundError):
        ctx.profiles.get(p.id)


def test_profiles_do_not_share_data(ctx, tmp_path):
    a = ctx.profiles.create("A")
    b = ctx.profiles.create("B")
    img = tmp_path / "x.png"
    img.write_bytes(b"not really an image")
    ctx.repo.add_sample(a.id, None, 0, img, (0, 0, 10, 10), transcription="tekst a")
    assert len(ctx.repo.list_samples(a.id)) == 1
    assert ctx.repo.list_samples(b.id) == []
    assert ctx.repo.stats(b.id)["samples"] == 0


def test_user_settings_saved(ctx):
    ctx.save_user_settings({"ui": {"star_acknowledged": True}})
    assert ctx.config.ui.star_acknowledged is True
    assert "star_acknowledged: true" in ctx.local_config_path().read_text(encoding="utf-8")
    with pytest.raises(ConfigError):
        ctx.save_user_settings({"ui": {"preview_max_width": 5}})
