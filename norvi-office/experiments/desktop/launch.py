#!/usr/bin/python3
"""Launch the actual suite on the current desktop using a persistent Norvi profile."""
import argparse
import fcntl
import importlib.util
from hashlib import sha256
import json
import os
from pathlib import Path
import secrets
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from urllib.parse import urlsplit
import xml.etree.ElementTree as ET
from zipfile import BadZipFile, ZipFile

HERE = Path(__file__).resolve().parent
HEADER = HERE.parent / "native-header"
SHARE = HERE.parents[1]
sys.path.insert(0, str(HEADER))
from uno_utils import connect, prop, stop_office  # noqa: E402
import calc_ribbon  # noqa: E402
from calc_ribbon import prepare, preview_package, SHORTCUTS  # noqa: E402
import accents  # noqa: E402

APPS = ("writer", "calc", "impress", "draw", "base", "math", "startcenter")
# Not applications: the engine without a window, so that the first document opens faster, and an update's
# refresh of the profile alone, so that the first start after it is not the slow one.
READY, PREPARE = "ready", "prepare"


def service_pipe(profile, stage="runtime"):
    return "norvi_" + stage + "_" + sha256(profile.resolve().as_uri().encode()).hexdigest()[:20]


def service_bus(profile):
    return "dev.norvi.OfficeHeader.Desktop.p" + sha256(profile.resolve().as_uri().encode()).hexdigest()[:20]


ENGINE = (Path("/usr/lib/libreoffice/program/libmergedlo.so"), Path("/usr/bin/gnome-shell"))


def state_root():
    return Path(os.environ.get("XDG_STATE_HOME", Path.home() / ".local/state")) / "norvi-office/desktop"


def versions():
    """The engine's and the Shell's version. Asking them takes longer than the rest of the launcher, so the
    answer is kept until a package update replaces either file."""
    kept = state_root() / "engine.json"
    try:
        files = [[str(path), stat.st_mtime_ns, stat.st_size, stat.st_ino]
                 for path in ENGINE for stat in (path.stat(),)]
    except OSError:
        files = None  # an engine installed elsewhere is asked every time
    try:
        record = json.loads(kept.read_text())
        if files and record["files"] == files:
            return record["office"], record["shell"]
    except (OSError, KeyError, TypeError, ValueError):
        pass
    office = subprocess.check_output(["libreoffice", "--version"], text=True).split()[1]
    shell = subprocess.check_output(["gnome-shell", "--version"], text=True).split()[-1].split(".")[0]
    if files:
        try:
            kept.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            kept.write_text(json.dumps({"files": files, "office": office, "shell": shell}) + "\n")
        except OSError:
            pass  # asked again next time
    return office, shell


def qualified():
    contract = json.loads((SHARE / "compatibility.json").read_text())["experimental_native_adapter"]
    office, shell = versions()
    return office in contract["libreoffice_versions"] and shell in contract["gnome_shell_versions"]


def command(app, files, profile=None, pipe=None):
    # Interactive applications retain normal crash recovery. --norestore belongs
    # only to disposable/headless initialization and qualification processes.
    args = ["soffice", "--nologo"]
    if profile:
        args.append("-env:UserInstallation=" + profile.as_uri())
    if pipe:
        args.append(f"--accept=pipe,name={pipe};urp;")
    if app == READY:
        args.append("--nodefault")
    elif app != "startcenter":
        args.append("--" + app)
    args.extend(target if urlsplit(target).scheme else str(Path(target).expanduser().resolve()) for target in files)
    return args


# Extensions folded into the managed presentation package, each under its own folder.
EXTRAS = (("agent-bridge", "NorviAgentBridge.oxt"), ("design-pack", "NorviDesign.oxt"))


def extras():
    return tuple((folder, SHARE / "extensions" / name) for folder, name in EXTRAS
                 if (SHARE / "extensions" / name).is_file())


def presentation_revision(accent=accents.DEFAULT):
    """Hash inputs, ignoring ZIP timestamps and ordering from package builds.

    The accent is an input: a new desktop accent refreshes the tinted icons.
    """
    # v3: packages count by their entries' checksums; unpacking the icon theme on every launch took 60 ms.
    digest = sha256(b"norvi-desktop-presentation-v3\0")

    def add(name, contents):
        for value in (name.encode(), contents):
            digest.update(len(value).to_bytes(8, "big"))
            digest.update(value)

    # The ribbon generator and the style samples it draws into the icon theme.
    for name in ("calc_ribbon.py", "style_samples.py", "style_samples.json"):
        add(name, (HEADER / name).read_bytes())
    add("accent", json.dumps(accents.colours(accent), sort_keys=True).encode())
    for name, path in (("preset", SHARE / "extensions/NorviGlass.oxt"),
                       ("official-icons", calc_ribbon.SYSTEM_ICONS), *extras()):
        with ZipFile(path) as archive:
            for entry in sorted(archive.infolist(), key=lambda item: item.filename):
                add(name + "/" + entry.filename, b"%d %d" % (entry.CRC, entry.file_size))
    return digest.hexdigest()


def owned_package(path, expected=None):
    """Legacy packages have identity, while newly recorded packages have a digest."""
    if path.is_symlink() or not path.is_file():
        raise ValueError("Missing or replaced Norvi presentation package; preserved it for recovery")
    contents = path.read_bytes()
    actual = sha256(contents).hexdigest()
    if expected is not None and actual != expected:
        raise ValueError("The Norvi presentation package was edited; preserved it for recovery")
    try:
        with ZipFile(path) as archive:
            description = ET.fromstring(archive.read("description.xml"))
            identifier = description.find("{http://openoffice.org/extensions/description/2006}identifier")
            if identifier is None or identifier.get("value") != "dev.norvi.NorviGlass" or \
                    "norvi_glass.xcu" not in archive.namelist():
                raise ValueError("Unknown Norvi presentation package; preserved it for recovery")
    except (BadZipFile, KeyError, ET.ParseError) as error:
        raise ValueError("Unknown Norvi presentation package; preserved it for recovery") from error
    return actual


def profile_live(root, profile, proc=Path("/proc")):
    """Check exact profile arguments, including Office opened outside our wrapper."""
    try:
        if running(root, profile):
            return True
        processes = list(proc.iterdir())
    except OSError:
        # A known record or unavailable process inventory cannot prove closure.
        return True
    expected = {("-env:UserInstallation=" + path.as_uri()).encode() for path in (profile, profile.resolve())}
    for process in processes:
        if not process.name.isdecimal():
            continue
        try:
            owner = process.stat().st_uid
        except OSError:
            continue
        if owner != os.getuid():
            continue
        try:
            if expected.intersection(process.joinpath("cmdline").read_bytes().split(b"\0")):
                return True
        except (FileNotFoundError, ProcessLookupError):
            continue
        except OSError:
            # An owned process whose arguments are unavailable may be our target.
            return True
    return False


EMPTY_TOOLBAR = ('<?xml version="1.0" encoding="UTF-8"?>\n'
                 '<!DOCTYPE toolbar:toolbar PUBLIC "-//OpenOffice.org//DTD OfficeDocument 1.0//EN" "toolbar.dtd">\n'
                 '<toolbar:toolbar xmlns:toolbar="http://openoffice.org/2001/toolbar" '
                 'xmlns:xlink="http://www.w3.org/1999/xlink"/>')


def quiet_shortcuts(profile):
    """The header owns open, save, undo and redo. A customised bar is left alone."""
    for module in ("simpress", "sdraw"):
        target = profile / "user/config/soffice.cfg/modules" / module / "toolbar/notebookbarshortcuts.xml"
        target.parent.mkdir(parents=True, exist_ok=True)
        try:
            with target.open("x") as output:
                output.write(EMPTY_TOOLBAR)
        except FileExistsError:
            pass


def refresh_ribbon(root, profile, env, record, staging):
    """Update the Calc ribbon only while it is one this runtime wrote, unedited."""
    target = profile / calc_ribbon.RIBBON
    if target.is_symlink() or not target.is_file():
        return {}
    current = sha256(target.read_bytes()).hexdigest()
    if current not in calc_ribbon.RETIRED_RIBBONS | {record.get("ribbon_sha256")}:
        return {}
    contents = calc_ribbon.ribbon(env, native=True)
    backup = root / ("notebookbar.backup-" + current + ".ui")
    if not backup.exists():
        backup.write_bytes(target.read_bytes())
    candidate = staging / "notebookbar.ui"
    candidate.write_bytes(contents)
    candidate.replace(target)
    return {"ribbon_sha256": sha256(contents).hexdigest()}


def module_ribbons(profile, record):
    """Writer, Impress and Draw get the grouped Home tab unless the profile has its own layout."""
    written = dict(record.get("ribbons", {}))
    for module in calc_ribbon.MODULES:
        target = profile / calc_ribbon.RIBBON.replace("scalc", module)
        contents = calc_ribbon.module_ribbon(module)
        # A file equal to this runtime's layout is ours even when an interrupted run never recorded it.
        ours = {written.pop(module, None), contents and sha256(contents).hexdigest()}
        if target.is_symlink() or (target.exists() and (
                not target.is_file() or sha256(target.read_bytes()).hexdigest() not in ours)):
            continue
        if contents is None:
            # An engine update changed the official layout: its own ribbon returns.
            target.unlink(missing_ok=True)
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        candidate = target.with_name("notebookbar.new")
        candidate.write_bytes(contents)
        candidate.replace(target)
        written[module] = sha256(contents).hexdigest()
    return {"ribbons": written}


def refresh_presentation(root, profile, env, record):
    # Never invoke unopkg or a setup/headless Office against a live profile.
    if profile_live(root, profile):
        return
    package = root / "NorviDesktop.oxt"
    previous = owned_package(package, record.get("presentation_package_sha256"))
    accent = env.get("NORVI_OFFICE_ACCENT") or accents.DEFAULT
    revision = presentation_revision(accent)
    if record.get("presentation_revision") == revision:
        return
    backup = root / ("NorviDesktop.backup-" + previous + ".oxt")
    if backup.is_symlink() or (backup.exists() and (not backup.is_file() or sha256(backup.read_bytes()).hexdigest() != previous)):
        raise ValueError("The presentation backup path was replaced; preserved it for recovery")
    with tempfile.TemporaryDirectory(prefix=".presentation-refresh-", dir=root) as temporary:
        staging = Path(temporary)
        candidate = staging / "NorviDesktop.oxt"
        preview_package(SHARE / "extensions/NorviGlass.oxt", candidate, accent=accent, extras=extras())
        current = owned_package(candidate)
        marker = staging / "profile-ready.json"
        if profile_live(root, profile):
            return
        owned_package(package, previous)
        if not backup.exists():
            with backup.open("xb") as saved:
                saved.write(package.read_bytes())
            backup.chmod(0o600)
        arguments = ["unopkg", "add", "--force", "-env:UserInstallation=" + profile.as_uri()]
        replaced = False
        try:
            subprocess.run([*arguments, str(candidate)], env=env, check=True, timeout=60)
            owned_package(package, previous)
            candidate.replace(package)
            replaced = True
            # The engine keeps each icon it has drawn, by name: changed artwork would keep its old drawing.
            for style in ("sifr_dark_svg", "sifr_svg"):
                shutil.rmtree(profile / "cache" / style, ignore_errors=True)
            quiet_shortcuts(profile)
            marker.write_text(json.dumps({**record, "presentation_revision": revision,
                                         "presentation_package_sha256": current,
                                         **refresh_ribbon(root, profile, env, record, staging),
                                         **module_ribbons(profile, record)}) + "\n")
            marker.replace(root / "profile-ready.json")
        except Exception as error:
            try:
                if profile_live(root, profile):
                    raise RuntimeError("Profile became live; close Office before retrying recovery")
                subprocess.run([*arguments, str(backup)], env=env, check=True, timeout=60)
                if replaced:
                    owned_package(package, current)
                    restore = staging / "restore.oxt"
                    restore.write_bytes(backup.read_bytes())
                    restore.replace(package)
            except Exception as rollback:
                raise RuntimeError(f"Presentation refresh failed; backup retained at {backup}. Rollback failed: {rollback}") from error
            raise RuntimeError("Presentation refresh failed; previous package restored. Retry after resolving the error") from error


def initialize(root, env):
    profile = root / "profile-calc"
    ready = root / "profile-ready.json"
    if ready.is_symlink() or profile.is_symlink():
        raise ValueError("The Norvi profile or ready record was replaced; preserved it for recovery")
    if ready.exists():
        record = json.loads(ready.read_text())
        if record.get("schema") != 1 or record.get("separate_profile") != str(profile) or not profile.is_dir():
            raise ValueError("Unknown Norvi profile record; preserved it for recovery")
        refresh_presentation(root, profile, env, record)
        return profile
    if profile.exists():
        raise ValueError("An unfinished Norvi profile exists; preserved it for recovery")
    package = root / "NorviDesktop.oxt"
    if package.exists() or package.is_symlink():
        raise ValueError("An unfinished Norvi presentation package exists; preserved it for recovery")
    accent = env.get("NORVI_OFFICE_ACCENT") or accents.DEFAULT
    revision = presentation_revision(accent)
    preview_package(SHARE / "extensions/NorviGlass.oxt", package, accent=accent, extras=extras())
    subprocess.run(["unopkg", "add", "-env:UserInstallation=" + profile.as_uri(), str(package)], env=env, check=True)
    prepare(profile, native=True, environment=env)
    quiet_shortcuts(profile)
    pipe = service_pipe(profile, "setup")
    with (root / "setup.log").open("w") as log:
        office = subprocess.Popen(["soffice", "-env:UserInstallation=" + profile.as_uri(), "--headless",
                                   "--norestore", f"--accept=pipe,name={pipe};urp;"],
                                  env=env, stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
        try:
            context = connect(pipe, profile)
            supplier = context.getValueByName("/singletons/com.sun.star.ui.theModuleUIConfigurationManagerSupplier")
            manager = supplier.getUIConfigurationManager("com.sun.star.text.TextDocument")
            settings = manager.getSettings(SHORTCUTS, True)
            for index in reversed(range(settings.getCount())):
                settings.removeByIndex(index)
            manager.replaceSettings(SHORTCUTS, settings)
            manager.store()
            provider = context.ServiceManager.createInstanceWithContext("com.sun.star.configuration.ConfigurationProvider", context)
            config = provider.createInstanceWithArguments("com.sun.star.configuration.ConfigurationUpdateAccess",
                (prop("nodepath", "/org.openoffice.Office.Common/Save/Document"),))
            config.AutoSave = True
            config.AutoSaveTimeIntervall = 5
            config.commitChanges()
            context.ServiceManager.createInstanceWithContext("com.sun.star.frame.Desktop", context).terminate()
        finally:
            stop_office(office)
    ribbon = profile / calc_ribbon.RIBBON
    ready.write_text(json.dumps({"separate_profile": str(profile), "schema": 1,
                                "presentation_revision": revision,
                                "presentation_package_sha256": owned_package(package),
                                **({"ribbon_sha256": sha256(ribbon.read_bytes()).hexdigest()}
                                   if ribbon.is_file() else {}),
                                **module_ribbons(profile, {})}) + "\n")
    return profile


def running(root, profile):
    record = root / "running.json"
    if not record.exists():
        return False
    item = json.loads(record.read_text())
    try:
        process = Path(f'/proc/{item["office_group"]}/cmdline').read_bytes()
    except FileNotFoundError:
        return False
    return Path(item["profile"]).resolve() == profile.resolve() and \
        f'--accept=pipe,name={item["pipe"]};urp;'.encode() in process.split(b"\0") and \
        ("-env:UserInstallation=" + profile.as_uri()).encode() in process.split(b"\0")


def retire_idle(root, profile, env, wait=15, run=None):
    """Close an Office that is still running with no window open when an updated presentation is waiting, or
    when the desktop's high contrast was switched since it started.

    Office can outlive its last window, and a launch then reuses it: the refresh, which never touches a live
    profile, would wait for a restart nobody makes. With nothing open, closing it loses nothing, so this
    launch starts the updated Office instead. An Office with any window or document open is left alone.
    The check and the close run together on Office's main thread, so nothing can open in between; when
    Office is too busy to run them, it is left alone too."""
    try:
        ready = json.loads((root / "profile-ready.json").read_text())
        if not running(root, profile):
            return False
        started = json.loads((root / "running.json").read_text())
        if started.get("contrast", False) == accents.high_contrast() and ready.get("presentation_revision") == \
                presentation_revision(env.get("NORVI_OFFICE_ACCENT") or accents.DEFAULT):
            return False
        context = connect(json.loads((root / "running.json").read_text())["pipe"], profile)
        manager = context.ServiceManager
        desktop = manager.createInstanceWithContext("com.sun.star.frame.Desktop", context)
        if run is None:
            from actions import on_main as run

        def close_if_idle():
            if desktop.getFrames().getCount() or desktop.getComponents().createEnumeration().hasMoreElements():
                return False
            try:
                return bool(desktop.terminate())
            except Exception:
                return True  # the connection closes as Office exits
        main = manager.createInstanceWithContext("com.sun.star.awt.AsyncCallback", context)
        if not run(main, close_if_idle, 10):
            return False
    except Exception:
        return False
    until = time.monotonic() + wait
    while running(root, profile) and time.monotonic() < until:
        time.sleep(.1)
    return not running(root, profile)


HELPERS = {"broker": "actions.py", "geometry": "geometry_relay.py"}


def helper_alive(root, record, role, proc=Path("/proc")):
    """A reused PID is not proof that our helper is still running."""
    try:
        pid = record[role]
        if not isinstance(pid, int) or isinstance(pid, bool) or pid <= 0:
            return False
        process = proc / str(pid)
        if process.stat().st_uid != os.getuid():
            return False
        arguments = process.joinpath("cmdline").read_bytes().split(b"\0")
        values = dict(item.split(b"=", 1) for item in process.joinpath("environ").read_bytes().split(b"\0") if b"=" in item)
        return values.get(b"NORVI_OFFICE_SESSION_DIR") == str(root).encode() and \
            (role != "broker" or str(record.get("pipe", "")).encode() in arguments) and any(
            Path(os.fsdecode(arg)).name == HELPERS[role] and
            Path(os.fsdecode(arg)).parent.name == "native-header" for arg in arguments if arg)
    except (KeyError, OSError):
        return False


def ensure_helpers(root, record, env):
    """Recover failed presentation helpers without closing any Office document."""
    for role, script in HELPERS.items():
        if helper_alive(root, record, role):
            continue
        arguments = [record["pipe"]] if role == "broker" else []
        with (root / (role + ".log")).open("a") as log:
            process = subprocess.Popen([sys.executable, str(HEADER / script), *arguments], env=env, cwd=root,
                                       stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
        record[role] = process.pid
        # Retain each successfully created helper even if a later spawn fails.
        (root / "running.json").write_text(json.dumps(record) + "\n")
    return record


def shown_frame(desktop):
    """The first Office window on screen, a document's or the start centre's. The desktop's "current" one would
    not do: it is none while another window has the keyboard, and the start centre never counts as one."""
    try:
        frames = desktop.getFrames()
        for index in range(frames.getCount()):
            frame = frames.getByIndex(index)
            if frame.getContainerWindow().isVisible():
                return frame
    except Exception:
        pass  # a window opened or closed meanwhile; the caller looks again
    return None


def wait_for_window(root, context):
    """Until Office shows a window, 20 s at most. A new profile's first one also gets its defaults."""
    desktop = context.ServiceManager.createInstanceWithContext("com.sun.star.frame.Desktop", context)
    first = not (root / "first-window.json").exists()
    until = time.monotonic() + 20
    while time.monotonic() < until:
        frame = shown_frame(desktop)
        if frame is not None and (not first or frame.getController() is not None):
            if first:
                first_window(root, context, frame)
            return
        time.sleep(.05)


def first_window(root, context, frame):
    """Start a new profile without the side panel. Initial default only: later sidebar choices persist."""
    from actions import Status, on_main
    import uno

    class Sidebar(Status):
        visible = None

        def statusChanged(self, event):
            self.visible = event.State if event.IsEnabled else None

    url = uno.createUnoStruct("com.sun.star.util.URL")
    url.Complete = ".uno:Sidebar"
    transformer = context.ServiceManager.createInstanceWithContext("com.sun.star.util.URLTransformer", context)
    _, url = transformer.parseStrict(url)
    helper = context.ServiceManager.createInstanceWithContext("com.sun.star.frame.DispatchHelper", context)

    def hide_sidebar():
        dispatch = frame.queryDispatch(url, "", 0)
        if dispatch is None:
            return False  # Base has no sidebar: the first window that has one sets the default
        listener = Sidebar()
        dispatch.addStatusListener(listener, url)
        dispatch.removeStatusListener(listener, url)
        if listener.visible is True:
            helper.executeDispatch(frame, ".uno:Sidebar", "", 0, ())
        return True
    try:
        done = on_main(context.ServiceManager.createInstanceWithContext("com.sun.star.awt.AsyncCallback", context),
                       hide_sidebar, 10)
    except TimeoutError:
        done = False  # Office is busy: the next start's first window sets the default
    if done:
        (root / "first-window.json").write_text('{"configured":true}\n')


def launch(app, files):
    root = state_root()
    if app in (READY, PREPARE) and not (root / "profile-ready.json").exists():
        return {"ready": False, "reason": "Office has not been opened yet"}
    if not qualified():
        if app not in (READY, PREPARE):
            subprocess.Popen(command(app, files), start_new_session=True)
        return {"native": False, "reason": "unsupported engine or desktop"}
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    with (root / "launch.lock").open("w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | (fcntl.LOCK_NB if app == PREPARE else 0))
        except BlockingIOError:
            return {"prepared": False, "reason": "Office is starting, which does the same"}
        env = dict(os.environ)
        for key in ("NORVI_OFFICE_TEST_DIR", "GTK3_MODULES", "GTK_MODULES", "AT_SPI_BUS_ADDRESS"):
            env.pop(key, None)
        # The desktop accent picks the matching dark theme; the header keeps the
        # suite colours in step with later changes while Office runs.
        accent = accents.current()
        env.update(NORVI_OFFICE_SESSION_DIR=str(root), SAL_USE_VCLPLUGIN="gtk3", GDK_BACKEND="wayland",
                   NORVI_OFFICE_ACCENT=accent, NORVI_OFFICE_CALC_RIBBON="1")
        contrast = accents.high_contrast()
        if contrast:
            for key in ("GTK_THEME", "NORVI_OFFICE_STYLE"):
                env.pop(key, None)
        else:
            env["GTK_THEME"] = accents.theme(accent)
        marker = root / "native-session.json"
        if not marker.exists():
            marker.write_text(json.dumps({"mode": "desktop", "token": secrets.token_hex(32)}) + "\n")
            marker.chmod(0o600)
        env["NORVI_OFFICE_HEADER_TOKEN"] = json.loads(marker.read_text())["token"]
        schemas = Path.home() / ".local/share/gnome-shell/extensions/blur-my-shell@aunetx/schemas"
        env["NORVI_OFFICE_POPUP_SCHEMAS"] = str(schemas)
        original = Path.cwd()
        os.chdir(root)
        try:
            retire_idle(root, root / "profile-calc", env)
            # Headless profile creation never loads the native GTK module.
            profile = initialize(root, env)
        finally:
            os.chdir(original)
        if app == PREPARE:
            return {"prepared": not running(root, profile)}  # an open document leaves it to the next start
        pipe = service_pipe(profile)
        env["NORVI_OFFICE_PROFILE_URI"] = profile.as_uri()
        env["NORVI_OFFICE_HEADER_BUS"] = service_bus(profile)
        env["GTK3_MODULES"] = str(HERE.parents[3] / "lib/x86_64-linux-gnu/norvi-office/libnorvi-office-header.so")
        if not contrast:
            env["NORVI_OFFICE_STYLE"] = str(HEADER / "office.css")
        if running(root, profile):
            record = json.loads((root / "running.json").read_text())
            # A retained legacy runtime may have its older channel name. Verify
            # the actual service before restarting helpers or opening documents.
            context = connect(record["pipe"], profile)
            env["NORVI_OFFICE_HEADER_BUS"] = record.get("bus", "dev.norvi.OfficeHeader.Desktop")
            ensure_helpers(root, record, env)
            if app == READY:
                return {"native": True, "reused": True, "profile": str(profile)}
            # An Office kept ready may show its very first window now; that one still gets the defaults.
            shown = shown_frame(context.ServiceManager.createInstanceWithContext(
                "com.sun.star.frame.Desktop", context)) if not (root / "first-window.json").exists() else None
            # It lives as long as a dialog it opens, so it must not hold the caller's output open.
            with (root / "office.log").open("a") as log:
                subprocess.Popen(command(app, files, profile), env=env, stdout=log, stderr=subprocess.STDOUT,
                                 start_new_session=True)
            result = {"native": True, "reused": True, "profile": str(profile)}
            if (root / "first-window.json").exists() or shown:
                return result
        else:
            if (root / "running.json").exists():
                previous = json.loads((root / "running.json").read_text())
                for role in ("broker", "geometry"):
                    try:
                        if helper_alive(root, previous, role):
                            os.kill(previous[role], signal.SIGTERM)
                    except (KeyError, FileNotFoundError, ProcessLookupError):
                        pass
            # Geometry receipts from earlier header builds: diagnostics nothing reads, one per window ever opened.
            for receipt in root.glob("geometry-*.json"):
                receipt.unlink(missing_ok=True)
            with (root / "office.log").open("w") as log:
                office = subprocess.Popen(command(app, files, profile, pipe), env=env, cwd=root,
                                          stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
            result = {"native": True, "office_group": office.pid, "profile": str(profile), "pipe": pipe,
                      "bus": env["NORVI_OFFICE_HEADER_BUS"], "contrast": contrast}
            (root / "running.json").write_text(json.dumps(result) + "\n")
            context = connect(pipe, profile)
            ensure_helpers(root, result, env)
            if app == READY:
                return result
    # Without the lock: the next document need not wait for this one's window.
    wait_for_window(root, context)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--desktop", action="store_true")
    parser.add_argument("--worker", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--app", choices=APPS, default="startcenter")
    parser.add_argument("--ready", action="store_true", help="Start Office without a window")
    parser.add_argument("--prepare", action="store_true", help="Bring the profile up to date without starting Office")
    parser.add_argument("files", nargs="*")
    args = parser.parse_args()
    if args.ready or args.prepare:
        print(json.dumps(launch(READY if args.ready else PREPARE, [])))
        return None
    if not args.worker:
        # The worker first: loading GTK for the prompt must not delay Office.
        worker = subprocess.Popen([sys.executable, str(HERE / "launch.py"), "--worker", "--app", args.app,
                                   "--", *args.files], start_new_session=True)
        spec = importlib.util.spec_from_file_location("office_loading", SHARE / "startup/launch.py")
        startup = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(startup)
        startup.GIVE_UP_AFTER = 30
        return startup.show_until_ready(worker, allow_startcenter=args.app == "startcenter",
                                        record=state_root() / "running.json")
    try:
        print(json.dumps(launch(args.app, args.files)))
    except Exception as error:
        import gi
        gi.require_version("Gtk", "3.0")
        from gi.repository import Gtk
        if Gtk.init_check()[0]:
            dialog = Gtk.MessageDialog(message_type=Gtk.MessageType.ERROR, buttons=Gtk.ButtonsType.CLOSE,
                                       text="Office could not start")
            dialog.format_secondary_text(str(error))
            dialog.run()
            dialog.destroy()
        parser.exit(1, f"Office: {error}\n")


if __name__ == "__main__":
    raise SystemExit(main())
