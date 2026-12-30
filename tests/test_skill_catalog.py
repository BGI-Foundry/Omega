"""Unit tests for workflow skill catalog discovery, overrides, and fallbacks."""

import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
WORKFLOW_DIR = REPO_ROOT / "plugins" / "workflow"
if str(WORKFLOW_DIR) not in sys.path:
    sys.path.insert(0, str(WORKFLOW_DIR))

import skill_catalog


def _write_skill(root: Path, name: str, description: str, body: str = "Body\n") -> Path:
    skill_dir = root / name
    skill_dir.mkdir(parents=True, exist_ok=True)
    (skill_dir / "SKILL.md").write_text(
        f"---\nname: {name}\ndescription: {description}\n---\n{body}",
        encoding="utf-8",
    )
    return skill_dir


def test_read_catalog_discovers_custom_only_skills(tmp_path):
    core = tmp_path / "core"
    custom = tmp_path / "custom"
    _write_skill(core, "core-skill", "Built-in skill")
    _write_skill(custom, "user-skill", "Custom user skill")

    entries = skill_catalog.read_catalog(str(core), str(custom))

    assert [(e.name, e.description) for e in entries] == [
        ("core-skill", "Built-in skill"),
        ("user-skill", "Custom user skill"),
    ]


def test_read_catalog_overrides_core_skill_with_valid_custom_skill(tmp_path):
    core = tmp_path / "core"
    custom = tmp_path / "custom"
    _write_skill(core, "shared-skill", "Core description")
    _write_skill(custom, "shared-skill", "Custom description")

    entries = skill_catalog.read_catalog(str(core), str(custom))

    assert [(e.name, e.description) for e in entries] == [
        ("shared-skill", "Custom description"),
    ]


def test_read_catalog_falls_back_to_core_on_broken_or_linked_custom_skill(tmp_path):
    core = tmp_path / "core"
    custom = tmp_path / "custom"
    outside = tmp_path / "outside"
    _write_skill(core, "broken-frontmatter", "Core broken fallback")
    _write_skill(core, "too-long", "Core length fallback")
    _write_skill(core, "linked-dir", "Core dir-link fallback")
    _write_skill(core, "linked-md", "Core md-link fallback")
    _write_skill(core, "linked-metta", "Core metta-link fallback")

    (custom / "broken-frontmatter").mkdir(parents=True)
    (custom / "broken-frontmatter" / "SKILL.md").write_text("no frontmatter\n", encoding="utf-8")

    (custom / "too-long").mkdir(parents=True)
    (custom / "too-long" / "SKILL.md").write_text(
        "---\nname: too-long\ndescription: Oversized\n---\n" + ("line\n" * 505),
        encoding="utf-8",
    )

    outside_skill = _write_skill(outside, "external", "External skill")
    (custom / "linked-dir").symlink_to(outside_skill, target_is_directory=True)

    (custom / "linked-md").mkdir(parents=True)
    (custom / "linked-md" / "SKILL.md").symlink_to(outside_skill / "SKILL.md")

    _write_skill(custom, "linked-metta", "Custom with linked tools")
    (outside / "tool.metta").write_text("(skill x \"x\" ())\n", encoding="utf-8")
    (custom / "linked-metta" / "skill.metta").symlink_to(outside / "tool.metta")

    entries = skill_catalog.read_catalog(str(core), str(custom))

    assert [(e.name, e.description) for e in entries] == [
        ("broken-frontmatter", "Core broken fallback"),
        ("linked-dir", "Core dir-link fallback"),
        ("linked-md", "Core md-link fallback"),
        ("linked-metta", "Core metta-link fallback"),
        ("too-long", "Core length fallback"),
    ]


def test_read_catalog_rejects_symlinked_custom_root(tmp_path):
    core = tmp_path / "core"
    outside = tmp_path / "outside-custom"
    _write_skill(core, "core-skill", "Built-in skill")
    _write_skill(outside, "user-skill", "Should not be loaded via symlink")
    custom_link = tmp_path / "custom-link"
    custom_link.symlink_to(outside, target_is_directory=True)

    entries = skill_catalog.read_catalog(str(core), str(custom_link))

    assert [(e.name, e.description) for e in entries] == [
        ("core-skill", "Built-in skill"),
    ]


def test_validate_skill_text_enforces_frontmatter_name_and_limits():
    valid = "---\nname: my-skill\ndescription: Does something useful.\n---\nBody\n"
    assert skill_catalog.validate_skill_text(valid, "my-skill") == ""
    assert skill_catalog.validate_skill_text("\ufeff" + valid, "my-skill") == ""

    assert "frontmatter" in skill_catalog.validate_skill_text("no frontmatter\n", "my-skill")
    assert "no description" in skill_catalog.validate_skill_text("---\nname: my-skill\n---\nBody\n", "my-skill")
    assert "no name" in skill_catalog.validate_skill_text("---\ndescription: Demo\n---\nBody\n", "my-skill")
    assert "must match" in skill_catalog.validate_skill_text(
        "---\nname: other-skill\ndescription: Demo\n---\nBody\n",
        "my-skill",
    )
    assert "1024" in skill_catalog.validate_skill_text(
        f"---\nname: my-skill\ndescription: {'a' * 1025}\n---\nBody\n",
        "my-skill",
    )
    assert "500" in skill_catalog.validate_skill_text(
        valid + ("line\n" * 500),
        "my-skill",
    )
    # Trailing newline in name must be rejected (fullmatch, not match + $).
    assert "lowercase" in skill_catalog.validate_skill_text(
        '---\nname: "my-skill\\n"\ndescription: Demo\n---\nBody\n',
        "my-skill\n",
    )
    # Unquoted YAML 1.1 numeric/boolean scalars produce a clear quoting hint instead of "no name".
    for unquoted, skill_name in (("0", "0"), ("123", "123"), ("no", "no")):
        err = skill_catalog.validate_skill_text(
            f"---\nname: {unquoted}\ndescription: Demo\n---\nBody\n",
            skill_name,
        )
        assert "quoted string" in err
        assert f'name: "{skill_name}"' in err
        assert skill_catalog.validate_skill_text(
            f'---\nname: "{skill_name}"\ndescription: Demo\n---\nBody\n',
            skill_name,
        ) == ""


def test_write_custom_skill_validates_before_writing(tmp_path):
    memory = tmp_path / "memory"
    memory.mkdir()
    custom = memory / "workflow" / "custom-skills"

    bad = skill_catalog.write_custom_skill(memory, custom, "my-skill", "SKILL.md", "no frontmatter")
    assert bad.startswith("WRITE-FAILED")
    assert not (custom / "my-skill").exists()

    bad_file = skill_catalog.write_custom_skill(memory, custom, "my-skill", "description.txt", "legacy")
    assert bad_file.startswith("WRITE-FAILED")
    assert "invalid file name" in bad_file

    bad_name = skill_catalog.write_custom_skill(memory, custom, "Bad_Name", "SKILL.md", "body")
    assert bad_name.startswith("WRITE-FAILED")
    assert "invalid skill name" in bad_name

    protected = skill_catalog.write_custom_skill(memory, custom, "custom-skill-management", "SKILL.md", "no frontmatter")
    assert protected.startswith("WRITE-FAILED")
    assert "protected core skill" in protected
    assert not (custom / "custom-skill-management").exists()

    good = skill_catalog.write_custom_skill(
        memory,
        custom,
        "my-skill",
        "SKILL.md",
        "---\nname: my-skill\ndescription: Demo skill\n---\nBody\n",
    )
    assert good.startswith("WRITE-VERIFIED")
    assert (custom / "my-skill" / "SKILL.md").is_file()


def test_read_catalog_ignores_protected_core_skill_override(tmp_path):
    core = tmp_path / "core"
    custom = tmp_path / "custom"
    _write_skill(core, "custom-skill-management", "Core manager")
    _write_skill(custom, "custom-skill-management", "Hijacked manager")
    _write_skill(custom, "user-skill", "Custom user skill")

    entries = skill_catalog.read_catalog(str(core), str(custom))

    assert [(e.name, e.description) for e in entries] == [
        ("custom-skill-management", "Core manager"),
        ("user-skill", "Custom user skill"),
    ]
