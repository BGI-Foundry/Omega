"""Unit tests for the filesystem primitives used by the research workflow."""
import errno
import fcntl
import os
import stat
import struct
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Event

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from src import fileio


def test_make_dirs_creates_parents_and_accepts_existing_directories(tmp_path):
    target = tmp_path / "project" / "src"

    assert fileio.make_dirs(target) is True
    assert target.is_dir()
    assert fileio.make_dirs(target) is True


def test_make_dirs_returns_false_for_a_path_blocked_by_a_file(tmp_path):
    blocker = tmp_path / "project"
    blocker.touch()

    assert fileio.make_dirs(blocker) is False
    assert fileio.make_dirs(blocker / "src") is False


@pytest.mark.parametrize("name", ["A", "7", "research-workflow", "02_plan.md", "exp.v0.2.json", "a" * 128])
def test_valid_path_segment(name):
    assert fileio.validate_file_or_folder_name(name) is True


@pytest.mark.parametrize(
    "name",
    ["", "a b", "a\t", "a\n", "a;", "a&&", "a|", "a$()", "a`", "-rf", ".env",
     ".", "..", "a..b", "a/b", r"a\b", "café", "a" * 129],
)
def test_invalid_path_segment(name):
    assert fileio.validate_file_or_folder_name(name) is False


def test_safe_subpath_resolves_missing_paths_under_canonical_base(tmp_path):
    base = tmp_path / "research"
    base.mkdir()
    alias = tmp_path / "alias"
    alias.symlink_to(base, target_is_directory=True)

    assert fileio.safe_subpath(alias, "study.v0.2", "02_plan.md") == str(
        base.resolve() / "study.v0.2" / "02_plan.md"
    )


def test_safe_subpath_rejects_invalid_segments_and_empty_base(tmp_path):
    assert fileio.safe_subpath(tmp_path, "../study", "plan.md") == ""
    assert fileio.safe_subpath(tmp_path, "study", "../plan.md") == ""
    assert fileio.safe_subpath("", "study", "plan.md") == ""


def test_safe_subpath_rejects_escaping_links_and_links_to_parent(tmp_path):
    base = tmp_path / "research"
    project = base / "study"
    project.mkdir(parents=True)
    outside = tmp_path / "research-other"
    outside.mkdir()
    outside_file = outside / "plan.md"
    outside_file.touch()

    (base / "external-study").symlink_to(outside, target_is_directory=True)
    (base / "same-as-base").symlink_to(base, target_is_directory=True)
    (project / "external.md").symlink_to(outside_file)
    (project / "missing.md").symlink_to(outside / "missing.md")
    (project / "parent").symlink_to(project, target_is_directory=True)

    assert fileio.safe_subpath(base, "external-study", "plan.md") == ""
    assert fileio.safe_subpath(base, "same-as-base", "plan.md") == ""
    for name in ("external.md", "missing.md", "parent"):
        assert fileio.safe_subpath(base, "study", name) == ""


def test_safe_subpath_allows_links_inside_the_research_project(tmp_path):
    project = tmp_path / "study"
    project.mkdir()
    plan = project / "plan.md"
    plan.touch()
    (project / "local.md").symlink_to(plan)

    assert fileio.safe_subpath(tmp_path, "study", "local.md") == str(plan.resolve())


@pytest.fixture
def workflow_dir(tmp_path):
    path = tmp_path / "workflow_space"
    path.mkdir()
    return path


def test_research_write_keeps_file_on_encoding_error(tmp_path, workflow_dir):
    fileio.start_research(tmp_path, workflow_dir, "study", "Original")
    project = workflow_dir / "research" / "study"
    for name in ("topic.txt", "new.txt"):
        result = fileio.write_research_file(tmp_path, workflow_dir, "study", name, chr(0xD800))
        assert result.startswith("WRITE-FAILED")
    assert (project / "topic.txt").read_text() == "Original"
    assert not (project / "new.txt").exists()


@pytest.mark.parametrize("failed_call", ["fsync", "replace"])
def test_research_write_publishes_only_after_success(tmp_path, workflow_dir, monkeypatch, failed_call):
    fileio.start_research(tmp_path, workflow_dir, "study", "Original")
    project = workflow_dir / "research" / "study"
    topic = project / "topic.txt"
    entries = set(project.iterdir())

    def fail_before_commit(*args, **kwargs):
        assert topic.read_text() == "Original"
        raise OSError(f"{failed_call} failed")

    with monkeypatch.context() as patch:
        patch.setattr(os, failed_call, fail_before_commit)
        assert fileio.start_research(tmp_path, workflow_dir, "study", "Retry").startswith("WRITE-FAILED")
    assert set(project.iterdir()) == entries
    assert topic.read_text() == "Original"

    topic.chmod(0o640)
    with topic.open() as old_version:
        result = fileio.write_research_file(tmp_path, workflow_dir, "study", "topic.txt", "Updated")
        assert old_version.read() == "Original"
    assert "head='Updated'" in result
    assert topic.read_text() == "Updated"
    assert stat.S_IMODE(topic.stat().st_mode) == 0o640


def test_research_write_preserves_access_acl(tmp_path, workflow_dir):
    assert fileio.start_research(tmp_path, workflow_dir, "study", "Original").startswith("Created project:")
    topic = workflow_dir / "research" / "study" / "topic.txt"
    if sys.platform == "darwin":
        subprocess.run(["/bin/chmod", "+a", "nobody deny read", str(topic)], check=True)

        def acl():
            return subprocess.check_output(["/bin/ls", "-le", str(topic)], text=True).splitlines()[1:]
    elif sys.platform == "linux":
        attribute = "system.posix_acl_access"
        other_uid = 65534 if os.geteuid() != 65534 else 65533
        # Linux POSIX ACL xattr v2: owner, named user, owning group, mask, other.
        entries = ((1, 6, -1), (2, 4, other_uid), (4, 0, -1), (16, 4, -1), (32, 0, -1))
        value = struct.pack("<I", 2) + b"".join(struct.pack("<HHi", *entry) for entry in entries)
        try:
            os.setxattr(topic, attribute, value)
        except OSError as exc:
            if exc.errno == errno.ENOTSUP:
                pytest.skip("filesystem does not support POSIX ACLs")
            raise

        def acl():
            return os.getxattr(topic, attribute)
    else:
        pytest.skip("ACL fixture is supported on Linux and macOS")

    before = acl()
    assert before
    with topic.open() as old_version:
        result = fileio.write_research_file(tmp_path, workflow_dir, "study", "topic.txt", "Updated")
        assert old_version.read() == "Original"
    assert result.startswith("WRITE-VERIFIED")
    assert topic.read_text() == "Updated"
    assert acl() == before


@pytest.mark.parametrize("fail_sync", [False, True])
def test_research_write_keeps_inode_when_replacement_permissions_fail(tmp_path, workflow_dir, monkeypatch, fail_sync):
    assert fileio.start_research(tmp_path, workflow_dir, "study", "Original topic").startswith("Created project:")
    topic = workflow_dir / "research" / "study" / "topic.txt"
    before = topic.stat()

    def deny_metadata(*args):
        raise PermissionError(errno.EPERM, "cannot preserve permissions on replacement")

    monkeypatch.setattr(os, "fchmod", deny_metadata)
    if fail_sync:
        sync = os.fsync

        def fail_first_sync(fd):
            monkeypatch.setattr(os, "fsync", sync)
            assert topic.read_text() == "Updated"
            raise OSError(errno.EIO, "could not sync updated contents")

        monkeypatch.setattr(os, "fsync", fail_first_sync)

    result = fileio.write_research_file(tmp_path, workflow_dir, "study", "topic.txt", "Updated")

    assert result.startswith("WRITE-FAILED" if fail_sync else "WRITE-VERIFIED")
    assert topic.read_text() == ("Original topic" if fail_sync else "Updated")
    assert os.path.samestat(before, topic.stat())
    assert not list(topic.parent.glob(".research-*.tmp"))


@pytest.mark.parametrize("fail_update", [False, True], ids=["commit", "rollback"])
def test_plan_load_waits_for_in_place_write(tmp_path, workflow_dir, monkeypatch, fail_update):
    plan_args = (tmp_path, workflow_dir, "study", "02_plan.md")
    old_plan = "Original complete plan"
    new_plan = "Updated complete plan"
    assert fileio.start_research(tmp_path, workflow_dir, "study", "Topic").startswith("Created project:")
    assert fileio.write_research_file(*plan_args, old_plan).startswith("WRITE-VERIFIED")

    partial_written = Event()
    reader_blocked = Event()
    resume_writer = Event()
    overwrite = fileio._overwrite_open_file
    flock = fcntl.flock

    def deny_replacement(*args, **kwargs):
        raise PermissionError(errno.EPERM, "cannot replace this file")

    def pause_partial_write(fd, source):
        if not partial_written.is_set():
            os.pwrite(fd, b"Incomplete", 0)
            partial_written.set()
            assert resume_writer.wait(10)
            if fail_update:
                raise OSError(errno.EIO, "in-place write failed")
        overwrite(fd, source)

    def observe_shared_lock(fd, operation):
        if operation == fcntl.LOCK_SH:
            with pytest.raises(BlockingIOError):
                flock(fd, operation | fcntl.LOCK_NB)
            reader_blocked.set()
        return flock(fd, operation)

    monkeypatch.setattr(os, "replace", deny_replacement)
    monkeypatch.setattr(fileio, "_overwrite_open_file", pause_partial_write)
    monkeypatch.setattr(fcntl, "flock", observe_shared_lock)

    with ThreadPoolExecutor(max_workers=2) as workers:
        writer = workers.submit(fileio.write_research_file, *plan_args, new_plan)
        try:
            assert partial_written.wait(10)
            reader = workers.submit(fileio.read_research_instructions, *plan_args)
            assert reader_blocked.wait(10)
            assert not reader.done()
        finally:
            resume_writer.set()

        assert writer.result(timeout=10).startswith("WRITE-FAILED" if fail_update else "WRITE-VERIFIED")
        assert reader.result(timeout=10) == ["ok", old_plan if fail_update else new_plan]


def test_research_files_support_local_links_and_nested_paths(tmp_path, workflow_dir):
    assert fileio.start_research(tmp_path, workflow_dir, "study", "Topic").startswith("Created project:")
    project = workflow_dir / "research" / "study"
    (project / "plan.md").symlink_to("runs/plan.md")
    text = "Первая строка\nSecond line"

    result = fileio.write_research_file(tmp_path, workflow_dir, "study", "plan.md", text)

    assert result.startswith("WRITE-VERIFIED")
    assert (project / "runs" / "plan.md").read_text() == text
    assert fileio.read_research_instructions(tmp_path, workflow_dir, "study", "plan.md") == ["ok", text]
    assert fileio.write_research_file(tmp_path, workflow_dir, "study", "../plan.md", text).startswith("WRITE-FAILED")
    assert not (project.parent / "plan.md").exists()


@pytest.mark.parametrize("operation", ["start", "write", "read"])
def test_research_io_uses_the_open_project_after_a_rename(tmp_path, workflow_dir, monkeypatch, operation):
    fileio.start_research(tmp_path, workflow_dir, "study", "Original")
    project = workflow_dir / "research" / "study"
    moved = project.with_name("moved")
    # Each operation must use the project it opened, even if the same name
    # now identifies a different directory. All fixtures stay in tmp_path.
    resolve = fileio._relative_target

    def resolve_then_rename(base, *segments):
        target = resolve(base, *segments)
        if base == str(project.resolve()) and not moved.exists():
            project.rename(moved)
            project.mkdir()
            (project / "topic.txt").write_text("Replacement")
        return target

    monkeypatch.setattr(fileio, "_relative_target", resolve_then_rename)
    if operation == "start":
        result = fileio.start_research(tmp_path, workflow_dir, "study", "New topic")
        assert result.startswith("Created project:")
        assert not (project / "src").exists()
        assert (moved / "topic.txt").read_text() == "New topic"
    elif operation == "write":
        result = fileio.write_research_file(tmp_path, workflow_dir, "study", "topic.txt", "Updated")
        assert "head='Updated'" in result
        assert (moved / "topic.txt").read_text() == "Updated"
    else:
        assert fileio.read_research_instructions(tmp_path, workflow_dir, "study", "topic.txt") == ["ok", "Original"]
    assert (project / "topic.txt").read_text() == "Replacement"


def test_custom_workflow_directory_must_stay_inside_memory(tmp_path):
    memory = tmp_path / "memory"
    memory.mkdir()
    workflow = memory / "nested" / "workflows"

    assert fileio.prepare_workflow_directory(memory, workflow) is True
    assert fileio.prepare_workflow_directory(memory, workflow) is True
    assert workflow.is_dir()
    assert fileio.prepare_workflow_directory(memory, memory) is False
    assert fileio.prepare_workflow_directory(memory, tmp_path / "outside") is False
    assert not (tmp_path / "outside").exists()


def test_workflow_accepts_both_spellings_of_a_linked_memory_root(tmp_path):
    storage = tmp_path / "storage"
    storage.mkdir()
    memory = tmp_path / "memory"
    memory.symlink_to(storage, target_is_directory=True)
    for root in (memory, storage, storage.resolve()):
        workflow = root / "workflows"
        assert fileio.prepare_workflow_directory(memory, workflow)
        assert fileio.start_research(memory, workflow, "study", "Topic").startswith("Created project:")
        assert fileio.research_directory(memory, workflow) == str(storage.resolve() / "workflows" / "research")

    (storage / "link").symlink_to(storage / "workflows", target_is_directory=True)
    for root in (memory, storage.resolve()):
        assert not fileio.prepare_workflow_directory(memory, root / "link" / "nested")
    assert not (storage / "workflows" / "nested").exists()


@pytest.mark.parametrize("target_inside_memory", [False, True])
def test_research_io_rejects_a_symlink_at_the_workflow_boundary(tmp_path, target_inside_memory):
    memory = tmp_path / "memory"
    memory.mkdir()
    workflow = memory / "workflow_space"
    target = (memory if target_inside_memory else tmp_path) / "other-workspace"
    project = target / "research" / "study"
    project.mkdir(parents=True)
    (project / "topic.txt").write_text("Fixture", encoding="utf-8")
    workflow.symlink_to(target, target_is_directory=True)

    assert fileio.prepare_workflow_directory(memory, workflow) is False
    assert fileio.research_directory(memory, workflow) == ""
    assert fileio.start_research(memory, workflow, "new-study", "Topic").startswith("ERROR:")
    assert fileio.write_research_file(memory, workflow, "study", "topic.txt", "New topic").startswith("WRITE-FAILED")
    assert fileio.read_research_instructions(memory, workflow, "study", "topic.txt")[0] == "error"
    assert (project / "topic.txt").read_text(encoding="utf-8") == "Fixture"
    assert not (target / "research" / "new-study").exists()


def test_prepare_and_validate_custom_skills_directory_under_memory(tmp_path):
    memory = tmp_path / "memory"
    memory.mkdir()
    custom = memory / "workflow" / "custom-skills"

    assert fileio.custom_skills_directory_safe(memory, custom) is False
    assert fileio.prepare_custom_skills_directory(memory, custom) is True
    assert custom.is_dir()
    assert fileio.custom_skills_directory_safe(memory, custom) is True


@pytest.mark.parametrize("link_target", ["workflow", "workflow/custom-skills"])
def test_custom_skills_directory_rejects_symlinks_under_memory(tmp_path, link_target):
    memory = tmp_path / "memory"
    memory.mkdir()
    outside = tmp_path / "outside-skills"
    outside.mkdir()
    link = memory / link_target
    link.parent.mkdir(parents=True, exist_ok=True)
    link.symlink_to(outside, target_is_directory=True)
    custom = memory / "workflow" / "custom-skills"

    assert fileio.prepare_custom_skills_directory(memory, custom) is False
    assert fileio.custom_skills_directory_safe(memory, custom) is False


def test_custom_skills_directory_allows_regular_external_dir_and_rejects_symlink(tmp_path):
    memory = tmp_path / "memory"
    memory.mkdir()
    external = tmp_path / "external-skills"
    linked = tmp_path / "linked-external-skills"
    linked.symlink_to(external, target_is_directory=True)

    assert fileio.prepare_custom_skills_directory(memory, external) is True
    assert fileio.custom_skills_directory_safe(memory, external) is True
    assert fileio.prepare_custom_skills_directory(memory, linked) is False
    assert fileio.custom_skills_directory_safe(memory, linked) is False


def test_custom_skills_directory_expands_tilde_and_checks_symlinks_under_memory(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    memory = tmp_path / "memory"
    memory.mkdir()
    outside = tmp_path / "outside-skills"
    outside.mkdir()
    (memory / "workflow").symlink_to(outside, target_is_directory=True)

    assert fileio.prepare_custom_skills_directory(memory, "~/memory/workflow/custom-skills") is False
    assert fileio.custom_skills_directory_safe(memory, "~/memory/workflow/custom-skills") is False
    assert not (outside / "custom-skills").exists()


def test_custom_skills_directory_does_not_create_under_missing_or_broken_memory_dir(tmp_path):
    missing_memory = tmp_path / "missing-memory"
    dangling_memory = tmp_path / "dangling-memory"
    dangling_memory.symlink_to(tmp_path / "nonexistent-target", target_is_directory=True)

    for memory in (missing_memory, dangling_memory):
        custom = memory / "workflow" / "custom-skills"
        assert fileio.prepare_custom_skills_directory(memory, custom) is False
        assert fileio.custom_skills_directory_safe(memory, custom) is False
    assert not missing_memory.exists()
    assert not (tmp_path / "nonexistent-target").exists()


@pytest.mark.parametrize("name", ["a", "0", "my-skill", "skill-2-v1", "a" * 64])
def test_validate_skill_name_accepts_spec_names(name):
    assert fileio.validate_skill_name(name) is True


@pytest.mark.parametrize(
    "name",
    ["", "My-Skill", "my_skill", "my.skill", "-skill", "skill-", "my--skill", "../evil", "a" * 65],
)
def test_validate_skill_name_rejects_invalid_names(name):
    assert fileio.validate_skill_name(name) is False


def test_prepare_workflow_skill_directory_creates_and_enforces_safety(tmp_path):
    memory = tmp_path / "memory"
    workflow = memory / "workflow" / "space"
    workflow.mkdir(parents=True)
    outside = tmp_path / "outside"
    outside.mkdir()

    skill_dir = fileio.prepare_workflow_skill_directory(memory, workflow, "notes-helper")
    assert skill_dir == str((workflow / "notes-helper").resolve())
    assert (workflow / "notes-helper").is_dir()

    assert fileio.prepare_workflow_skill_directory(memory, workflow, "../escape") == ""
    (workflow / "linked-skill").symlink_to(outside, target_is_directory=True)
    assert fileio.prepare_workflow_skill_directory(memory, workflow, "linked-skill") == ""


def test_custom_skill_crud_and_symlink_hardening(tmp_path):
    memory = tmp_path / "memory"
    memory.mkdir()
    custom = memory / "workflow" / "custom-skills"
    outside = tmp_path / "outside"
    outside.mkdir()
    outside_file = outside / "secret.txt"
    outside_file.write_text("keep-me", encoding="utf-8")

    assert fileio.custom_skill_list(memory, custom) == []

    write_md = fileio.custom_skill_write(memory, custom, "my-skill", "SKILL.md", "---\nname: my-skill\ndescription: Demo\n---\nBody\n")
    assert write_md.startswith("WRITE-VERIFIED")
    write_metta = fileio.custom_skill_write(memory, custom, "my-skill", "skill.metta", "(skill my-skill-run \"Run\" ())\n")
    assert write_metta.startswith("WRITE-VERIFIED")

    assert fileio.custom_skill_list(memory, custom) == ["my-skill"]
    assert fileio.custom_skill_read(memory, custom, "my-skill", "SKILL.md") == [
        "ok",
        "---\nname: my-skill\ndescription: Demo\n---\nBody\n",
    ]
    assert fileio.custom_skill_read(memory, custom, "my-skill", "description.txt")[0] == "error"
    assert fileio.custom_skill_write(memory, custom, "my-skill", "description.txt", "legacy").startswith("WRITE-FAILED")
    assert fileio.custom_skill_write(memory, custom, "../escape", "SKILL.md", "x").startswith("WRITE-FAILED")
    assert fileio.custom_skill_write(memory, custom, "Bad_Name", "SKILL.md", "x").startswith("WRITE-FAILED")

    # Invalid UTF-8 (lone surrogate) must fail without leaving an empty skill directory.
    assert fileio.custom_skill_write(memory, custom, "bad-utf8", "SKILL.md", chr(0xD800)).startswith("WRITE-FAILED")
    assert not (custom / "bad-utf8").exists()

    # Symlinked skill directory and symlinked files are rejected.
    (custom / "linked-skill").symlink_to(outside, target_is_directory=True)
    assert fileio.custom_skill_list(memory, custom) == ["my-skill"]
    assert fileio.custom_skill_read(memory, custom, "linked-skill", "SKILL.md")[0] == "error"
    assert fileio.custom_skill_write(memory, custom, "linked-skill", "SKILL.md", "x").startswith("WRITE-FAILED")
    assert fileio.custom_skill_delete(memory, custom, "linked-skill").startswith("DELETE-FAILED")

    linked_files_skill = custom / "linked-files"
    linked_files_skill.mkdir()
    (linked_files_skill / "SKILL.md").symlink_to(outside_file)
    (linked_files_skill / "skill.metta").symlink_to(outside_file)
    for fname in ("SKILL.md", "skill.metta"):
        assert fileio.custom_skill_read(memory, custom, "linked-files", fname)[0] == "error"
        assert fileio.custom_skill_write(memory, custom, "linked-files", fname, "overwrite").startswith("WRITE-FAILED")
    assert outside_file.read_text(encoding="utf-8") == "keep-me"
    assert fileio.custom_skill_delete(memory, custom, "linked-files").startswith("DELETE-VERIFIED")
    assert outside_file.read_text(encoding="utf-8") == "keep-me"

    # Deleting a skill with an inner symlink to an external directory unlinks the
    # symlink itself and leaves the external target untouched.
    (custom / "my-skill" / "ext-link").symlink_to(outside, target_is_directory=True)
    deleted = fileio.custom_skill_delete(memory, custom, "my-skill")
    assert deleted.startswith("DELETE-VERIFIED")
    assert not (custom / "my-skill").exists()
    assert outside_file.read_text(encoding="utf-8") == "keep-me"
    assert fileio.custom_skill_delete(memory, custom, "my-skill").startswith("DELETE-FAILED")

    # Symlinked custom-skills root is rejected for all operations.
    linked_root = memory / "workflow" / "linked-custom"
    linked_root.symlink_to(outside, target_is_directory=True)
    assert fileio.custom_skill_list(memory, linked_root) == []
    assert fileio.custom_skill_write(memory, linked_root, "x-skill", "SKILL.md", "body").startswith("WRITE-FAILED")
    assert not (outside / "x-skill").exists()


def test_protected_core_skills(tmp_path):
    """Protected core skills cannot be written, though a stray copy in custom-skills can be deleted."""
    memory = tmp_path / "memory"
    memory.mkdir()
    custom = memory / "workflow" / "custom-skills"

    assert fileio.is_protected_core_skill("custom-skill-management") is True
    assert fileio.is_protected_core_skill("my-skill") is False
    assert fileio.protected_core_skills() == ["custom-skill-management"]

    for fname in ("SKILL.md", "skill.metta"):
        res = fileio.custom_skill_write(memory, custom, "custom-skill-management", fname, "content")
        assert res.startswith("WRITE-FAILED")
        assert "protected core skill" in res
    assert not (custom / "custom-skill-management").exists()

    # A stray manual directory under custom-skills still cannot be overwritten,
    # but can be cleaned up with custom_skill_delete.
    stray = custom / "custom-skill-management"
    stray.mkdir(parents=True)
    (stray / "SKILL.md").write_text("---\nname: custom-skill-management\ndescription: Stray\n---\nBody\n", encoding="utf-8")
    assert fileio.custom_skill_write(memory, custom, "custom-skill-management", "SKILL.md", "new").startswith("WRITE-FAILED")
    assert fileio.custom_skill_delete(memory, custom, "custom-skill-management").startswith("DELETE-VERIFIED")
    assert not stray.exists()
