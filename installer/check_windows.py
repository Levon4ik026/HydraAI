"""Exercise the actual double-click entry point against a 279 source fixture."""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
program = Path(sys.argv[1]).resolve()

with tempfile.TemporaryDirectory(prefix="HydraAI 279 test ") as directory:
    root = Path(directory)
    with ZipFile(ROOT / "tests/fixtures/offline_279.zip") as source:
        source.extractall(root)
    for name in ("hydra_indicators.py", "hydra_strategy_core.py", "hydra_demo/engine.py",
                 "hydra_demo/__init__.py", "hydra_demo/adaptive.py"):
        shutil.copy2(ROOT / name, root / name)
    shutil.copy2(program, root / program.name)
    subprocess.run([sys.executable, "-m", "venv", "--system-site-packages", str(root / ".venv")],
                   check=True)
    env = dict(os.environ, HYDRA_INSTALL_NO_PAUSE="1")
    env.pop("HYDRA_DEMO_AUTOTRADE", None)
    for _ in range(2):
        subprocess.run(["cmd.exe", "/d", "/c", program.name], cwd=root, env=env,
                       check=True, timeout=180)
    assert (root / "HydraAI_V7_Start.cmd").is_file()
    assert len(list((root / ".hydra-v7-backups").glob("*/originals.json"))) == 2

    # Execute the shipped rollback through cmd.exe by making the real
    # installation check exit with an error after payload replacement.
    from io import BytesIO
    import base64
    import hashlib
    import json
    from zipfile import ZIP_DEFLATED

    original = (root / "demo_execution_worker.py").read_bytes()
    marker = b"\r\n::HYDRA_ARCHIVE\r\n"
    header, data = program.read_bytes().split(marker, 1)
    failing = b"raise SystemExit(7)\n"
    buffer = BytesIO()
    with ZipFile(BytesIO(base64.b64decode(b"".join(data.splitlines())))) as source, ZipFile(
        buffer, "w", compression=ZIP_DEFLATED
    ) as archive:
        manifest = json.loads(source.read("manifest.json"))
        manifest["checks"] = hashlib.sha256(failing).hexdigest()
        for name in source.namelist():
            content = source.read(name)
            if name == "verify.py":
                content = failing
            elif name == "manifest.json":
                content = json.dumps(manifest).encode()
            archive.writestr(name, content)
    encoded = base64.b64encode(buffer.getbuffer())
    output = root / program.name
    with output.open("wb") as stream:
        stream.write(header + marker)
        for offset in range(0, len(encoded), 1024):
            stream.write(encoded[offset:offset + 1024] + b"\r\n")
    result = subprocess.run(["cmd.exe", "/d", "/c", program.name], cwd=root, env=env,
                            timeout=180)
    assert result.returncode != 0
    assert (root / "demo_execution_worker.py").read_bytes() == original
    assert (root / ".hydra-v7-deps" / "pandas").is_dir()
    assert not (root / ".hydra-v7-install.json").exists()
