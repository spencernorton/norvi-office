"""Build NorviAgentBridge.oxt and stage the MCP server beside a copy of the shared tool contract.

Usage: python3 build.py OUTPUT_DIR
"""
from pathlib import Path
import shutil
import sys
from zipfile import ZIP_DEFLATED, ZipFile

HERE = Path(__file__).resolve().parent
SUFFIXES = {".py", ".xml", ".xcu", ".xcs"}


def build(output):
    output.mkdir(parents=True, exist_ok=True)
    package = output / "NorviAgentBridge.oxt"
    package.unlink(missing_ok=True)
    source = HERE / "extension"
    with ZipFile(package, "x", ZIP_DEFLATED) as archive:
        for path in sorted(source.rglob("*")):
            if path.is_file() and path.suffix in SUFFIXES and "__pycache__" not in path.parts:
                archive.write(path, path.relative_to(source).as_posix())
        # One chart look across the suite: the design pack's presets, when that source is present.
        design = HERE.parent / "design-pack/extension/chart_styles.py"
        if design.exists():
            archive.write(design, "pythonpath/norvi_agent/chart_styles.py")
    agent = output / "agent"
    agent.mkdir(exist_ok=True)
    shutil.copy2(HERE / "mcp/norvi_office_mcp.py", agent / "norvi_office_mcp.py")
    shutil.copy2(source / "pythonpath/norvi_agent/schemas.py", agent / "schemas.py")
    (agent / "norvi_office_mcp.py").chmod(0o755)
    return package


if __name__ == "__main__":
    print(build(Path(sys.argv[1]).resolve()))
