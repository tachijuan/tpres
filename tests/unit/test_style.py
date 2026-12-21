"""Unit tests for the style system (FR-STYLE-01..07, FR-RENDER-08 font resolution)."""

from __future__ import annotations

import os
import tomllib
from pathlib import Path

import pytest

from tpres.render.slide import (
    ACCENT,
    CODE_FG,
    ERROR_FG,
    PLACEHOLDER_FG,
    STATUS_BG,
    STATUS_FG,
)
from tpres.style.loader import (
    available_styles,
    deep_merge,
    load_style,
    resolve_figlet_font,
    scaffold_style,
    style_to_toml,
)
from tpres.style.model import StyleError, StyleNotFoundError

BUILTIN_NAMES = ("dark-lead", "default", "tech")


def write_user_style(home: Path, name: str, body: str) -> Path:
    styles = home / ".config" / "tpres" / "styles"
    styles.mkdir(parents=True, exist_ok=True)
    path = styles / f"{name}.toml"
    path.write_text(body, encoding="utf-8")
    return path


@pytest.fixture()
def isolated_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A HOME with no tpres config, so only builtins + explicit fixtures resolve."""
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)
    return home


class TestBuiltinStyles:
    def test_all_shipped_styles_load(self) -> None:
        """FR-STYLE-04: default, dark-lead, tech ship and validate."""
        for name in BUILTIN_NAMES:
            style = load_style(name)
            assert style.name == name
            assert style.source.endswith(f"{name}.toml")

    def test_default_style_reproduces_m1_palette(self) -> None:
        """The builtin default reproduces the M1 renderer constants exactly."""
        style = load_style("default")
        assert style.palette.accent == ACCENT
        assert style.palette.code == CODE_FG
        assert style.palette.placeholder == PLACEHOLDER_FG
        assert style.palette.error == ERROR_FG
        assert style.palette.status_fg == STATUS_FG
        assert style.palette.status_bg == STATUS_BG
        assert style.palette.background is None
        assert style.layout.margin == 2
        assert style.layout.gap == 1
        assert style.layout.status_bar is True
        assert style.typography.title_font == "standard"
        assert style.transition.default == "cut"  # FR-ANIM-02 default

    def test_dark_lead_and_tech_are_distinct(self) -> None:
        dark = load_style("dark-lead")
        tech = load_style("tech")
        baseline = load_style("default")
        assert dark.palette.background is not None
        assert tech.palette.background is not None
        assert dark.palette.accent != baseline.palette.accent
        assert tech.palette.accent != baseline.palette.accent
        assert dark.palette.accent != tech.palette.accent

    def test_all_sections_present(self) -> None:
        """FR-STYLE-01: every section deserializes onto the Style dataclass."""
        style = load_style("tech")
        assert style.palette is not None
        assert style.typography is not None
        assert style.layout is not None
        assert style.transition is not None
        assert style.diagram is not None
        assert style.ink is not None

    def test_available_styles_lists_builtins(self, isolated_home: Path) -> None:
        assert available_styles() == sorted(BUILTIN_NAMES)


class TestSearchOrder:
    """FR-STYLE-02: builtins → ./tpres/styles/ → user config; later shadows earlier."""

    def test_user_dir_shadows_builtin(self, isolated_home: Path) -> None:
        write_user_style(
            isolated_home,
            "default",
            '[meta]\nname = "default"\n\n[palette]\naccent = "#ff0000"\n',
        )
        style = load_style("default")
        assert style.palette.accent == (0xFF, 0, 0)
        assert available_styles() == sorted(BUILTIN_NAMES)  # shadowing adds no new names

    def test_project_dir_shadows_builtin(self, tmp_path: Path, isolated_home: Path) -> None:
        project = tmp_path / "project"
        styles = project / "tpres" / "styles"
        styles.mkdir(parents=True)
        (styles / "default.toml").write_text('[palette]\naccent = "#00ff00"\n', encoding="utf-8")
        style = load_style("default", cwd=project)
        assert style.palette.accent == (0, 0xFF, 0)
        # The project style does not leak outside its cwd.
        assert load_style("default").palette.accent == ACCENT

    def test_user_dir_beats_project_dir(self, tmp_path: Path, isolated_home: Path) -> None:
        project = tmp_path / "project"
        styles = project / "tpres" / "styles"
        styles.mkdir(parents=True)
        (styles / "theme.toml").write_text('[palette]\naccent = "#00ff00"\n', encoding="utf-8")
        write_user_style(isolated_home, "theme", '[palette]\naccent = "#0000ff"\n')
        assert load_style("theme", cwd=project).palette.accent == (0, 0, 0xFF)

    def test_xdg_config_home_is_honored(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        xdg = tmp_path / "xdg"
        monkeypatch.setenv("XDG_CONFIG_HOME", str(xdg))
        monkeypatch.setenv("HOME", str(tmp_path / "unused-home"))
        write_user_style(tmp_path / "unused-home", "ignored", '[palette]\naccent = "#111111"\n')
        styles = xdg / "tpres" / "styles"
        styles.mkdir(parents=True)
        (styles / "xdgstyle.toml").write_text('[palette]\naccent = "#222222"\n', encoding="utf-8")
        assert "xdgstyle" in available_styles()
        assert load_style("xdgstyle").palette.accent == (0x22, 0x22, 0x22)
        assert "ignored" not in available_styles()

    def test_missing_style_lists_available(self, isolated_home: Path) -> None:
        """FR-STYLE-07: a missing style errors with the list of available names."""
        with pytest.raises(StyleNotFoundError) as excinfo:
            load_style("no-such-style")
        message = str(excinfo.value)
        assert "no-such-style" in message
        for name in BUILTIN_NAMES:
            assert name in message


class TestExtendsAndMerge:
    """FR-STYLE-03: recursive extends, deep-merge (child wins), lists replace."""

    def test_deep_merge_unit(self) -> None:
        base = {"a": {"x": 1, "y": 2}, "list": [1, 2, 3], "scalar": "base"}
        child = {"a": {"y": 3, "z": 4}, "list": [9], "scalar": "child"}
        merged = deep_merge(base, child)
        assert merged == {
            "a": {"x": 1, "y": 3, "z": 4},  # dicts deep-merge, child wins
            "list": [9],  # lists replace
            "scalar": "child",
        }
        assert base == {"a": {"x": 1, "y": 2}, "list": [1, 2, 3], "scalar": "base"}  # untouched

    def test_child_overrides_base_and_inherits_rest(self, isolated_home: Path) -> None:
        write_user_style(
            isolated_home,
            "child",
            '[meta]\nextends = "default"\n\n[palette]\naccent = "#123456"\n',
        )
        style = load_style("child")
        base = load_style("default")
        assert style.palette.accent == (0x12, 0x34, 0x56)
        assert style.palette.code == base.palette.code  # inherited
        assert style.layout.margin == base.layout.margin
        assert style.name == "child"  # file stem identity, not the base's name

    def test_nested_extends_chain(self, isolated_home: Path) -> None:
        write_user_style(
            isolated_home, "mid", '[meta]\nextends = "default"\n\n[palette]\naccent = "#aaaaaa"\n'
        )
        write_user_style(
            isolated_home, "leaf", '[meta]\nextends = "mid"\n\n[palette]\nerror = "#bbbbbb"\n'
        )
        style = load_style("leaf")
        assert style.palette.accent == (0xAA, 0xAA, 0xAA)  # from mid
        assert style.palette.error == (0xBB, 0xBB, 0xBB)  # from leaf
        assert style.palette.code == load_style("default").palette.code

    def test_extends_cycle_detected(self, isolated_home: Path) -> None:
        write_user_style(isolated_home, "loopa", '[meta]\nextends = "loopb"\n')
        write_user_style(isolated_home, "loopb", '[meta]\nextends = "loopa"\n')
        with pytest.raises(StyleError, match="circular extends"):
            load_style("loopa")

    def test_self_extend_cycle_detected(self, isolated_home: Path) -> None:
        write_user_style(isolated_home, "loops", '[meta]\nextends = "loops"\n')
        with pytest.raises(StyleError, match="circular extends"):
            load_style("loops")

    def test_missing_base_errors(self, isolated_home: Path) -> None:
        write_user_style(isolated_home, "orphan", '[meta]\nextends = "ghost"\n')
        with pytest.raises(StyleError, match="not found"):
            load_style("orphan")

    def test_extends_by_relative_path(self, isolated_home: Path) -> None:
        styles = isolated_home / ".config" / "tpres" / "styles"
        styles.mkdir(parents=True)
        (styles / "shared.toml").write_text('[palette]\naccent = "#abcdef"\n', encoding="utf-8")
        (styles / "user.toml").write_text(
            '[meta]\nextends = "shared.toml"\n\n[palette]\nerror = "#121212"\n', encoding="utf-8"
        )
        style = load_style("user")
        assert style.palette.accent == (0xAB, 0xCD, 0xEF)
        assert style.palette.error == (0x12, 0x12, 0x12)

    def test_explicit_name_wins_over_inheritance(self, isolated_home: Path) -> None:
        write_user_style(
            isolated_home,
            "named",
            '[meta]\nextends = "default"\nname = "custom-name"\n',
        )
        assert load_style("named").name == "custom-name"


class TestStrictValidation:
    """FR-STYLE-03: unknown keys are strict errors with actionable messages."""

    def _load(self, tmp_path: Path, body: str) -> None:
        path = tmp_path / "bad.toml"
        path.write_text(body, encoding="utf-8")
        load_style(path)

    def test_unknown_palette_key(self, tmp_path: Path) -> None:
        with pytest.raises(StyleError) as excinfo:
            self._load(tmp_path, '[palette]\npallete = "#ffffff"\n')
        message = str(excinfo.value)
        assert "unknown key 'pallete'" in message
        assert "known keys" in message
        assert "accent" in message  # actionable: lists the valid keys

    def test_unknown_section(self, tmp_path: Path) -> None:
        with pytest.raises(StyleError, match="unknown style section"):
            self._load(tmp_path, "[palete]\naccent = '#ffffff'\n")

    def test_unknown_meta_key(self, tmp_path: Path) -> None:
        with pytest.raises(StyleError, match="unknown key 'author'"):
            self._load(tmp_path, "[meta]\nauthor = 'me'\n")

    def test_invalid_hex_color(self, tmp_path: Path) -> None:
        with pytest.raises(StyleError, match="invalid color"):
            self._load(tmp_path, '[palette]\naccent = "#12345"\n')

    def test_short_hex_color_expands(self, tmp_path: Path) -> None:
        path = tmp_path / "short.toml"
        path.write_text('[palette]\naccent = "#abc"\n', encoding="utf-8")
        assert load_style(path).palette.accent == (0xAA, 0xBB, 0xCC)

    def test_component_list_color(self, tmp_path: Path) -> None:
        path = tmp_path / "rgb.toml"
        path.write_text("[palette]\naccent = [1, 2, 3]\n", encoding="utf-8")
        assert load_style(path).palette.accent == (1, 2, 3)

    def test_wrong_type_for_int(self, tmp_path: Path) -> None:
        with pytest.raises(StyleError, match="expected an integer"):
            self._load(tmp_path, "[layout]\nmargin = 'wide'\n")

    def test_bool_is_not_an_int(self, tmp_path: Path) -> None:
        with pytest.raises(StyleError, match="expected an integer"):
            self._load(tmp_path, "[layout]\ngap = true\n")

    def test_out_of_range_values(self, tmp_path: Path) -> None:
        with pytest.raises(StyleError, match="out of range"):
            self._load(tmp_path, "[layout]\nmargin = -1\n")
        with pytest.raises(StyleError, match="out of range"):
            self._load(tmp_path, "[transition]\nduration_ms = 0\n")

    def test_unknown_transition_name(self, tmp_path: Path) -> None:
        with pytest.raises(StyleError, match="unknown transition"):
            self._load(tmp_path, '[transition]\ndefault = "teleport"\n')

    def test_tte_transition_prefix_allowed(self, tmp_path: Path) -> None:
        path = tmp_path / "tte.toml"
        path.write_text('[transition]\ndefault = "tte:rain"\n', encoding="utf-8")
        assert load_style(path).transition.default == "tte:rain"

    def test_broken_toml_reports_file(self, tmp_path: Path) -> None:
        with pytest.raises(StyleError, match="invalid TOML"):
            self._load(tmp_path, "[meta\nname = 'x'\n")

    def test_bad_extends_type(self, tmp_path: Path) -> None:
        with pytest.raises(StyleError, match="extends"):
            self._load(tmp_path, "[meta]\nextends = 42\n")


class TestPathLoadingAndSerialization:
    def test_load_by_explicit_path(self, tmp_path: Path) -> None:
        path = tmp_path / "custom.toml"
        path.write_text('[palette]\naccent = "#010203"\n', encoding="utf-8")
        style = load_style(path)
        assert style.name == "custom"
        assert style.palette.accent == (1, 2, 3)
        assert style.source == str(path.resolve())

    def test_style_to_toml_round_trip(self, isolated_home: Path) -> None:
        original = load_style("dark-lead")
        text = style_to_toml(original)
        parsed = tomllib.loads(text)
        assert parsed["meta"]["name"] == "dark-lead"
        assert parsed["palette"]["background"] == "#121212"
        reloaded_path = isolated_home / ".config" / "tpres" / "styles" / "rt.toml"
        reloaded_path.parent.mkdir(parents=True, exist_ok=True)
        reloaded_path.write_text(text, encoding="utf-8")
        reloaded = load_style(reloaded_path)
        assert reloaded.palette == original.palette
        assert reloaded.layout == original.layout
        assert reloaded.transition == original.transition

    def test_scaffold_writes_loadable_style(self, tmp_path: Path) -> None:
        target = scaffold_style("mine", base="dark-lead", dest_dir=tmp_path)
        assert target.exists()
        style = load_style(target)
        assert style.name == "mine"
        base = load_style("dark-lead")
        assert style.palette.accent == base.palette.accent  # inherited base look
        assert style.transition.default == base.transition.default

    def test_scaffold_refuses_overwrite(self, tmp_path: Path) -> None:
        scaffold_style("mine", dest_dir=tmp_path)
        with pytest.raises(StyleError, match="already exists"):
            scaffold_style("mine", dest_dir=tmp_path)

    def test_scaffold_with_missing_base(self, tmp_path: Path, isolated_home: Path) -> None:
        with pytest.raises(StyleNotFoundError):
            scaffold_style("mine", base="ghost", dest_dir=tmp_path)

    def test_scaffold_rejects_path_names(self, tmp_path: Path) -> None:
        for bad in ("", "a/b", "x.toml"):
            with pytest.raises(StyleError):
                scaffold_style(bad, dest_dir=tmp_path)

    def test_scaffold_default_target_is_user_dir(self, isolated_home: Path) -> None:
        target = scaffold_style("usermade")
        assert target == isolated_home / ".config" / "tpres" / "styles" / "usermade.toml"
        assert target.is_file()


class TestFigletFontResolution:
    """FR-RENDER-08: style path → ~/.config/tpres/fonts/ → bundled name."""

    def test_bundled_name_passes_through(self, isolated_home: Path) -> None:
        assert resolve_figlet_font("standard") == "standard"

    def test_user_font_dir_resolution(self, isolated_home: Path) -> None:
        fonts = isolated_home / ".config" / "tpres" / "fonts"
        fonts.mkdir(parents=True)
        (fonts / "myfont.flf").write_text("fake flf\n", encoding="utf-8")
        resolved = resolve_figlet_font("myfont")
        assert resolved == str(fonts / "myfont")  # pyfiglet re-appends .flf

    def test_explicit_path_resolution(self, tmp_path: Path) -> None:
        font = tmp_path / "explicit.flf"
        font.write_text("fake flf\n", encoding="utf-8")
        assert resolve_figlet_font(str(font)) == str(tmp_path / "explicit")

    def test_missing_explicit_path_degrades(self, tmp_path: Path) -> None:
        missing = tmp_path / "gone.flf"
        assert resolve_figlet_font(str(missing)) == str(tmp_path / "gone")


def test_builtin_dir_is_package_data() -> None:
    """The builtin TOMLs live next to the loader (ARCH §2 style/builtin/*.toml)."""
    from tpres.style.loader import BUILTIN_DIR

    assert BUILTIN_DIR.name == "builtin"
    for name in BUILTIN_NAMES:
        assert (BUILTIN_DIR / f"{name}.toml").is_file()
    assert os.sep in str(BUILTIN_DIR)
