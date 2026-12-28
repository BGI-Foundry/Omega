import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest


REPO_ROOT = Path(__file__).resolve().parents[1]
LAUNCHER = REPO_ROOT / "scripts" / "omega"
IMAGE = "test/omega:new"

FAKE_DOCKER = r'''#!/usr/bin/env python3
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

MEMORY_PATH = "/PeTTa/repos/Omega/memory"
PROMPTS_PATH = "/PeTTa/repos/Omega/prompts"
root = Path(os.environ["FAKE_DOCKER_ROOT"])
volumes = root / "volumes"
containers = root / "containers"
mounts_dir = root / "mounts"
args = sys.argv[1:]

with open(root / "calls.log", "a", encoding="utf-8") as log:
    log.write(" ".join(args) + "\n")


def volume(name):
    return volumes / name


def containers_using(name):
    return sorted(
        path.name for path in mounts_dir.iterdir()
        if name in path.read_text().split()
    )


if args[:2] == ["volume", "inspect"]:
    if "--format" in args and (root / "state-volume-label").exists():
        print((root / "state-volume-label").read_text())
    sys.exit(0 if volume(args[-1]).is_dir() else 1)
if args[:2] == ["volume", "create"]:
    if "--label" in args and not volume(args[-1]).exists():
        (root / "state-volume-label").write_text(args[args.index("--label") + 1].split("=")[1])
    volume(args[-1]).mkdir(parents=True, exist_ok=True)
    print(args[2])
    sys.exit(0)
if args[:2] == ["volume", "rm"]:
    if not volume(args[2]).is_dir():
        sys.exit(1)
    users = containers_using(args[2])
    if users:
        ids = ", ".join(format(abs(hash(user)), "x") for user in users)
        print(f"Error response from daemon: remove {args[2]}: volume is in use - [{ids}]", file=sys.stderr)
        sys.exit(1)
    shutil.rmtree(volume(args[2]))
    sys.exit(0)
if args[:1] == ["rm"]:
    name = args[-1]
    if not (containers / name).exists():
        print(f"Error response from daemon: No such container: {name}", file=sys.stderr)
        sys.exit(0 if "-f" in args else 1)
    (containers / name).unlink()
    (mounts_dir / name).unlink(missing_ok=True)
    sys.exit(0)
if args[:1] == ["stop"]:
    sys.exit(0 if (containers / args[-1]).exists() else 1)
if args[:1] == ["run"]:
    mounts = {}
    entrypoint = None
    container_name = None
    index = 1
    while index < len(args):
        option = args[index]
        if option in ("--volume", "-v"):
            source, target = args[index + 1].split(":")[:2]
            mounts[target] = source
            index += 2
        elif option == "--mount":
            mount = dict(item.split("=", 1) for item in args[index + 1].split(",") if "=" in item)
            mounts[mount["target"]] = mount["source"]
            index += 2
        elif option in (
            "--entrypoint", "--user", "--group-add", "--network", "-e",
            "--name", "--security-opt", "--tmpfs"
        ):
            if option == "--entrypoint":
                entrypoint = args[index + 1]
            if option == "--name":
                container_name = args[index + 1]
            index += 2
        elif option.startswith("-"):
            index += 1
        else:
            break
    command = args[index + 1:]
    image = args[index]
    image_cache = root / "cached-images"
    cached_images = image_cache.read_text().splitlines() if image_cache.exists() else []
    pull_policy = next((arg.split("=", 1)[1] for arg in args[:index] if arg.startswith("--pull=")), "missing")
    if pull_policy == "always" or image not in cached_images:
        if pull_policy == "never":
            sys.exit(f"No such image: {image}")
        if (root / "fail-image-pull").exists():
            sys.exit(f"Image pull failed: {image}")
        image_cache.write_text("\n".join([*cached_images, image]) + "\n")
        print(f"Pulled image: {image}", file=sys.stderr)
    for target, source in mounts.items():
        if "/" in source:
            continue
        volume(source).mkdir(parents=True, exist_ok=True)
        if target == MEMORY_PATH and not any(volume(source).iterdir()):
            shutil.copytree(root / "image-memory", volume(source), dirs_exist_ok=True)
    if container_name:
        (containers / container_name).write_text("running")
        (mounts_dir / container_name).write_text(
            "\n".join(source for source in mounts.values() if "/" not in source)
        )
    if entrypoint == "python3":
        transfer_path = str(volume(mounts["/memory-transfer"]))
        command = [argument.replace("/memory-transfer", transfer_path) for argument in command]
        sys.exit(subprocess.run([sys.executable, *command]).returncode)
    if entrypoint == "sh" and command[:1] == ["-c"]:
        script = command[1]
        for target in sorted(mounts, key=len, reverse=True):
            script = re.sub(re.escape(target) + r"(?=[/\"'\s;]|$)", str(volume(mounts[target])), script)
        if MEMORY_PATH not in mounts:
            script = script.replace(MEMORY_PATH, str(root / "image-memory"))
        if PROMPTS_PATH not in mounts:
            script = script.replace(PROMPTS_PATH, str(root / "image-prompts"))
        environment = os.environ.copy()
        environment["TMPDIR"] = str(root)
        sys.exit(subprocess.run(["sh", "-c", script], env=environment).returncode)
sys.exit(0)
'''


@pytest.fixture
def docker_root(tmp_path):
    root = tmp_path / "docker"
    (root / "volumes").mkdir(parents=True)
    (root / "containers").mkdir()
    (root / "mounts").mkdir()
    (root / "cached-images").write_text(IMAGE + "\n")
    image_memory = root / "image-memory"
    (image_memory / "chroma_db").mkdir(parents=True)
    (image_memory / "history.metta").write_text("")
    image_prompts = root / "image-prompts"
    image_prompts.mkdir()
    (image_prompts / "prompt.txt").write_text("omega prompt\n")
    (image_prompts / "prompt_ASICloud.txt").write_text("omega asicloud prompt\n")
    (image_prompts / "prompt_OpenRouter.txt").write_text("omega openrouter prompt\n")
    (image_prompts / "prompt_Telegram.txt").write_text("omega telegram prompt\n")
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    docker = bin_dir / "docker"
    docker.write_text(FAKE_DOCKER, encoding="utf-8")
    docker.chmod(0o755)
    return root


def _snapshot(directory):
    return {
        str(path.relative_to(directory)): path.read_text() if path.is_file() else None
        for path in sorted(directory.rglob("*"))
    }


def _launcher(root, *arguments):
    environment = os.environ.copy()
    environment["PATH"] = f"{root.parent / 'bin'}{os.pathsep}{environment['PATH']}"
    environment["FAKE_DOCKER_ROOT"] = str(root)
    environment["ASI_API_KEY"] = "test-token"
    return subprocess.run(
        [str(LAUNCHER), *arguments],
        cwd=REPO_ROOT,
        env=environment,
        capture_output=True,
        text=True,
        check=False,
    )


def _calls(root):
    log = root / "calls.log"
    return log.read_text(encoding="utf-8").splitlines() if log.exists() else []


def _started_agent(root):
    return any(call.startswith("run -d") for call in _calls(root))


def _read(path):
    return path.read_text() if path.is_file() else None


@pytest.mark.parametrize("command", ["-h", "-v", "stop", "clean"])
def test_non_start_commands_ignore_invalid_embedding_provider(docker_root, monkeypatch, command):
    monkeypatch.setenv("EMBEDDING_PROVIDER", "unsupported")
    (docker_root / "containers" / "omega").write_text("running")
    (docker_root / "volumes" / "omega-memory").mkdir()

    result = _launcher(docker_root, command)

    assert result.returncode == 0, result.stderr


def test_start_rejects_invalid_embedding_provider_before_docker(docker_root, monkeypatch):
    monkeypatch.setenv("EMBEDDING_PROVIDER", "unsupported")

    result = _launcher(docker_root, "start")

    assert result.returncode == 1
    assert not _calls(docker_root)


@pytest.mark.parametrize("channel", ["mattermost", "bogus"])
def test_start_rejects_unsupported_channel_before_docker(docker_root, channel):
    result = _launcher(docker_root, "start", "-t", channel)

    assert result.returncode == 1
    assert f"Unsupported commchannel: {channel}" in result.stderr
    assert not _calls(docker_root)


@pytest.mark.parametrize("channel", ["irc", "telegram", "slack", "websocket", "test"])
def test_start_accepts_supported_channel(docker_root, monkeypatch, channel):
    monkeypatch.setenv("TEST_SERVER_IP", "127.0.0.1")

    result = _launcher(docker_root, "start", "-t", channel)

    assert result.returncode == 0, result.stderr
    assert _started_agent(docker_root)


def test_start_after_clean_begins_with_image_memory(docker_root):
    history = docker_root / "volumes" / "omega-memory" / "history.metta"
    assert _launcher(docker_root, "start", "-d", IMAGE).returncode == 0
    history.write_text("(old history)\n")
    assert (docker_root / "volumes" / "omega-state").exists()
    assert _launcher(docker_root, "clean").returncode == 0
    assert not (docker_root / "volumes" / "omega-state").exists()

    result = _launcher(docker_root, "start", "-d", IMAGE)

    assert result.returncode == 0, result.stderr
    assert _read(history) == ""


def test_start_removes_legacy_prompts_from_memory_volume(docker_root):
    memory = docker_root / "volumes" / "omega-memory"
    memory.mkdir()
    legacy = ["prompt.txt", "prompt_ASICloud.txt", "prompt_OpenRouter.txt", "tg_prompt.txt"]
    for name in legacy:
        (memory / name).write_text("old prompt")
    (memory / "prompt_custom.txt").write_text("user note")
    (memory / "history.metta").write_text("(kept history)\n")

    result = _launcher(docker_root, "start", "-d", IMAGE)

    assert result.returncode == 0, result.stderr
    for name in legacy:
        assert not (memory / name).exists()
    assert _read(memory / "prompt_custom.txt") == "user note"
    assert _read(memory / "history.metta") == "(kept history)\n"


def test_start_replaces_existing_prompts_on_legacy_image(docker_root):
    shutil.rmtree(docker_root / "image-prompts")
    image_memory = docker_root / "image-memory"
    (image_memory / "prompt.txt").write_text("legacy omega prompt\n")
    (image_memory / "prompt_ASICloud.txt").write_text("legacy omega asicloud prompt\n")
    (image_memory / "prompt_OpenRouter.txt").write_text("legacy omega openrouter prompt\n")
    (image_memory / "tg_prompt.txt").write_text("legacy omega telegram prompt\n")

    memory = docker_root / "volumes" / "omega-memory"
    memory.mkdir()
    existing = ["prompt.txt", "prompt_ASICloud.txt", "prompt_OpenRouter.txt", "tg_prompt.txt"]
    for name in existing:
        (memory / name).write_text("old prompt")

    result = _launcher(docker_root, "start", "-d", IMAGE)

    assert result.returncode == 0, result.stderr
    for name in existing:
        assert _read(memory / name) == _read(image_memory / name)


def test_first_start_uses_image_memory(docker_root):
    result = _launcher(docker_root, "start", "-d", IMAGE)

    assert result.returncode == 0, result.stderr
    assert _started_agent(docker_root)
    assert _snapshot(docker_root / "volumes" / "omega-memory") == _snapshot(docker_root / "image-memory")


def test_memory_import_starts_agent_without_touching_live_memory(docker_root):
    transfer = docker_root / "volumes" / "omega-memory-transfer"
    transfer.mkdir()
    (transfer / "memory.tar.gz").touch()
    memory = docker_root / "volumes" / "omega-memory"
    memory.mkdir()
    (memory / "history.metta").write_text("(kept history)\n")

    result = _launcher(docker_root, "start", "-d", IMAGE, "--memory-import", "memory.tar.gz")

    assert result.returncode == 0, result.stderr
    assert _snapshot(memory) == {"history.metta": "(kept history)\n"}
    run = next(call for call in _calls(docker_root) if call.startswith("run -d"))
    assert "MEMORY_IMPORT_MODE=overwrite" in run


def test_missing_memory_import_does_not_replace_agent_container(docker_root):
    (docker_root / "containers" / "omega").write_text("running")

    result = _launcher(docker_root, "start", "-d", IMAGE, "--memory-import", "missing.tar.gz")

    assert result.returncode != 0
    assert "archive not found or unreadable" in result.stderr
    assert "rm -f omega" not in _calls(docker_root)
    assert not _started_agent(docker_root)


@pytest.mark.parametrize("export, import_archive", [
    (False, False), (True, False), (False, True), (True, True),
])
def test_start_keeps_transfer_volume_separate_from_live_memory(docker_root, export, import_archive):
    transfer = docker_root / "volumes" / "custom-archives"
    options = ["--memory-transfer-volume", transfer.name]
    if export:
        options += ["--enable-memory-export"]
    if import_archive:
        transfer.mkdir()
        (transfer / "memory.tar.gz").touch()
        options += ["--memory-import", "memory.tar.gz", "--memory-mode", "append", "--only-history"]

    result = _launcher(docker_root, "start", "-d", IMAGE, *options)

    assert result.returncode == 0, result.stderr
    run = next(call for call in _calls(docker_root) if call.startswith("run -d"))
    mounts = (docker_root / "mounts" / "omega").read_text().splitlines()
    expected_mounts = ["omega-memory", "omega-state"]
    if export or import_archive:
        expected_mounts.append(transfer.name)
    assert mounts == expected_mounts
    assert transfer.exists() == (export or import_archive)
    assert ("memoryExportEnabled=true" in run) == export
    assert ("MEMORY_IMPORT_FILE=memory.tar.gz" in run) == import_archive
    assert ("MEMORY_IMPORT_MODE=append" in run) == import_archive
    assert ("MEMORY_IMPORT_NO_VECTOR=1" in run) == import_archive
    assert run.count("ASI_API_KEY=test-token") == 1


@pytest.mark.parametrize("command", ["memory-upload", "memory-download"])
@pytest.mark.parametrize("image_state", ["cached", "missing", "pull-failed"])
def test_archive_transfers_handle_image_availability(docker_root, command, image_state):
    transfer = docker_root / "volumes" / "omega-memory-transfer"
    transfer.mkdir()
    archive = transfer / "memory.tar.gz"
    host_archive = docker_root.parent / archive.name
    if command == "memory-upload":
        source, destination = host_archive, archive
        arguments = [str(source)]
    else:
        source, destination = archive, host_archive
        arguments = [archive.name, str(destination)]
    content = b"memory archive\x00\xff\n"
    source.write_bytes(content)
    if image_state != "cached":
        (docker_root / "cached-images").unlink()
    if image_state != "missing":
        (docker_root / "fail-image-pull").touch()

    result = _launcher(docker_root, command, *arguments, "-d", IMAGE)

    if image_state == "pull-failed":
        assert result.returncode != 0
        assert "Image pull failed" in result.stderr
        assert not destination.exists()
    else:
        assert result.returncode == 0, result.stderr
        assert ("Pulled image:" in result.stderr) == (image_state == "missing")
        assert destination.read_bytes() == content
    assert source.read_bytes() == content


def test_memory_delete_preserves_other_archives_and_live_memory(docker_root, monkeypatch):
    transfer = docker_root / "volumes" / "custom-archives"
    transfer.mkdir()
    (transfer / "memory.tar.gz").write_bytes(b"delete this archive")
    (transfer / "kept.tar.gz").write_bytes(b"keep this archive")
    live_memory = docker_root / "volumes" / "omega-memory"
    live_memory.mkdir()
    (live_memory / "history.metta").write_text("keep live memory")
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)

    result = _launcher(
        docker_root, "memory-delete", "memory.tar.gz", "-d", IMAGE,
        "--memory-transfer-volume", "custom-archives", "-p", "OpenAI",
    )

    assert result.returncode == 0, result.stderr
    assert [path.name for path in transfer.iterdir()] == ["kept.tar.gz"]
    assert (transfer / "kept.tar.gz").read_bytes() == b"keep this archive"
    assert _read(live_memory / "history.metta") == "keep live memory"
    assert not _started_agent(docker_root)


@pytest.mark.parametrize("kind", ["missing", "directory", "symlink", "dangling-symlink"])
def test_memory_delete_rejects_non_regular_archives(docker_root, kind):
    transfer = docker_root / "volumes" / "omega-memory-transfer"
    transfer.mkdir()
    archive = transfer / "memory.tar.gz"
    outside = docker_root.parent / "outside.tar.gz"
    outside.write_bytes(b"keep outside file")
    if kind == "directory":
        archive.mkdir()
    elif kind == "symlink":
        archive.symlink_to(outside)
    elif kind == "dangling-symlink":
        archive.symlink_to(docker_root.parent / "missing.tar.gz")
    before = set(transfer.iterdir())

    result = _launcher(docker_root, "memory-delete", archive.name, "-d", IMAGE)

    assert result.returncode != 0
    assert "Archive not found" in result.stderr
    assert "Deleted" not in result.stdout
    assert set(transfer.iterdir()) == before
    assert outside.read_bytes() == b"keep outside file"


def test_memory_delete_requires_an_existing_volume(docker_root):
    result = _launcher(docker_root, "memory-delete", "memory.tar.gz", "-d", IMAGE)

    assert result.returncode != 0
    assert "Memory transfer volume not found" in result.stderr
    assert not (docker_root / "volumes" / "omega-memory-transfer").exists()
    assert not any(call.startswith("run ") for call in _calls(docker_root))


def test_unlabeled_state_volume_is_preserved(docker_root):
    archive = docker_root / "volumes" / "omega-state" / "backup.tar.gz"
    archive.parent.mkdir()
    archive.write_bytes(b"archive")
    (docker_root / "volumes" / "omega-memory").mkdir()
    assert _launcher(docker_root, "start", "-d", IMAGE).returncode != 0
    assert not _started_agent(docker_root)
    assert _launcher(docker_root, "clean").returncode == 0
    assert archive.read_bytes() == b"archive"


def test_start_selects_binding_secret(docker_root, monkeypatch):
    def start_secret(*options):
        result = _launcher(docker_root, "start", "-d", IMAGE, *options)
        assert result.returncode == 0, result.stderr
        run = next(call for call in reversed(_calls(docker_root)) if call.startswith("run -d"))
        return run.split("OMEGA_AUTH_SECRET=", 1)[1].split()[0]

    monkeypatch.delenv("OMEGA_AUTH_SECRET", raising=False)
    generated = {start_secret() for _ in range(3)}
    assert len(generated) > 1
    assert all(len(code) == 6 and code.isascii() and code.isdigit() for code in generated)

    monkeypatch.setenv("OMEGA_AUTH_SECRET", "configured-secret")
    assert start_secret() == "configured-secret"
    assert start_secret("-s", "command-line-secret") == "command-line-secret"


def test_start_migrates_legacy_workflow_space_to_workflow_space_dir(docker_root):
    memory = docker_root / "volumes" / "omega-memory"
    legacy = memory / "workflow_space" / "research" / "old plan"
    legacy.mkdir(parents=True)
    (legacy / "02_plan.md").write_text("saved plan\n")
    (memory / "workflow_space" / ".keep").write_text("marker\n")
    (memory / "history.metta").write_text("(kept history)\n")

    result = _launcher(docker_root, "start", "-d", IMAGE)

    assert result.returncode == 0, result.stderr
    assert not (memory / "workflow_space").exists()
    assert _read(memory / "workflow" / "space" / "research" / "old plan" / "02_plan.md") == "saved plan\n"
    assert _read(memory / "workflow" / "space" / ".keep") == "marker\n"
    assert _read(memory / "history.metta") == "(kept history)\n"


def test_start_migrates_legacy_workflow_space_into_empty_target(docker_root):
    memory = docker_root / "volumes" / "omega-memory"
    (memory / "workflow_space" / "research" / "plan-a").mkdir(parents=True)
    (memory / "workflow_space" / "research" / "plan-a" / "02_plan.md").write_text("plan a\n")
    (memory / "workflow" / "space").mkdir(parents=True)

    result = _launcher(docker_root, "start", "-d", IMAGE)

    assert result.returncode == 0, result.stderr
    assert not (memory / "workflow_space").exists()
    assert _read(memory / "workflow" / "space" / "research" / "plan-a" / "02_plan.md") == "plan a\n"


def test_start_merges_non_conflicting_legacy_workflow_space_and_removes_source(docker_root):
    memory = docker_root / "volumes" / "omega-memory"
    (memory / "workflow_space" / "research" / "old-plan").mkdir(parents=True)
    (memory / "workflow_space" / "research" / "old-plan" / "02_plan.md").write_text("old plan\n")
    (memory / "workflow" / "space" / "research" / "new-plan").mkdir(parents=True)
    (memory / "workflow" / "space" / "research" / "new-plan" / "02_plan.md").write_text("new plan\n")

    result = _launcher(docker_root, "start", "-d", IMAGE)

    assert result.returncode == 0, result.stderr
    assert not (memory / "workflow_space").exists()
    assert _read(memory / "workflow" / "space" / "research" / "old-plan" / "02_plan.md") == "old plan\n"
    assert _read(memory / "workflow" / "space" / "research" / "new-plan" / "02_plan.md") == "new plan\n"


def test_start_merges_legacy_workflow_space_without_overwriting_existing_files(docker_root):
    memory = docker_root / "volumes" / "omega-memory"
    (memory / "workflow_space" / "research" / "old-plan").mkdir(parents=True)
    (memory / "workflow_space" / "research" / "old-plan" / "02_plan.md").write_text("old plan\n")
    (memory / "workflow_space" / "research" / "shared").mkdir(parents=True)
    (memory / "workflow_space" / "research" / "shared" / "01_theory.md").write_text("legacy theory\n")
    (memory / "workflow_space" / "research" / "shared" / "02_plan.md").write_text("legacy plan\n")

    (memory / "workflow" / "space" / "research" / "shared").mkdir(parents=True)
    (memory / "workflow" / "space" / "research" / "shared" / "02_plan.md").write_text("current plan\n")

    result = _launcher(docker_root, "start", "-d", IMAGE)

    assert result.returncode == 0, result.stderr
    assert _read(memory / "workflow" / "space" / "research" / "old-plan" / "02_plan.md") == "old plan\n"
    assert _read(memory / "workflow" / "space" / "research" / "shared" / "01_theory.md") == "legacy theory\n"
    assert _read(memory / "workflow" / "space" / "research" / "shared" / "02_plan.md") == "current plan\n"
    assert _read(memory / "workflow_space" / "research" / "shared" / "02_plan.md") == "legacy plan\n"
    assert not (memory / "workflow_space" / "research" / "old-plan").exists()
    assert "was not overwritten" in result.stderr


@pytest.mark.parametrize("link_path", ["workflow_space", "workflow", "workflow/space"])
def test_start_skips_workflow_space_migration_for_symlinks(docker_root, link_path):
    memory = docker_root / "volumes" / "omega-memory"
    memory.mkdir()
    outside = docker_root.parent / "outside-target"
    outside.mkdir()
    (outside / "marker.txt").write_text("outside\n")

    if link_path != "workflow_space":
        (memory / "workflow_space" / "research" / "study").mkdir(parents=True)
        (memory / "workflow_space" / "research" / "study" / "02_plan.md").write_text("legacy\n")
    link = memory / link_path
    link.parent.mkdir(parents=True, exist_ok=True)
    link.symlink_to(outside, target_is_directory=True)

    result = _launcher(docker_root, "start", "-d", IMAGE)

    assert result.returncode == 0, result.stderr
    assert "WARNING:" in result.stderr
    assert _read(outside / "marker.txt") == "outside\n"
    assert not (outside / "research").exists()
    if link_path != "workflow_space":
        assert _read(memory / "workflow_space" / "research" / "study" / "02_plan.md") == "legacy\n"
