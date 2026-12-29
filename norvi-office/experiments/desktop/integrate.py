#!/usr/bin/python3
"""Opt this user into direct Office desktop launches; retain the original profile."""
import argparse
import ast
import hashlib
import json
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import tempfile

UUID = "norvi-office-preview@norvi.local"
MOTION_UUID = "norvi-office-motion@norvi.local"
APPS = ("calc", "writer", "impress", "draw", "base", "math", "startcenter")


def preview_shortcuts(home, data, desktop):
    """Retire only unchanged launcher files attributed to the legacy installer.

    Keep the preview runtime, wrappers and manifest so saved work and provenance
    survive and native rollback can restore the preceding launcher arrangement.
    Unknown manifests or individually edited/foreign launchers are never adopted.
    """
    manifest = data / "norvi-office/visual-preview/shortcuts.json"
    if manifest.is_symlink() or not manifest.is_file():
        return []
    try:
        records = json.loads(manifest.read_text())["files"]
        paths = [Path(record["path"]) for record in records]
        shared = {home / ".local/bin/norvi-office-preview", home / ".local/bin/norvi-office-preview-remove",
                  *(data / "applications" / f"norvi-office-preview-{app}.desktop" for app in ("calc", "writer"))}
        complete = shared | {desktop / f"Office Preview - {app}.desktop" for app in ("calc", "writer")}
        if len(paths) != len(set(paths)) or set(paths) not in (shared, complete):
            return []
        selected = []
        for record, target in zip(records, paths):
            if target.suffix != ".desktop" or target.is_symlink() or not target.is_file():
                continue
            if sha(target) == record["sha256"]:
                selected.append(target)
        return selected
    except (OSError, ValueError, KeyError, TypeError):
        return []


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def quiet_startup(text):
    """Set StartupNotify=false in the main group of a desktop entry.

    The launcher shows its own loading prompt. A shell startup sequence that
    nothing activates, as happens whenever a running Office takes the request
    over, keeps GNOME's busy cursor for its full 15 s timeout.
    """
    output = []
    main = False
    for line in text.splitlines():
        if line.startswith("["):
            main = line == "[Desktop Entry]"
        elif main and line.startswith("StartupNotify="):
            continue
        output.append(line)
        if main and line.startswith("Exec="):
            output.append("StartupNotify=false")
    return "\n".join(output) + "\n"


def module_icon(assets, app):
    """Each application's own icon; the suite icon for the start center or a module without one."""
    icon = assets / "apps" / f"{app}.png"
    return icon if icon.is_file() else assets / "office.png"


THEME_SIZES = (16, 22, 24, 32, 48, 64, 96, 128, 192, 256, 512)


def theme_icons(assets, app):
    """An application's icon at every theme size, or nothing unless every size exists.

    A launcher naming one large file makes the shell shrink it on every draw, which
    blurs it at dock and menu sizes. Pre-rendered sizes in the icon theme are drawn
    as they are.
    """
    sizes = {size: assets / "apps" / (f"{app}.png" if size == 512 else
                                       f"hicolor/{size}x{size}/apps/norvi-office-{app}.png")
             for size in THEME_SIZES}
    return sizes if all(path.is_file() for path in sizes.values()) else {}


def refresh_icons(data):
    """Keep an existing user icon cache current; a stale cache hides new icons."""
    theme = data / "icons/hicolor"
    if (theme / "icon-theme.cache").is_file() and shutil.which("gtk-update-icon-cache"):
        subprocess.run(["gtk-update-icon-cache", "-q", "-t", "-f", str(theme)], check=False)


def locations():
    home = Path.home()
    data = Path(os.environ.get("XDG_DATA_HOME", home / ".local/share"))
    return home, data, data / "norvi-office/native-host"


def enabled(key="enabled-extensions"):
    return ast.literal_eval(subprocess.check_output(["gsettings", "get", "org.gnome.shell", key], text=True).replace("@as ", ""))


def switched_off(uuid):
    """The user's own switch: the Shell keeps an extension in this list off whatever the other list says."""
    return uuid in enabled("disabled-extensions")


def activation(add, uuid=UUID):
    values = [item for item in enabled() if item != uuid]
    if add:
        values.append(uuid)
    subprocess.run(["gsettings", "set", "org.gnome.shell", "enabled-extensions", repr(values)], check=True)


def prune_empty(directory):
    for path in sorted(directory.rglob("*"), key=lambda p: len(p.parts), reverse=True):
        if path.is_dir():
            try:
                path.rmdir()
            except OSError:
                pass
    try:
        directory.rmdir()
    except OSError:
        pass


def install(candidate, desktop_shortcuts=True):
    home, data, state = locations()
    if state.exists():
        raise ValueError("Desktop integration already exists; use its uninstall command before replacing it")
    candidate = candidate.resolve()
    package_hash = sha(candidate)
    root = data / "norvi-office/desktop-runtime" / package_hash[:16]
    with tempfile.TemporaryDirectory(prefix="office-native-install-") as directory:
        staged = Path(directory)
        subprocess.run(["dpkg-deb", "-x", str(candidate), str(staged)], check=True)
        share = staged / "usr/share/norvi-office"
        library = staged / "usr/lib/x86_64-linux-gnu/norvi-office/libnorvi-office-header.so"
        if not library.is_file() or not (share / "experimental/desktop/launch.py").is_file():
            raise ValueError("Candidate does not contain the direct desktop runtime")
        subprocess.run(["libreoffice", "--version"], check=True, stdout=subprocess.DEVNULL)
        if root.exists():
            for source in staged.rglob("*"):
                if source.is_file():
                    existing = root / source.relative_to(staged)
                    if existing.is_symlink() or not existing.is_file() or sha(existing) != sha(source):
                        raise ValueError("A retained desktop payload changed; preserved it")
        else:
            shutil.copytree(staged, root)
    launch = root / "usr/share/norvi-office/experimental/desktop/launch.py"
    assets = root / "usr/share/norvi-office/startup/assets"
    wrapper = home / ".local/bin/norvi-office"
    remover = home / ".local/bin/norvi-office-native-uninstall"
    payloads = {
        wrapper: (f'#!/bin/sh\nexec /usr/bin/python3 {shlex.quote(str(launch))} "$@"\n'.encode(), 0o755),
        remover: (f'#!/bin/sh\nexec /usr/bin/python3 {shlex.quote(str(state / "integrate.py"))} --uninstall\n'.encode(), 0o755),
        state / "enabled.json": (json.dumps({"enabled": True, "package_sha256": package_hash}).encode() + b"\n", 0o600),
    }
    desktop_dir = Path(subprocess.check_output(["xdg-user-dir", "DESKTOP"], text=True).strip())
    for app in APPS:
        target = data / "applications" / f"libreoffice-{app}.desktop"
        source = target if target.exists() else Path("/usr/share/applications") / target.name
        if not source.exists():
            continue
        icons = theme_icons(assets, app)
        for size, icon in icons.items():
            payloads[data / "icons/hicolor" / f"{size}x{size}/apps" / f"norvi-office-{app}.png"] = (icon.read_bytes(), 0o644)
        lines = []
        main = False
        for line in source.read_text().splitlines():
            if line.startswith("["):
                main = line == "[Desktop Entry]"
            if main and line.startswith("Name="):
                line = "Name=Office" + (" " + app.title() if app != "startcenter" else "")
            if main and line.startswith("Icon="):
                line = "Icon=" + (f"norvi-office-{app}" if icons else str(module_icon(assets, app)))
            # Existing integrated commands already reference the owned wrapper;
            # fallback upstream actions are rewritten without losing URI fields.
            if line.startswith("Exec=") and "libreoffice" in line and "norvi-office" not in line:
                args = shlex.split(line[5:])
                module = next((a[2:] for a in args if a.startswith("--") and a[2:] in ("calc", "writer", "impress", "draw", "base", "math", "startcenter")), app)
                fields = [a for a in args if a in ("%U", "%u", "%F", "%f")]
                line = f'Exec="{wrapper}" --desktop --app {module} ' + " ".join(fields)
            lines.append(line)
        content = quiet_startup("\n".join(lines)).encode()
        payloads[target] = (content, 0o644)
        if desktop_shortcuts and desktop_dir.is_absolute() and desktop_dir != home:
            name = "Office" if app == "startcenter" else f"Office {app.title()}"
            payloads[desktop_dir / f"{name}.desktop"] = (content, 0o755)
    extension = root / "usr/share/norvi-office/experimental/wayland-glass/extension"
    destination = data / "gnome-shell/extensions" / UUID
    if destination.exists():
        raise ValueError("An existing Office extension is unmanaged; preserved it")
    for source in extension.rglob("*"):
        if source.is_file() and "__pycache__" not in source.parts:
            relative = source.relative_to(extension)
            content = source.read_bytes()
            if relative.as_posix() == "metadata.json":
                metadata = json.loads(content)
                metadata.update(uuid=UUID, name="Norvi Office", description="Glass chrome for directly launched Norvi Office applications")
                content = (json.dumps(metadata, indent=2) + "\n").encode()
            payloads[destination / relative] = (content, 0o644)
    # Open equivalents for Office and Apple font names, for this user's session; an installed original
    # still wins. The package ships the file without root configuration.
    fonts_conf = root / "usr/share/fontconfig/conf.avail/30-norvi-office-fonts.conf"
    config_home = Path(os.environ.get("XDG_CONFIG_HOME", home / ".config"))
    if fonts_conf.is_file():
        payloads[config_home / "fontconfig/conf.d/30-norvi-office-fonts.conf"] = (fonts_conf.read_bytes(), 0o644)
    # Motion: fades and settles Office popups. Adds no geometry, input or content; the Shell loads a
    # newly installed extension at the next login.
    motion = root / "usr/share/norvi-office/experimental/motion"
    motion_destination = data / "gnome-shell/extensions" / MOTION_UUID
    if motion.is_dir():
        if motion_destination.exists():
            raise ValueError("An existing Office motion extension is unmanaged; preserved it")
        for source in sorted(motion.rglob("*")):
            if source.is_file() and "__pycache__" not in source.parts:
                payloads[motion_destination / source.relative_to(motion)] = (source.read_bytes(), 0o644)
    for target, (content, _mode) in payloads.items():
        if target.is_symlink():
            raise ValueError(f"Refusing to replace a symlink: {target.name}")
        if target.suffix == ".desktop":
            with tempfile.TemporaryDirectory() as directory:
                check = Path(directory) / target.name
                check.write_bytes(content)
                subprocess.run(["desktop-file-validate", str(check)], check=True)
    retired = preview_shortcuts(home, data, desktop_dir)
    state.mkdir(parents=True, mode=0o700)
    (state / "backups").mkdir(mode=0o700)
    shutil.copy2(__file__, state / "integrate.py")
    records = []
    for index, (target, (content, mode)) in enumerate(payloads.items()):
        backup = None
        if target.exists():
            backup = str(index)
            shutil.copy2(target, state / "backups" / backup)
        records.append({"path": str(target), "backup": backup, "sha256": hashlib.sha256(content).hexdigest()})
    for target in retired:
        backup = str(len(records))
        shutil.copy2(target, state / "backups" / backup)
        records.append({"path": str(target), "backup": backup, "sha256": sha(target),
                        "removed": True, "desktop": target.parent == desktop_dir})
    manifest = {"runtime": str(root), "files": records, "original_profile": "untouched",
                "activation": "native launchers ready; experimental compositor disabled"}
    (state / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    changed = set()
    try:
        for target, (content, mode) in payloads.items():
            target.parent.mkdir(parents=True, exist_ok=True)
            temporary = target.with_name(target.name + ".norvi-native-tmp")
            temporary.write_bytes(content)
            temporary.chmod(mode)
            temporary.replace(target)
            changed.add(target)
            if target.parent == desktop_dir and target.suffix == ".desktop":
                subprocess.run(["gio", "set", str(target), "metadata::trusted", "true"], check=True)
        for record in records:
            if record.get("removed"):
                target = Path(record["path"])
                if target.is_symlink() or not target.is_file() or sha(target) != record["sha256"]:
                    raise ValueError(f"A preview shortcut changed during installation: {target.name}")
                target.unlink()
                changed.add(target)
        # Native alpha is unqualified. An older, cached Shell module must also
        # stay disabled: replacing its files does not reload that module on
        # GNOME 50, and its preceding shader could mask new client pixels.
        activation(False)
        if motion_destination.is_dir():
            activation(True, MOTION_UUID)
            motion_on = not switched_off(MOTION_UUID)
        subprocess.run(["update-desktop-database", str(data / "applications")], check=True)
        refresh_icons(data)
    except Exception:
        for record in records:
            target = Path(record["path"])
            if target not in changed:
                continue
            if record["backup"] is not None:
                shutil.copy2(state / "backups" / record["backup"], target)
            elif target.is_file() and sha(target) == record["sha256"]:
                target.unlink()
        activation(False)
        activation(False, MOTION_UUID)
        prune_empty(destination)
        prune_empty(motion_destination)
        refresh_icons(data)
        shutil.rmtree(state)
        raise
    # Refresh an existing profile now, so that the first start after an update is as fast as any other. Office
    # does it at that start when this fails or a document is open. No time limit here: each step has its own,
    # and stopping it half-way would keep it from putting the previous package back.
    subprocess.run(["/usr/bin/python3", str(launch), "--prepare"], check=False,
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    print("Installed direct Office desktop launchers. Experimental compositor effects remain disabled.")
    if motion_destination.is_dir():
        print("Enabled Office motion; the Shell loads it at your next login." if motion_on else
              "Office motion stays off, as you left it. Office Settings > Appearance turns it on.")
    print("Original LibreOffice profile retained. Undo: norvi-office-native-uninstall")


def refresh_entries():
    """Update launchers written by an earlier install in place; uninstall still restores the originals."""
    _home, data, state = locations()
    manifest_path = state / "manifest.json"
    manifest = json.loads(manifest_path.read_text())
    changed, preserved = [], []
    for record in manifest["files"]:
        target = Path(record["path"])
        if record.get("removed") or target.suffix != ".desktop":
            continue
        if target.is_symlink() or not target.is_file() or sha(target) != record["sha256"]:
            preserved.append(target)
            continue
        text = target.read_text()
        updated = quiet_startup(text)
        if updated == text:
            continue
        content = updated.encode()
        with tempfile.TemporaryDirectory() as directory:
            check = Path(directory) / target.name
            check.write_bytes(content)
            subprocess.run(["desktop-file-validate", str(check)], check=True)
        temporary = target.with_name(target.name + ".norvi-native-tmp")
        temporary.write_bytes(content)
        temporary.chmod(target.stat().st_mode & 0o777)
        temporary.replace(target)
        record["sha256"] = hashlib.sha256(content).hexdigest()
        changed.append(target)
        # Replacing a Desktop copy drops its trusted flag.
        if target.parent != data / "applications":
            subprocess.run(["gio", "set", str(target), "metadata::trusted", "true"], check=False)
        # Keep the record in step as each file lands, so an interruption cannot strand a launcher.
        temporary = manifest_path.with_name("manifest.json.tmp")
        temporary.write_text(json.dumps(manifest, indent=2) + "\n")
        temporary.replace(manifest_path)
    if changed:
        subprocess.run(["update-desktop-database", str(data / "applications")], check=True)
    for target in preserved:
        print(f"Left {target.name} alone: it changed after installation")
    print(f"Updated {len(changed)} Office launchers" if changed else "Office launchers are already up to date")


def uninstall():
    _home, data, state = locations()
    manifest = json.loads((state / "manifest.json").read_text())
    deleted = set()
    for record in manifest["files"]:
        target = Path(record["path"])
        if record.get("removed"):
            if target.exists() or target.is_symlink():
                raise ValueError(f"A retired preview shortcut was replaced; preserved all files: {target.name}")
        elif not target.exists() and not target.is_symlink():
            # Removing an owned launcher is a user change too. Do not recreate
            # it from its preceding backup while restoring the other entries.
            deleted.add(target)
        elif target.is_symlink() or not target.is_file() or sha(target) != record["sha256"]:
            raise ValueError(f"A managed file changed; preserved all files: {target.name}")
    motion_off = switched_off(MOTION_UUID)
    for uuid in (UUID, MOTION_UUID):
        subprocess.run(["gnome-extensions", "disable", uuid], check=False, stdout=subprocess.DEVNULL,
                       stderr=subprocess.DEVNULL)
        activation(False, uuid)
    if not motion_off:
        # The command above also records motion as switched off by the user; an upgrade must not find that.
        values = [item for item in enabled("disabled-extensions") if item != MOTION_UUID]
        subprocess.run(["gsettings", "set", "org.gnome.shell", "disabled-extensions", repr(values)], check=True)
    for record in manifest["files"]:
        target = Path(record["path"])
        if target in deleted:
            continue
        if record["backup"] is not None:
            shutil.copy2(state / "backups" / record["backup"], target)
            if record.get("desktop"):
                subprocess.run(["gio", "set", str(target), "metadata::trusted", "true"], check=False)
        else:
            target.unlink()
    prune_empty(data / "gnome-shell/extensions" / UUID)
    prune_empty(data / "gnome-shell/extensions" / MOTION_UUID)
    subprocess.run(["update-desktop-database", str(data / "applications")], check=True)
    refresh_icons(data)
    shutil.rmtree(state)
    print("Restored previous Office launchers; retained both profiles and all documents. Open apps can be closed normally.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("candidate", nargs="?", type=Path)
    parser.add_argument("--uninstall", action="store_true")
    parser.add_argument("--refresh", action="store_true",
                        help="Update existing launchers in place; edited ones are left alone")
    parser.add_argument("--no-desktop-shortcuts", action="store_true",
                        help="Install application-menu entries without adding desktop copies")
    args = parser.parse_args()
    if not args.uninstall and not args.refresh and args.candidate is None:
        parser.error("Provide a locally qualified Debian candidate")
    try:
        if args.refresh:
            refresh_entries()
        elif args.uninstall:
            uninstall()
        else:
            install(args.candidate, not args.no_desktop_shortcuts)
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        parser.exit(1, f"Office desktop integration: {error}\n")
