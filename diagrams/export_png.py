"""Export every page of architecture.drawio to a 2x dark PNG (LinkedIn-ready)."""
import pathlib
import subprocess

HERE = pathlib.Path(__file__).resolve().parent
DRAWIO = pathlib.Path.home() / "AppData/Local/Programs/draw.io/draw.io.exe"
NAMES = ["01-vpp-architecture", "02-vpp-decision-loop", "03-vpp-delivery"]

(HERE / "png").mkdir(exist_ok=True)
for i, name in enumerate(NAMES):
    out = HERE / "png" / f"{name}.png"
    subprocess.run([str(DRAWIO), "-x", "-f", "png", "-s", "2", "--border", "48", "-p", str(i + 1),
                    "-o", str(out), str(HERE / "architecture.drawio")], check=True)
    print("exported", out)
