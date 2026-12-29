import ast
import hashlib
import importlib.util
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class NativeDesktopTests(unittest.TestCase):
    def test_connected_profile_must_match_before_any_document_commands(self):
        with patch.dict(sys.modules, {"uno": SimpleNamespace()}):
            utilities = load("native_profile_check", ROOT / "norvi-office/experiments/native-header/uno_utils.py")
        profile = Path("/tmp/native-profile-one")
        actual = (profile / "user").as_uri()
        service = SimpleNamespace(substituteVariables=lambda _value, _required: actual)
        context = SimpleNamespace(ServiceManager=SimpleNamespace(createInstanceWithContext=lambda _name, _context: service))
        utilities.verify_profile(context, profile)
        actual = Path("/tmp/native-profile-two/user").as_uri()
        with self.assertRaises(RuntimeError):
            utilities.verify_profile(context, profile)

    def test_direct_launch_preserves_real_document_arguments_without_a_development_desktop(self):
        with patch.dict(sys.modules, {"uno_utils": SimpleNamespace(connect=None, prop=None, stop_office=None),
                                      "calc_ribbon": SimpleNamespace(prepare=None, preview_package=None, SHORTCUTS=None)}):
            runtime = load("native_launch_test", ROOT / "norvi-office/experiments/desktop/launch.py")
        files = ["https://example.invalid/work%20plan.xlsx", "/tmp/work plan.ods"]
        args = runtime.command("calc", files, Path("/tmp/persistent office profile"), "office-test")
        self.assertEqual(args[-2:], [files[0], str(Path(files[1]).resolve())])
        self.assertIn("-env:UserInstallation=file:///tmp/persistent%20office%20profile", args)
        self.assertIn("--calc", args)
        self.assertNotIn("--headless", args)
        self.assertNotIn("--norestore", args)
        self.assertNotIn("gnome-shell", args)
        self.assertFalse(any("Ember" in arg or "devkit" in arg for arg in args))
        self.assertNotEqual(runtime.service_pipe(Path("/tmp/profile-one")), runtime.service_pipe(Path("/tmp/profile-two")))
        self.assertEqual(runtime.service_pipe(Path("/tmp/profile-one")), runtime.service_pipe(Path("/tmp/profile-one")))

    def test_original_profile_shortcuts_and_documents_survive_install_edit_protection_and_rollback(self):
        self.exercise_install(False)

    def test_each_application_has_its_own_icon_with_provenance(self):
        startup = load("startup_icons_test", ROOT / "norvi-office/experiments/startup/integrate.py")
        assets = ROOT / "norvi-office/experiments/startup/assets"
        startup.verify_icons(assets)
        for module in ("writer", "calc", "impress", "draw", "base", "math"):
            icon = startup.module_icon(assets, module)
            self.assertEqual(icon, assets / "apps" / f"{module}.png")
            with open(icon, "rb") as image:
                self.assertEqual(image.read(8), b"\x89PNG\r\n\x1a\n")
        self.assertEqual(startup.module_icon(assets, "startcenter"), assets / "office.png")
        with tempfile.TemporaryDirectory() as directory:
            copy = Path(directory) / "assets"
            shutil.copytree(assets, copy)
            (copy / "apps/draw.png").write_bytes(b"replaced artwork")
            with self.assertRaises(ValueError):
                startup.verify_icons(copy)

    def test_application_menu_enrollment_omits_new_desktop_copies(self):
        self.exercise_install(False, desktop_shortcuts=False)

    def test_removal_preserves_deleted_entries_and_refuses_replacements(self):
        installer = load("native_removed_shortcuts_test", ROOT / "norvi-office/experiments/desktop/integrate.py")
        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory)
            data = home / "share"
            state = data / "norvi-office/native-host"
            backups = state / "backups"
            backups.mkdir(parents=True)
            deleted = home / "Office Calc.desktop"
            kept = home / "Office Writer.desktop"
            kept.write_bytes(b"managed writer")
            (backups / "0").write_bytes(b"previous calc shortcut")
            (backups / "1").write_bytes(b"previous writer shortcut")
            records = [{"path": str(deleted), "backup": "0", "sha256": hashlib.sha256(b"managed calc").hexdigest()},
                       {"path": str(kept), "backup": "1", "sha256": installer.sha(kept)}]
            (state / "manifest.json").write_text(json.dumps({"files": records}))
            with patch.object(installer, "locations", return_value=(home, data, state)), \
                    patch.object(installer, "enabled", return_value=[]), \
                    patch.object(installer, "activation") as activate, \
                    patch.object(installer.subprocess, "run") as run:
                # A dangling symlink is a replacement, not a deletion.
                deleted.symlink_to(home / "missing user target")
                with self.assertRaises(ValueError):
                    installer.uninstall()
                self.assertTrue(deleted.is_symlink())
                activate.assert_not_called()
                run.assert_not_called()
                deleted.unlink()
                installer.uninstall()
            self.assertFalse(deleted.exists())
            self.assertEqual(kept.read_bytes(), b"previous writer shortcut")
            self.assertFalse(state.exists())

    def test_failed_activation_restores_the_complete_previous_integration(self):
        self.exercise_install(True)

    def test_preview_changed_during_install_is_preserved_while_new_shortcuts_are_rolled_back(self):
        self.exercise_install("preview-edit")

    def exercise_install(self, fail, desktop_shortcuts=True):
        installer = load("native_installer_test", ROOT / "norvi-office/experiments/desktop/integrate.py")
        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory) / "home"
            data, desktop = home / "share", home / "Desktop"
            state = data / "norvi-office/native-host"
            original = home / ".config/libreoffice/4/user/registrymodifications.xcu"
            original.parent.mkdir(parents=True)
            original.write_bytes(b"original profile must remain untouched")
            saved = home / "important work.ods"
            saved.write_bytes(b"saved work")
            wrapper = home / ".local/bin/norvi-office"
            wrapper.parent.mkdir(parents=True)
            wrapper.write_bytes(b"previous startup launcher")
            target = data / "applications/libreoffice-calc.desktop"
            target.parent.mkdir(parents=True)
            text = ("[Desktop Entry]\nType=Application\nName=Existing Calc\nExec=libreoffice --calc %U\nIcon=libreoffice-calc\n"
                    "StartupNotify=true\nActions=New;\n[Desktop Action New]\nName=New\nExec=libreoffice --calc\n")
            target.write_text(text)
            for app in installer.APPS:
                if app != "calc":
                    (target.parent / f"libreoffice-{app}.desktop").write_text(text.replace("Calc", app.title()).replace("--calc", "--" + app))
            original_entries = {path: path.read_bytes() for path in target.parent.glob("libreoffice-*.desktop")}
            desktop.mkdir(parents=True)
            preview_manifest = data / "norvi-office/visual-preview/shortcuts.json"
            preview_manifest.parent.mkdir(parents=True)
            preview_paths = [home / ".local/bin/norvi-office-preview", home / ".local/bin/norvi-office-preview-remove",
                             *(data / "applications" / f"norvi-office-preview-{app}.desktop" for app in ("calc", "writer")),
                             *(desktop / f"Office Preview - {app}.desktop" for app in ("calc", "writer"))]
            preview_records = []
            for path in preview_paths:
                path.write_bytes(("original preview " + path.name).encode())
                preview_records.append({"path": str(path), "sha256": hashlib.sha256(path.read_bytes()).hexdigest()})
            preview_manifest.write_text(json.dumps({"files": preview_records}))
            edited_preview = desktop / "Office Preview - writer.desktop"
            edited_preview.write_bytes(b"user-customized preview shortcut")
            preview_before = {path: path.read_bytes() for path in preview_paths}
            preview_document = preview_manifest.parent / "saved work.ods"
            preview_document.write_bytes(b"preview document must survive")
            candidate = Path(directory) / "candidate.deb"
            candidate.write_bytes(b"local candidate")
            run = subprocess.run
            output = subprocess.check_output

            def commands(args, **kwargs):
                if args[0] == "dpkg-deb":
                    root = Path(args[-1])
                    for relative, content in (
                        ("usr/share/norvi-office/experimental/desktop/launch.py", "# runtime"),
                        ("usr/lib/x86_64-linux-gnu/norvi-office/libnorvi-office-header.so", "native module"),
                        ("usr/share/norvi-office/experimental/wayland-glass/extension/metadata.json", '{"uuid":"preview"}'),
                        ("usr/share/norvi-office/experimental/wayland-glass/extension/extension.js", "// compositor"),
                        ("usr/share/norvi-office/experimental/motion/metadata.json", '{"uuid":"norvi-office-motion@norvi.local"}'),
                        ("usr/share/norvi-office/experimental/motion/extension.js", "// motion"),
                        ("usr/share/fontconfig/conf.avail/30-norvi-office-fonts.conf", "<fontconfig/>"),
                        ("usr/share/norvi-office/startup/assets/office.png", "suite icon"),
                        ("usr/share/norvi-office/startup/assets/apps/calc.png", "calc icon"),
                        ("usr/share/norvi-office/startup/assets/apps/writer.png", "writer icon"),
                        # Calc has every theme size; Writer lacks one, so it keeps its file.
                        *((f"usr/share/norvi-office/startup/assets/apps/hicolor/{size}x{size}/apps/norvi-office-calc.png",
                           f"calc {size}") for size in installer.THEME_SIZES if size != 512),
                        *((f"usr/share/norvi-office/startup/assets/apps/hicolor/{size}x{size}/apps/norvi-office-writer.png",
                           f"writer {size}") for size in installer.THEME_SIZES if size not in (512, 22)),
                    ):
                        path = root / relative
                        path.parent.mkdir(parents=True, exist_ok=True)
                        path.write_text(content)
                    return subprocess.CompletedProcess(args, 0)
                if fail == "preview-edit" and args[:2] == ["gio", "set"] and args[2] == str(desktop / "Office.desktop"):
                    changed = desktop / "Office Preview - calc.desktop"
                    changed.write_bytes(b"user edit during installation")
                    preview_before[changed] = changed.read_bytes()
                if args[0] == "gtk-update-icon-cache":
                    icon_refreshes.append(args[-1])
                if args[-1] == "--prepare":
                    prepared.append(Path(args[1]).name)
                    return subprocess.CompletedProcess(args, 1)  # a failed refresh never fails the install
                if args[0] in ("gio", "gsettings", "gnome-extensions", "libreoffice", "update-desktop-database", "gtk-update-icon-cache") or (args[0] == "desktop-file-validate" and not shutil.which(args[0])):
                    return subprocess.CompletedProcess(args, 0)
                return run(args, **kwargs)

            def outputs(args, **kwargs):
                return str(desktop) + "\n" if args[0] == "xdg-user-dir" else output(args, **kwargs)

            activation_calls = []
            icon_refreshes = []
            prepared = []
            theme = data / "icons/hicolor"
            theme.mkdir(parents=True)
            (theme / "icon-theme.cache").write_bytes(b"existing user icon cache")

            def activation(add, uuid=installer.UUID):
                if uuid != installer.UUID:
                    return  # the motion extension is enabled separately
                activation_calls.append(add)
                if fail is True and len(activation_calls) == 1:
                    raise ValueError("activation failed")

            motion_calls = []

            def activate(add, uuid=installer.UUID):
                if uuid == installer.MOTION_UUID:
                    motion_calls.append(add)
                    return None
                return activation(add)

            with patch.object(installer, "locations", return_value=(home, data, state)), \
                    patch.dict(installer.os.environ, {"XDG_CONFIG_HOME": str(home / ".config")}), \
                    patch.object(installer.subprocess, "run", side_effect=commands), \
                    patch.object(installer.subprocess, "check_output", side_effect=outputs), \
                    patch.object(installer, "enabled", return_value=[]), \
                    patch.object(installer, "activation", side_effect=activate):
                if fail:
                    with self.assertRaises(ValueError):
                        installer.install(candidate, desktop_shortcuts)
                else:
                    installer.install(candidate, desktop_shortcuts)
                    self.assertEqual(activation_calls, [False], "Enrollment reactivated a cached native compositor")
                    # Motion is installed and enabled for the next login; font names resolve for this user.
                    motion_dir = data / "gnome-shell/extensions/norvi-office-motion@norvi.local"
                    self.assertEqual((motion_dir / "extension.js").read_text(), "// motion")
                    self.assertEqual(motion_calls, [True])
                    self.assertEqual(prepared, ["launch.py"], "The first start after an update refreshes the profile")
                    fonts_conf = home / ".config/fontconfig/conf.d/30-norvi-office-fonts.conf"
                    self.assertEqual(fonts_conf.read_text(), "<fontconfig/>")
                    installed = target.read_text()
                    self.assertIn("Name=Office Calc", installed)
                    self.assertIn("--desktop --app calc %U", installed)
                    # The loading prompt is the feedback; a startup sequence nothing activates spins for 15 s.
                    for entry in [*target.parent.glob("libreoffice-*.desktop"), *desktop.glob("Office*.desktop")]:
                        if "Preview" not in entry.name:
                            self.assertEqual(entry.read_text().count("StartupNotify=false\n"), 1, entry.name)
                            self.assertNotIn("StartupNotify=true", entry.read_text())
                    self.assertEqual(installed.index("StartupNotify=false") < installed.index("[Desktop Action"), True)
                    self.exercise_refresh(installer, state, target, installed, desktop_shortcuts)
                    assets = data / "norvi-office/desktop-runtime" / installer.sha(candidate)[:16] / "usr/share/norvi-office/startup/assets"
                    # Every theme size is installed, so the launcher names the themed icon.
                    self.assertIn("Icon=norvi-office-calc\n", installed)
                    for size in installer.THEME_SIZES:
                        icon = theme / f"{size}x{size}/apps/norvi-office-calc.png"
                        self.assertEqual(icon.read_text(), "calc icon" if size == 512 else f"calc {size}")
                    self.assertEqual(icon_refreshes, [str(theme)])
                    # A module missing a size keeps its file, and one without an icon keeps the suite icon.
                    self.assertIn(f"Icon={assets / 'apps/writer.png'}\n", (target.parent / "libreoffice-writer.desktop").read_text())
                    self.assertFalse(list(theme.rglob("norvi-office-writer.png")))
                    self.assertIn(f"Icon={assets / 'office.png'}\n", (target.parent / "libreoffice-base.desktop").read_text())
                    self.assertEqual({path.name for path in desktop.glob("Office*.desktop") if "Preview" not in path.name},
                                     {"Office.desktop", "Office Calc.desktop", "Office Writer.desktop", "Office Impress.desktop",
                                      "Office Draw.desktop", "Office Base.desktop", "Office Math.desktop"} if desktop_shortcuts else set())
                    self.assertFalse((desktop / "Office Preview - calc.desktop").exists())
                    self.assertFalse((data / "applications/norvi-office-preview-calc.desktop").exists())
                    self.assertFalse((data / "applications/norvi-office-preview-writer.desktop").exists())
                    self.assertEqual(edited_preview.read_bytes(), b"user-customized preview shortcut")
                    self.assertTrue((home / ".local/bin/norvi-office-preview").exists())
                    # A newly created launcher at a retired path is user work.
                    retired = desktop / "Office Preview - calc.desktop"
                    retired.write_bytes(b"new shortcut since migration")
                    with self.assertRaises(ValueError):
                        installer.uninstall()
                    self.assertEqual(retired.read_bytes(), b"new shortcut since migration")
                    self.assertIn("Name=Office Calc", target.read_text())
                    retired.unlink()
                    target.write_text(installed + "# user edit\n")
                    with self.assertRaises(ValueError):
                        installer.uninstall()
                    self.assertTrue(state.exists())
                    target.write_text(installed)
                    installer.uninstall()
                    self.assertFalse(list(theme.rglob("norvi-office-*.png")), "Uninstall removes the themed icons")
                    self.assertFalse(motion_dir.exists(), "Uninstall removes the motion extension")
                    self.assertFalse(fonts_conf.exists(), "Uninstall removes the font substitution file")
                    self.assertEqual(motion_calls[-1], False)
                    self.assertEqual(icon_refreshes, [str(theme), str(theme)])
                    # Re-enrollment can reuse an unchanged retained runtime.
                    installer.install(candidate, desktop_shortcuts)
                    installer.uninstall()
            self.assertEqual(original.read_bytes(), b"original profile must remain untouched")
            self.assertEqual(saved.read_bytes(), b"saved work")
            self.assertEqual(target.read_text(), text)
            self.assertEqual({path: path.read_bytes() for path in original_entries}, original_entries)
            self.assertEqual(wrapper.read_bytes(), b"previous startup launcher")
            self.assertFalse(state.exists())
            self.assertEqual({path: path.read_bytes() for path in preview_paths}, preview_before)
            self.assertEqual(preview_document.read_bytes(), b"preview document must survive")
            self.assertEqual(json.loads(preview_manifest.read_text())["files"], preview_records)

    def test_an_upgrade_keeps_the_motion_choice(self):
        spec = importlib.util.spec_from_file_location("motion_choice", ROOT / "norvi-office/experiments/desktop/integrate.py")
        installer = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(installer)
        lists = {"enabled-extensions": ["other@x", installer.MOTION_UUID], "disabled-extensions": ["off@x"]}

        def run(args, **_kwargs):
            if args[0] == "gsettings":
                lists[args[3]] = ast.literal_eval(args[4])
            elif args[:2] == ["gnome-extensions", "disable"]:
                lists["enabled-extensions"] = [item for item in lists["enabled-extensions"] if item != args[2]]
                lists["disabled-extensions"].append(args[2])
        for off in (False, True):
            if off:
                run(["gnome-extensions", "disable", installer.MOTION_UUID])
            with tempfile.TemporaryDirectory() as directory, \
                    patch.object(installer, "enabled", side_effect=lambda key="enabled-extensions": list(lists[key])), \
                    patch.object(installer.subprocess, "run", side_effect=run), \
                    patch.object(installer, "locations", return_value=(None, Path(directory), Path(directory, "state"))):
                Path(directory, "state").mkdir()
                Path(directory, "state/manifest.json").write_text('{"files": []}')
                installer.uninstall()
                installer.activation(True, installer.MOTION_UUID)  # the next version's install
                self.assertEqual(installer.switched_off(installer.MOTION_UUID), off)
        self.assertIn("off@x", lists["disabled-extensions"])

    def exercise_refresh(self, installer, state, target, installed, desktop_shortcuts):
        """An integration installed before this change is updated in place and still uninstalls."""
        manifest_path = state / "manifest.json"
        writer = target.parent / "libreoffice-writer.desktop"
        writer_text = writer.read_text()
        manifest = json.loads(manifest_path.read_text())
        # Rewrite every managed entry as the previous version wrote it.
        for record in manifest["files"]:
            path = Path(record["path"])
            if path.suffix == ".desktop" and not record.get("removed"):
                path.write_text(path.read_text().replace("StartupNotify=false", "StartupNotify=true"))
                record["sha256"] = installer.sha(path)
        # The user has edited one launcher since: it is preserved.
        writer.write_text(writer.read_text() + "# user edit\n")
        manifest_path.write_text(json.dumps(manifest))
        edited = writer.read_text()
        with patch.object(installer, "locations", return_value=(target.parents[2], target.parents[1], state)), \
                patch.object(installer.subprocess, "run", return_value=subprocess.CompletedProcess([], 0)) as run:
            installer.refresh_entries()
        self.assertEqual(writer.read_text(), edited)
        self.assertIn("StartupNotify=true", edited)
        self.assertEqual(target.read_text(), installed)
        self.assertTrue(any(call.args[0][0] == "update-desktop-database" for call in run.call_args_list))
        updated = json.loads(manifest_path.read_text())["files"]
        self.assertTrue(all(installer.sha(Path(r["path"])) == r["sha256"] for r in updated
                            if Path(r["path"]).suffix == ".desktop" and not r.get("removed") and Path(r["path"]) != writer))
        # A second refresh has nothing left to change.
        with patch.object(installer, "locations", return_value=(target.parents[2], target.parents[1], state)), \
                patch.object(installer.subprocess, "run", return_value=subprocess.CompletedProcess([], 0)) as run:
            installer.refresh_entries()
        self.assertFalse(any(call.args[0][0] == "update-desktop-database" for call in run.call_args_list))
        writer.write_text(writer_text)
        for record in updated:
            if Path(record["path"]) == writer:
                record["sha256"] = installer.sha(writer)
        manifest_path.write_text(json.dumps({**json.loads(manifest_path.read_text()), "files": updated}))

    def test_quiet_startup_only_touches_the_main_group(self):
        installer = load("native_quiet_test", ROOT / "norvi-office/experiments/desktop/integrate.py")
        source = ("[Desktop Entry]\nName=A\nStartupNotify=true\nExec=x %U\nIcon=i\n"
                  "[Desktop Action N]\nName=N\nExec=x\nStartupNotify=true\n")
        out = installer.quiet_startup(source.rstrip("\n"))
        self.assertEqual(out, "[Desktop Entry]\nName=A\nExec=x %U\nStartupNotify=false\nIcon=i\n"
                              "[Desktop Action N]\nName=N\nExec=x\nStartupNotify=true\n")
        self.assertEqual(installer.quiet_startup(out), out)
        self.assertEqual((ROOT / "packaging/norvi-office.desktop").read_text().count("StartupNotify=false"), 1)

    def test_preview_migration_preserves_unmanaged_paths_symlinks_and_unknown_manifests(self):
        installer = load("native_preview_migration_test", ROOT / "norvi-office/experiments/desktop/integrate.py")
        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory)
            data, desktop = home / "share", home / "Desktop"
            desktop.mkdir()
            manifest = data / "norvi-office/visual-preview/shortcuts.json"
            manifest.parent.mkdir(parents=True)
            foreign = desktop / "Office Preview - calc.desktop"
            foreign.write_bytes(b"foreign launcher")
            self.assertEqual(installer.preview_shortcuts(home, data, desktop), [])
            manifest.write_text(json.dumps({"files": [{"path": str(foreign), "sha256": installer.sha(foreign)}]}))
            self.assertEqual(installer.preview_shortcuts(home, data, desktop), [])
            shared = [home / ".local/bin/norvi-office-preview", home / ".local/bin/norvi-office-preview-remove",
                      *(data / "applications" / f"norvi-office-preview-{app}.desktop" for app in ("calc", "writer"))]
            for path in shared:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(b"managed preview")
            records = [{"path": str(path), "sha256": installer.sha(path)} for path in shared]
            manifest.write_text(json.dumps({"files": records}))
            self.assertEqual(set(installer.preview_shortcuts(home, data, desktop)), set(shared[-2:]))
            # A desktop copy is unowned by the older four-file manifest.
            self.assertNotIn(foreign, installer.preview_shortcuts(home, data, desktop))
            altered = shared[-1]
            altered.unlink()
            altered.symlink_to(shared[-2])
            self.assertEqual(installer.preview_shortcuts(home, data, desktop), [shared[-2]])
            records.append(records[-1])
            manifest.write_text(json.dumps({"files": records}))
            self.assertEqual(installer.preview_shortcuts(home, data, desktop), [])
            self.assertEqual(foreign.read_bytes(), b"foreign launcher")
