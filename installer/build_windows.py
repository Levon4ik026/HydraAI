"""Build the single-file Windows x64 setup from source and pinned wheels."""
import argparse
import base64
import hashlib
import json
from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED, ZIP_STORED

ROOT = Path(__file__).resolve().parents[1]
FILES = (
    "main.py", "demo_execution_worker.py", "guest_feed_reconnect.py",
    "hydra_data_quality.py", "hydra_ai_analyzer.py", "hydra_technical_metrics.py",
    "hydra_demo/candle_archive.py", "hydra_demo/feed_status.py",
    "hydra_demo/offline_quality.py", "hydra_demo/market_calendar.py",
    "hydra_demo/pocket_option_demo.py", "hydra_demo/process_lock.py",
    "hydra_demo/risk_control.py", "hydra_demo/v7.py", "hydra_demo/v7_atlas.py",
    "hydra_demo/v7_candidates.json", "hydra_demo/v7_dependencies.py",
)
WHEELS = (
    "numpy-2.1.3-cp313-cp313-win_amd64.whl",
    "pandas-2.2.3-cp313-cp313-win_amd64.whl",
    "websockets-16.0-cp313-cp313-win_amd64.whl",
    "python_dateutil-2.9.0.post0-py2.py3-none-any.whl",
    "pytz-2026.6-py2.py3-none-any.whl",
    "six-1.17.0-py2.py3-none-any.whl",
    "tzdata-2026.6-py2.py3-none-any.whl",
)
HEADER = r'''@echo off
setlocal DisableDelayedExpansion
set "HYDRA_SETUP_PY=%~dp0.venv\Scripts\python.exe"
if not exist "%HYDRA_SETUP_PY%" (
    echo HydraAI Python is missing. Put this file in the existing HydraAI folder.
    if not "%HYDRA_INSTALL_NO_PAUSE%"=="1" pause
    exit /b 1
)
"%HYDRA_SETUP_PY%" -I -B -c "import sys,base64,io,pathlib,zipfile; p=pathlib.Path(sys.argv[1]).resolve(); d=p.read_bytes().split(b'\r\n::HYDRA_ARCHIVE\r\n',1)[1]; z=zipfile.ZipFile(io.BytesIO(base64.b64decode(b''.join(d.splitlines()),validate=True))); exec(compile(z.read('install.py'),'install.py','exec')); main(p.parent,z)" "%~f0"
set "HYDRA_SETUP_RESULT=%errorlevel%"
if not "%HYDRA_INSTALL_NO_PAUSE%"=="1" pause
exit /b %HYDRA_SETUP_RESULT%
::HYDRA_ARCHIVE
'''
LAUNCHER = r'''@echo off
setlocal DisableDelayedExpansion
cd /d "%~dp0"
".venv\Scripts\python.exe" -E -B main.py
if errorlevel 1 pause
'''


def sha(data):
    return hashlib.sha256(data).hexdigest()


def build_archive(output, wheels):
    manifest = {
        "required": json.loads((ROOT / "installer/compatible_279.json").read_text()),
        "files": {}, "wheels": {},
    }
    with ZipFile(output, "w", compression=ZIP_DEFLATED, compresslevel=9) as package:
        for relative in FILES:
            data = (ROOT / relative).read_bytes().replace(b"\r\n", b"\n")
            manifest["files"][relative] = sha(data)
            package.writestr("payload/" + relative, data)
        data = LAUNCHER.replace("\n", "\r\n").encode("ascii")
        manifest["files"]["HydraAI_V7_Start.cmd"] = sha(data)
        package.writestr("payload/HydraAI_V7_Start.cmd", data)
        for filename in WHEELS:
            data = (wheels / filename).read_bytes()
            manifest["wheels"][filename] = sha(data)
            package.writestr("wheels/" + filename, data, compress_type=ZIP_STORED)
        verify = (ROOT / "installer/verify_installation.py").read_bytes().replace(b"\r\n", b"\n")
        manifest["checks"] = sha(verify)
        package.writestr("verify.py", verify)
        package.writestr("install.py", (ROOT / "installer/install.py").read_bytes().replace(b"\r\n", b"\n"))
        package.writestr("manifest.json", json.dumps(manifest, indent=2))


def build(output, wheels):
    from io import BytesIO

    buffer = BytesIO()
    build_archive(buffer, wheels)
    content = base64.b64encode(buffer.getbuffer())
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("wb") as stream:
        stream.write(HEADER.replace("\n", "\r\n").encode("ascii"))
        for index in range(0, len(content), 1024):
            stream.write(content[index:index + 1024] + b"\r\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--wheels", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    build(args.output, args.wheels)
