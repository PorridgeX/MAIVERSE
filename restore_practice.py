"""Recover only the bundled startup fixture on a new installation."""
import subprocess
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile

root = Path(__file__).resolve().parent
target = root / "charts" / "Pulse.txt"
if not target.exists():
    legacy = root / "apk" / "OrbitLab-1.0.1.apk"
    if (root / ".git").exists():
        practice = subprocess.check_output(["git", "show", "HEAD:charts/Pulse.txt"], cwd=root)
    elif legacy.is_file():
        with ZipFile(legacy) as apk:
            with ZipFile(BytesIO(apk.read("assets/engine.zip"))) as engine:
                practice = engine.read("charts/Pulse.txt")
    else:
        raise SystemExit("Restore charts/Pulse.txt from the MAIVERSE source archive.")
    # The original recovery APK predates the project rename.
    practice = practice.replace(b"&artist=Orbit Lab\n", b"&artist=MAIVERSE\n", 1)
    target.parent.mkdir(exist_ok=True)
    with target.open("xb") as stream:
        stream.write(practice)
