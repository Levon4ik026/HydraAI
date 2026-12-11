"""Install the embedded release into the HydraAI source installation."""
from contextlib import contextmanager, ExitStack
from datetime import datetime, timezone
import hashlib
from io import BytesIO
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from uuid import uuid4
from zipfile import ZipFile


@contextmanager
def lock(path):
    with path.open("a+b") as stream:
        stream.seek(0)
        if os.name == "nt":
            import msvcrt
            msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield


def sha(data):
    return hashlib.sha256(data).hexdigest()


def write_journal(path, data):
    tmp = path.with_suffix(".tmp")
    with tmp.open("w", encoding="utf-8") as stream:
        json.dump(data, stream)
        stream.flush()
        os.fsync(stream.fileno())
    tmp.replace(path)


def remove(path):
    if path.is_dir():
        shutil.rmtree(path)
    else:
        path.unlink(missing_ok=True)


def safe_path(root, relative):
    path = root / relative
    if not path.resolve().is_relative_to(root) or path.resolve() != path:
        raise ValueError(f"Unsupported linked installation path: {relative}")
    return path


def restore(root, backup, originals):
    temp = backup / ".restore"
    remove(temp)
    temp.mkdir()
    for relative, existed in originals.items():
        destination = safe_path(root, relative)
        if not existed:
            remove(destination)
            continue
        source = safe_path(backup, relative)
        staged = temp / relative
        staged.parent.mkdir(parents=True, exist_ok=True)
        if source.is_dir():
            shutil.copytree(source, staged)
            remove(destination)
        else:
            shutil.copy2(source, staged)
        os.replace(staged, destination)
        if source.is_file() and sha(source.read_bytes()) != sha(destination.read_bytes()):
            raise OSError(f"Could not verify restored file: {relative}")
    remove(temp)


def run_offline_checks(root, checks):
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen", HYDRA_DEMO_AUTOTRADE="0")
    env.pop("HYDRA_GUEST_TOKEN", None)
    env.pop("HYDRA_V7_FEED_MARKER", None)
    subprocess.run([sys.executable, "-B", str(checks), str(root)], cwd=root,
                   env=env, check=True, timeout=100)


def install(root, package, verify=run_offline_checks):
    root = root.resolve()
    manifest = json.loads(package.read("manifest.json"))
    parent = safe_path(root, ".hydra-v7-backups")
    journal = safe_path(root, ".hydra-v7-install.json")
    with ExitStack() as locks:
        locks.enter_context(lock(root / ".hydra-v7-app.lock"))
        state_dir = safe_path(root, "observer_data")
        if state_dir.is_dir():
            locks.enter_context(lock(state_dir / "demo_execution_state.lock"))
            live_dir = safe_path(state_dir, "v7_live")
            if live_dir.is_dir():
                locks.enter_context(lock(live_dir / ".collector.lock"))

        if journal.exists():
            recovery = json.loads(journal.read_text(encoding="utf-8"))
            backup = safe_path(parent, recovery["backup"])
            restore(root, backup, recovery["originals"])
            journal.unlink()
            print(f"Recovered interrupted installation from {backup}", flush=True)

        for relative, expected in manifest["required"].items():
            current = safe_path(root, relative)
            allowed = list(expected)
            if relative in manifest["files"]:
                allowed.append(manifest["files"][relative])
            actual = sha(current.read_bytes()) if current.is_file() else None
            if actual not in allowed:
                raise ValueError(f"Unsupported HydraAI 279 file: {relative}")

        for relative in ("hydra_indicators.py", "hydra_strategy_core.py", "hydra_demo/engine.py"):
            if not safe_path(root, relative).is_file():
                raise ValueError(f"Missing HydraAI source file: {relative}")

        with tempfile.TemporaryDirectory(prefix=".hydra-v7-stage-", dir=root) as work:
            stage = Path(work)
            entries = {}
            for relative, digest in manifest["files"].items():
                data = package.read("payload/" + relative)
                if sha(data) != digest:
                    raise ValueError(f"Invalid installer payload: {relative}")
                target = safe_path(stage, relative)
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(data)
                entries[relative] = target

            deps = stage / ".hydra-v7-deps"
            deps.mkdir()
            for filename, digest in manifest["wheels"].items():
                data = package.read("wheels/" + filename)
                if sha(data) != digest:
                    raise ValueError(f"Invalid dependency: {filename}")
                with ZipFile(BytesIO(data)) as wheel:
                    for member in wheel.infolist():
                        safe_path(deps, member.filename)
                    wheel.extractall(deps)
            entries[deps.name] = deps
            checks = stage / "verify.py"
            data = package.read("verify.py")
            if sha(data) != manifest["checks"]:
                raise ValueError("Invalid installer verification script")
            checks.write_bytes(data)

            originals = {relative: safe_path(root, relative).exists() for relative in entries}
            stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%SZ")
            backup = parent / f"{stamp}-{uuid4().hex[:8]}"
            backup.mkdir(parents=True)
            for relative, exists in originals.items():
                if not exists:
                    continue
                source = safe_path(root, relative)
                target = backup / relative
                target.parent.mkdir(parents=True, exist_ok=True)
                if source.is_dir():
                    shutil.copytree(source, target)
                else:
                    shutil.copy2(source, target)
            write_journal(backup / "originals.json", originals)
            print(f"Backup: {backup}", flush=True)
            write_journal(journal, {"backup": backup.name, "originals": originals})
            try:
                for relative, source in entries.items():
                    destination = safe_path(root, relative)
                    destination.parent.mkdir(parents=True, exist_ok=True)
                    if source.is_dir():
                        remove(destination)
                    os.replace(source, destination)
                verify(root, checks)
            except BaseException:
                restore(root, backup, originals)
                journal.unlink()
                print("Installation rolled back.", flush=True)
                raise
            journal.unlink()
            print("HydraAI V7 installed. Start HydraAI_V7_Start.cmd.", flush=True)


def main(root, package):
    if sys.platform != "win32" or sys.version_info[:2] != (3, 13):
        raise SystemExit("HydraAI V7 requires the existing 64-bit Windows Python 3.13 environment.")
    import platform
    if platform.machine().upper() not in ("AMD64", "X86_64") or sys.maxsize < 2**32:
        raise SystemExit("HydraAI V7 requires Windows x64.")
    try:
        if not (root / "main.py").is_file():
            raise ValueError("Place this installer in the HydraAI folder containing main.py.")
        install(root, package)
    except Exception as exc:
        print(f"HydraAI installation failed: {exc}", file=sys.stderr)
        raise SystemExit(1) from exc
