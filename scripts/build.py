#!/usr/bin/env python3
"""Build the exact, reproducible Office Debian candidate without root or downloads."""
import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parent.parent


def source_files(source):
    prefix = source.relative_to(ROOT).as_posix() + "/"
    names = subprocess.check_output(["git", "ls-files", "-z"], cwd=ROOT).decode().split("\0")
    return [ROOT / name for name in names if name.startswith(prefix)]


def copy_source(source, destination, runtime_only=False):
    for path in source_files(source):
        if runtime_only and (path.name.startswith(("test_", "qualify")) or path.name in
                             {"capture.sh", "build.sh", "evidence.py", "fixtures.py", "verify.py", "test_menu.c"}
                             or "test-driver" in path.parts):
            continue
        target = destination / path.relative_to(source)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, target)


def extension(source, destination, epoch, extra=None, files=None):
    """A reproducible .oxt: sorted, stored, fixed timestamps. `extra` maps archive names to added files;
    `files` replaces the git listing with an explicit {archive name: path} set (generated trees)."""
    stamp = datetime.fromtimestamp(max(epoch, 315532800), timezone.utc).timetuple()[:6]
    entries = dict(files) if files is not None else {
        path.relative_to(source).as_posix(): path for path in source_files(source) if path.is_file()}
    entries.update(extra or {})
    with zipfile.ZipFile(destination, "w", compression=zipfile.ZIP_STORED) as archive:
        for name in sorted(entries):
            info = zipfile.ZipInfo(name, stamp)
            info.external_attr = 0o100644 << 16
            info.compress_type = zipfile.ZIP_STORED
            archive.writestr(info, Path(entries[name]).read_bytes())


def design_pack(stage_root):
    """Stage the design pack (generated registry files plus committed templates) without LibreOffice."""
    import importlib.util
    spec = importlib.util.spec_from_file_location("norvi_design_build", ROOT / "norvi-office/experiments/design-pack/build.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    stage_root.mkdir(parents=True)
    module.stage(stage_root, templates=True, fonts=None)
    return module


def build(output):
    dirty = subprocess.check_output(["git", "status", "--porcelain", "--untracked-files=all"], cwd=ROOT)
    if dirty:
        raise ValueError("Build from a clean committed source tree")
    version = (ROOT / "VERSION").read_text().strip()
    if not re.fullmatch(r"(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)", version):
        raise ValueError("VERSION must be a stable semantic version")
    epoch = int(os.environ.get("SOURCE_DATE_EPOCH") or subprocess.check_output(
        ["git", "log", "-1", "--format=%ct"], cwd=ROOT, text=True).strip())
    output = output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    architecture = subprocess.check_output(["dpkg", "--print-architecture"], text=True).strip()
    if architecture != "amd64":
        raise ValueError("Only the qualified Ubuntu amd64 target is supported")
    with tempfile.TemporaryDirectory(prefix="office-build-") as temporary:
        stage = Path(temporary)
        share = stage / "usr/share/norvi-office"
        share.mkdir(parents=True)
        source = ROOT / "norvi-office"
        copy_source(source / "experiments/startup", share / "startup", runtime_only=True)
        (share / "startup/package-mode").write_text("Shared runtime managed by APT\n")
        experimental = share / "experimental"
        for name in ("native-header", "wayland-glass", "motion", "live-tools", "data-model", "desktop", "settings"):
            copy_source(source / "experiments" / name, experimental / name, runtime_only=True)
        modules = stage / "usr/lib/x86_64-linux-gnu/norvi-office"
        modules.mkdir(parents=True)
        flags = subprocess.check_output(["pkg-config", "--cflags", "--libs", "gtk+-3.0", "gmodule-2.0"], text=True).split()
        subprocess.run(["cc", "-std=c11", "-Wall", "-Wextra", "-Werror", "-O2", "-fPIC", "-shared",
                        "-ffile-prefix-map=" + str(ROOT) + "=.", str(source / "experiments/native-header/header.c"),
                        "-o", str(modules / "libnorvi-office-header.so"), *flags], check=True)
        extensions = share / "extensions"
        extensions.mkdir()
        extension(source / "extension", extensions / "NorviGlass.oxt", epoch)
        extension(source / "experiments/live-tools/extension", extensions / "NorviDocumentTools.oxt", epoch)
        # The agent bridge, with the design pack's chart styles so agent-made charts match the templates.
        bridge = source / "experiments/agent-bridge"
        extension(bridge / "extension", extensions / "NorviAgentBridge.oxt", epoch,
                  extra={"pythonpath/norvi_agent/chart_styles.py":
                         source / "experiments/design-pack/extension/chart_styles.py"})
        agent = share / "agent"
        agent.mkdir()
        shutil.copy2(bridge / "mcp/norvi_office_mcp.py", agent / "norvi_office_mcp.py")
        shutil.copy2(bridge / "extension/pythonpath/norvi_agent/schemas.py", agent / "schemas.py")
        # The design pack: fonts, defaults, chart palette, themes, palettes, table styles, templates.
        staged = Path(temporary + "-design")
        try:
            design = design_pack(staged)
            extension(None, extensions / "NorviDesign.oxt", epoch, files={
                path.relative_to(staged).as_posix(): path for path in staged.rglob("*") if path.is_file()})
            fontconfig = design.fontconfig_conf()
        finally:
            shutil.rmtree(staged, ignore_errors=True)
        fonts = stage / "usr/share/fonts/truetype/norvi-office"
        fonts.mkdir(parents=True)
        bundled = source / "experiments/design-pack/fonts"
        for font in sorted((bundled / "files").iterdir()):
            shutil.copy2(font, fonts / font.name)
        licenses = stage / "usr/share/doc/norvi-office/fonts"
        licenses.mkdir(parents=True)
        for license_file in sorted((bundled / "licenses").iterdir()):
            shutil.copy2(license_file, licenses / license_file.name)
        # No root configuration: the desktop integration enables this per user (~/.config/fontconfig).
        available = stage / "usr/share/fontconfig/conf.avail"
        available.mkdir(parents=True)
        (available / "30-norvi-office-fonts.conf").write_text(fontconfig, encoding="utf-8")
        shutil.copy2(ROOT / "VERSION", share / "VERSION")
        shutil.copy2(ROOT / "compatibility.json", share / "compatibility.json")
        binary = stage / "usr/bin"
        binary.mkdir(parents=True)
        for command, target in (("norvi-office", "startup/launch.py"), ("norvi-office-integrate", "startup/integrate.py"),
                                ("norvi-office-mcp", "agent/norvi_office_mcp.py"),
                                ("norvi-office-settings", "experimental/settings/app.py")):
            wrapper = binary / command
            wrapper.write_text('#!/usr/bin/python3\nfrom pathlib import Path\nimport runpy\nrunpy.run_path(str(Path(__file__).resolve().parents[1] / "share/norvi-office/' + target + '"), run_name="__main__")\n')
            wrapper.chmod(0o755)
        applications = stage / "usr/share/applications"
        applications.mkdir()
        for entry in ("norvi-office.desktop", "dev.norvi.OfficeSettings.desktop"):
            shutil.copy2(ROOT / "packaging" / entry, applications / entry)
        icons = stage / "usr/share/icons/hicolor/256x256/apps"
        icons.mkdir(parents=True)
        shutil.copy2(ROOT / "packaging/office-256.png", icons / "norvi-office.png")
        # Each application's icon at every theme size, so launchers can name it.
        apps = ROOT / "norvi-office/experiments/startup/assets/apps"
        for app in ("writer", "calc", "impress", "draw", "base", "math"):
            for size in (16, 22, 24, 32, 48, 64, 96, 128, 192, 256, 512):
                folder = stage / f"usr/share/icons/hicolor/{size}x{size}/apps"
                folder.mkdir(parents=True, exist_ok=True)
                shutil.copy2(apps / (f"{app}.png" if size == 512 else f"hicolor/{size}x{size}/apps/norvi-office-{app}.png"),
                             folder / f"norvi-office-{app}.png")
        docs = stage / "usr/share/doc/norvi-office"
        docs.mkdir(parents=True, exist_ok=True)  # The font licences are already there.
        (docs / "copyright").write_text((ROOT / "LICENSE").read_text() + "\n" + (ROOT / "NOTICE").read_text())
        copy_source(ROOT / "docs", docs / "guides")
        control = stage / "DEBIAN"
        control.mkdir()
        (control / "control").write_text((ROOT / "packaging/control").read_text().replace("@VERSION@", version))
        for path in [stage, *stage.rglob("*")]:
            path.chmod(0o755 if path.is_dir() or os.access(path, os.X_OK) else 0o644)
            os.utime(path, (epoch, epoch), follow_symlinks=False)
        package = output / f"norvi-office_{version}_amd64.deb"
        subprocess.run(["dpkg-deb", "--root-owner-group", "--build", str(stage), str(package)], check=True,
                       env={**os.environ, "SOURCE_DATE_EPOCH": str(epoch)})
    (output / "SHA256SUMS.txt").write_text(hashlib.sha256(package.read_bytes()).hexdigest() + "  " + package.name + "\n")
    print(json.dumps({"package": package.name, "version": version, "source_date_epoch": epoch}))
    return package


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "out/candidate")
    build(parser.parse_args().output)
