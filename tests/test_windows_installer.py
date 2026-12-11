import base64
from io import BytesIO
import json
from pathlib import Path
import shutil
import sys
from unittest.mock import Mock
from zipfile import ZipFile

import pytest

from installer import install as setup


ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "tests/fixtures/offline_279.zip"


@pytest.fixture
def baseline(tmp_path):
    with ZipFile(FIXTURE) as package:
        package.extractall(tmp_path)
    for name in ("hydra_indicators.py", "hydra_strategy_core.py", "hydra_demo/engine.py"):
        shutil.copy2(ROOT / name, tmp_path / name)
    return tmp_path


def payload():
    from installer.build_windows import FILES, sha

    stream = BytesIO()
    with ZipFile(stream, "w") as archive:
        manifest = {"required": json.loads((ROOT / "installer/compatible_279.json").read_text()),
                    "files": {}, "wheels": {}, "checks": sha(b"")}
        for name in FILES:
            data = (ROOT / name).read_bytes()
            archive.writestr("payload/" + name, data)
            manifest["files"][name] = sha(data)
        archive.writestr("verify.py", b"")
        archive.writestr("manifest.json", json.dumps(manifest))
    return ZipFile(stream)


def test_install_and_reinstall_preserve_user_state(baseline):
    state = baseline / "observer_data"
    state.mkdir()
    risk = state / "risk_settings.json"
    risk.write_bytes(b'{"streak_limit":4}')
    verify = Mock()
    setup.install(baseline, payload(), verify=verify)
    assert (baseline / "main.py").read_bytes() == (ROOT / "main.py").read_bytes()
    setup.install(baseline, payload(), verify=verify)
    assert risk.read_bytes() == b'{"streak_limit":4}'
    assert verify.call_count == 2


def test_incompatible_input_preserves_original_files(baseline):
    gui = baseline / "main.py"
    gui.write_bytes(b"unexpected local customization")
    with pytest.raises(ValueError, match="Unsupported.*main.py"):
        setup.install(baseline, payload(), verify=Mock())
    assert gui.read_bytes() == b"unexpected local customization"
    assert not (baseline / ".hydra-v7-backups").exists()


def test_failed_smoke_check_restores_279_and_previous_dependencies(baseline):
    gui = baseline / "main.py"
    original = gui.read_bytes()
    deps = baseline / ".hydra-v7-deps"
    deps.mkdir()
    (deps / "previous.py").write_bytes(b"previous")
    with pytest.raises(RuntimeError, match="Check failed"):
        setup.install(baseline, payload(), verify=Mock(side_effect=RuntimeError("Check failed")))
    assert gui.read_bytes() == original
    assert not (baseline / "hydra_demo/v7_candidates.json").exists()
    assert (deps / "previous.py").read_bytes() == b"previous"
    assert not (baseline / ".hydra-v7-install.json").exists()
