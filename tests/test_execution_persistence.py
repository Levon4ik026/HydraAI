import ast
import json
import os
from pathlib import Path
import pytest


def load_save(path):
    source = Path(__file__).resolve().parents[1] / 'demo_execution_worker.py'
    tree = ast.parse(source.read_text(encoding='utf-8'))
    node = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == 'save_state')
    scope = {'STATE_PATH': path, 'json': json, 'os': os}
    exec(compile(ast.Module(body=[node], type_ignores=[]), str(source), 'exec'), scope)
    return scope['save_state']


def test_pending_persisted(tmp_path):
    path = tmp_path / 'state.json'
    state = {'signals': {'one': {'status': 'SUBMITTING'}}}
    load_save(path)(state)
    assert json.loads(path.read_text()) == state


def test_failed_sync_preserves_previous(tmp_path, monkeypatch):
    path = tmp_path / 'state.json'
    save = load_save(path)
    save({'halted': True})
    def fail(fd):
        raise OSError('disk error')
    monkeypatch.setattr(os, 'fsync', fail)
    with pytest.raises(OSError):
        save({'halted': False})
    assert json.loads(path.read_text()) == {'halted': True}


def test_nonfinite_rejected(tmp_path):
    path = tmp_path / 'state.json'
    save = load_save(path)
    save({'halted': True})
    with pytest.raises(ValueError):
        save({'profit': float('nan')})
    assert json.loads(path.read_text()) == {'halted': True}
