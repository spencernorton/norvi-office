"""Norvi Design Pack: startup job.

LibreOffice reads colour themes from `<profile>/user/themes` and extra fonts
from `<profile>/user/fonts` only, and keeps table autoformats in
`<profile>/user/config/autotbl.fmt`. An extension cannot register any of them
declaratively, so this job copies the files that ship inside the extension
into the profile and adds the autoformats. It is idempotent, silent, and
never touches anything outside the profile LibreOffice is running with.

Registered as the UNO service `dev.norvi.design.InstallJob` (Jobs.xcu).
"""
from hashlib import sha256
import os
import shutil
import sys

import uno
import unohelper
from com.sun.star.task import XJob

EXTENSION_ID = "dev.norvi.OfficeDesignPack"
IMPLEMENTATION = "dev.norvi.design.InstallJob"


def extension_dir(ctx):
    """This file's folder: the standalone extension, or its folder inside Norvi Office's profile package."""
    here = globals().get("__file__")
    if here:
        return os.path.dirname(os.path.abspath(here))
    provider = ctx.getValueByName("/singletons/com.sun.star.deployment.PackageInformationProvider")
    return uno.fileUrlToSystemPath(provider.getPackageLocation(EXTENSION_ID))


def profile_user_dir(ctx):
    subst = ctx.ServiceManager.createInstanceWithContext(
        "com.sun.star.util.PathSubstitution", ctx)
    return uno.fileUrlToSystemPath(subst.substituteVariables("$(user)", True))


def copy_changed(source_dir, target_dir, suffixes):
    """Copy files whose name ends with one of `suffixes` when they differ.
    Returns the list of file names written."""
    written = []
    if not os.path.isdir(source_dir):
        return written
    os.makedirs(target_dir, exist_ok=True)
    for name in sorted(os.listdir(source_dir)):
        if not name.lower().endswith(suffixes):
            continue
        source = os.path.join(source_dir, name)
        target = os.path.join(target_dir, name)
        if os.path.exists(target) and os.path.getsize(target) == os.path.getsize(source):
            continue
        shutil.copyfile(source, target)
        written.append(name)
    return written


def install(ctx, install_autoformats=True):
    """Install themes, fonts and table autoformats into the running profile."""
    ext = extension_dir(ctx)
    user = profile_user_dir(ctx)
    done = {"themes": copy_changed(os.path.join(ext, "themes"), os.path.join(user, "themes"), (".theme",)),
            "fonts": copy_changed(os.path.join(ext, "fonts"), os.path.join(user, "fonts"),
                                  (".ttf", ".otf", ".ttc"))}
    if install_autoformats:
        # Asking Calc which styles it has loads Calc, and adding one opens a hidden spreadsheet: together
        # 0.4 s of every start. The stamp names the version whose styles this profile already received.
        with open(os.path.join(ext, "table_styles.py"), "rb") as source:
            version = sha256(source.read()).hexdigest()
        stamp = os.path.join(user, "config", "norvi-table-styles")
        try:
            with open(stamp) as kept:
                current = kept.read() == version and os.path.exists(os.path.join(user, "config", "autotbl.fmt"))
        except OSError:
            current = False
        if not current:
            sys.path.insert(0, ext)
            try:
                import table_styles
                done["autoformats"] = table_styles.install_calc_autoformats(ctx)
            finally:
                sys.path.remove(ext)
            with open(stamp, "w") as kept:
                kept.write(version)
    return done


class InstallJob(unohelper.Base, XJob):
    def __init__(self, ctx):
        self.ctx = ctx

    def execute(self, arguments):
        try:
            install(self.ctx)
        except Exception:  # a design pack must never break the start of the office
            pass
        return uno.Any("[]com.sun.star.beans.NamedValue", ())


g_ImplementationHelper = unohelper.ImplementationHelper()
g_ImplementationHelper.addImplementation(InstallJob, IMPLEMENTATION, (IMPLEMENTATION,))
