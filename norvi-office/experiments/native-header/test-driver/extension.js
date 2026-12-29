import Clutter from 'gi://Clutter';
import Gio from 'gi://Gio';
import GLib from 'gi://GLib';
import Shell from 'gi://Shell';
import St from 'gi://St';
import {Extension} from 'resource:///org/gnome/shell/extensions/extension.js';
import * as Main from 'resource:///org/gnome/shell/ui/main.js';

const API = `<node><interface name="dev.norvi.OfficeTest">
  <method name="Windows"><arg type="s" direction="out"/></method>
  <method name="Screen"><arg type="s" direction="out"/></method>
  <method name="Place"/>
  <method name="DismissOverview"/>
  <method name="Click"><arg type="i" direction="in"/><arg type="i" direction="in"/></method>
  <method name="Escape"/>
  <method name="ToMonitor"><arg type="i" direction="in"/></method>
  <method name="Resize"><arg type="i" direction="in"/><arg type="i" direction="in"/></method>
  <method name="WindowState"><arg type="s" direction="in"/></method>
  <method name="Key"><arg type="s" direction="in"/></method>
  <method name="Drag"><arg type="i" direction="in"/><arg type="i" direction="in"/>
    <arg type="i" direction="in"/><arg type="i" direction="in"/></method>
  <method name="Backdrop"><arg type="b" direction="in"/></method>
  <method name="Capture"><arg type="s" direction="in"/></method>
  <method name="Wheel"><arg type="i" direction="in"/><arg type="i" direction="in"/>
    <arg type="s" direction="in"/><arg type="i" direction="in"/><arg type="i" direction="in"/></method>
  <method name="Touchpad"><arg type="i" direction="in"/><arg type="i" direction="in"/>
    <arg type="d" direction="in"/><arg type="i" direction="in"/><arg type="i" direction="in"/></method>
  <method name="Move"><arg type="i" direction="in"/><arg type="i" direction="in"/></method>
  <method name="TraceStart"/>
  <method name="TraceStop"><arg type="s" direction="out"/></method>
</interface></node>`;
Gio._promisify(Shell.Screenshot.prototype, 'screenshot');

export default class Driver extends Extension {
    enable() {
        this.directory = GLib.getenv('NORVI_OFFICE_TEST_DIR');
        if (!this.directory)
            throw new Error('Start the private capture harness to enable this driver.');
        const seat = Clutter.get_default_backend().get_default_seat();
        this.pointer = seat.create_virtual_device(Clutter.InputDeviceType.POINTER_DEVICE);
        this.keyboard = seat.create_virtual_device(Clutter.InputDeviceType.KEYBOARD_DEVICE);
        this.plate = new St.Widget({width: 1440, height: 900, reactive: false});
        Main.layoutManager._backgroundGroup.add_child(this.plate);
        this.Backdrop(GLib.getenv('NORVI_OFFICE_INTERACTIVE_PREVIEW') !== '1');
        this.exported = Gio.DBusExportedObject.wrapJSObject(API, this);
        this.exported.export(Gio.DBus.session, '/dev/norvi/OfficeTest');
    }

    Windows() {
        return JSON.stringify(global.get_window_actors().map(actor => {
            const w = actor.meta_window;
            const f = w.get_frame_rect();
            const b = w.get_buffer_rect();
            return {app: w.get_wm_class(), opacity: actor.opacity, title: w.get_title(), type: w.get_window_type(),
                parent: w.get_transient_for()?.get_wm_class() ?? null, focus: w.has_focus(),
                frame: [f.x, f.y, f.width, f.height], buffer: [b.x, b.y, b.width, b.height]};
        }));
    }

    // Per-frame record of every non-main window's opacity and offset, for
    // measuring compositor-side motion without depending on screenshot speed.
    TraceStart() {
        this.trace = [];
        const origin = GLib.get_monotonic_time();
        this.traceId = global.stage.connect('after-paint', () => {
            const row = [];
            for (const actor of global.get_window_actors()) {
                const type = actor.meta_window.get_window_type();
                // Popups, and dialogs (a window of the normal type that is transient for another).
                if (type !== 0 || actor.meta_window.get_transient_for())
                    row.push([type, actor.opacity, Math.round(actor.translation_y * 10) / 10,
                        actor.meta_window.get_wm_class() ?? '', actor.mapped ? 1 : 0, actor.visible ? 1 : 0,
                        Math.round(actor.scale_x * 100) / 100]);
            }
            // Anything else in the window group: the motion extension's fading copy of a closed popup.
            for (const child of global.window_group.get_children()) {
                if (!child.meta_window)
                    row.push([99, child.opacity, 0, 'copy', child.mapped ? 1 : 0, child.visible ? 1 : 0, 1]);
            }
            this.trace.push([Math.round((GLib.get_monotonic_time() - origin) / 1000), row]);
        });
        global.stage.queue_redraw();
    }

    TraceStop() {
        if (this.traceId)
            global.stage.disconnect(this.traceId);
        this.traceId = 0;
        return JSON.stringify(this.trace ?? []);
    }

    Screen() {
        return JSON.stringify({size: [global.stage.width, global.stage.height],
            scale: global.display.get_monitor_scale(0)});
    }

    DismissOverview() {
        Main.overview.hide();
    }

    Place() {
        this.DismissOverview();
        const window = global.get_window_actors().find(actor =>
            actor.meta_window.get_wm_class()?.startsWith('libreoffice-')).meta_window;
        window.activate(global.get_current_time());
        window.unmaximize();
        window.move_resize_frame(true, 68, 68, 1300, 735);
        this.pointer.notify_absolute_motion(GLib.get_monotonic_time(), 1420, 865);
    }

    officeWindow() {
        return global.get_window_actors().find(actor =>
            actor.meta_window.get_window_type() === 0 &&
            actor.meta_window.get_wm_class()?.startsWith('libreoffice-')).meta_window;
    }

    // The office window on another monitor, as dragging it there leaves it.
    ToMonitor(index) {
        this.officeWindow().move_to_monitor(index);
    }

    Resize(width, height) {
        // Up to a 4K monitor, for resize measurements at desktop sizes.
        if (width < 700 || width > 3840 || height < 450 || height > 2160)
            throw new Error('Invalid fixture size');
        this.officeWindow().move_resize_frame(true, 68, 68, width, height);
    }

    WindowState(state) {
        const window = this.officeWindow();
        if (state === 'maximized')
            window.maximize();
        else if (state === 'restored')
            window.unmaximize();
        else if (state === 'fullscreen')
            window.make_fullscreen();
        else if (state === 'normal')
            window.unmake_fullscreen();
        else
            throw new Error('Invalid fixture window state');
    }

    Click(x, y) {
        const now = GLib.get_monotonic_time();
        this.pointer.notify_absolute_motion(now, x, y);
        GLib.timeout_add(GLib.PRIORITY_DEFAULT, 75, () => {
            const time = GLib.get_monotonic_time();
            this.pointer.notify_button(time, 1, Clutter.ButtonState.PRESSED);
            this.pointer.notify_button(time + 1, 1, Clutter.ButtonState.RELEASED);
            return GLib.SOURCE_REMOVE;
        });
    }

    // Wheel clicks as a real mouse sends them: discrete notches at a point, a
    // fixed interval apart. Direction is up, down, left or right.
    Wheel(x, y, direction, count, interval) {
        const directions = {up: Clutter.ScrollDirection.UP, down: Clutter.ScrollDirection.DOWN,
            left: Clutter.ScrollDirection.LEFT, right: Clutter.ScrollDirection.RIGHT};
        if (!directions[direction] && directions[direction] !== 0)
            throw new Error('Invalid wheel direction');
        this.pointer.notify_absolute_motion(GLib.get_monotonic_time(), x, y);
        let sent = 0;
        GLib.timeout_add(GLib.PRIORITY_DEFAULT, interval, () => {
            this.pointer.notify_discrete_scroll(GLib.get_monotonic_time(), directions[direction],
                Clutter.ScrollSource.WHEEL, Clutter.ScrollFinishFlags?.NONE ?? 0);
            return ++sent < count ? GLib.SOURCE_CONTINUE : GLib.SOURCE_REMOVE;
        });
    }

    // Two-finger touchpad motion: continuous deltas in pixels, no discrete clicks.
    Touchpad(x, y, dy, count, interval) {
        this.pointer.notify_absolute_motion(GLib.get_monotonic_time(), x, y);
        let sent = 0;
        GLib.timeout_add(GLib.PRIORITY_DEFAULT, interval, () => {
            sent++;
            this.pointer.notify_scroll_continuous(GLib.get_monotonic_time(), 0, dy,
                Clutter.ScrollSource.FINGER, sent === count ? Clutter.ScrollFinishFlags.VERTICAL : Clutter.ScrollFinishFlags.NONE);
            return sent < count ? GLib.SOURCE_CONTINUE : GLib.SOURCE_REMOVE;
        });
    }

    Move(x, y) {
        this.pointer.notify_absolute_motion(GLib.get_monotonic_time(), x, y);
    }

    Escape() {
        const now = GLib.get_monotonic_time();
        this.keyboard.notify_keyval(now, Clutter.KEY_Escape, Clutter.KeyState.PRESSED);
        this.keyboard.notify_keyval(now, Clutter.KEY_Escape, Clutter.KeyState.RELEASED);
    }

    Key(name) {
        const key = {Return: Clutter.KEY_Return, Tab: Clutter.KEY_Tab,
            F10: Clutter.KEY_F10, F6: Clutter.KEY_F6,
            Down: Clutter.KEY_Down, Right: Clutter.KEY_Right, Escape: Clutter.KEY_Escape}[name] ??
            // One printable ASCII character: its key value is its code.
            (/^[ -~]$/.test(name) ? name.charCodeAt(0) : null);
        if (!key)
            throw new Error('Unsupported fixture key');
        const now = GLib.get_monotonic_time();
        this.keyboard.notify_keyval(now, key, Clutter.KeyState.PRESSED);
        this.keyboard.notify_keyval(now + 1, key, Clutter.KeyState.RELEASED);
    }

    Drag(x, y, toX, toY) {
        const now = GLib.get_monotonic_time();
        this.pointer.notify_absolute_motion(now, x, y);
        GLib.timeout_add(GLib.PRIORITY_DEFAULT, 80, () => {
            this.pointer.notify_button(GLib.get_monotonic_time(), 1, Clutter.ButtonState.PRESSED);
            let step = 0;
            GLib.timeout_add(GLib.PRIORITY_DEFAULT, 45, () => {
                step++;
                this.pointer.notify_absolute_motion(GLib.get_monotonic_time(),
                    x + (toX - x) * step / 6, y + (toY - y) * step / 6);
                if (step < 6)
                    return GLib.SOURCE_CONTINUE;
                this.pointer.notify_button(GLib.get_monotonic_time(), 1, Clutter.ButtonState.RELEASED);
                return GLib.SOURCE_REMOVE;
            });
            return GLib.SOURCE_REMOVE;
        });
    }

    Backdrop(pattern) {
        this.plate.visible = pattern || GLib.getenv('NORVI_OFFICE_INTERACTIVE_PREVIEW') !== '1';
        this.plate.set_style('background-color: #272727;');
        this.plate.destroy_all_children();
        if (pattern) {
            const band = new St.Widget({x: 490, y: 0, width: 420, height: 900,
                style: 'background-color: #7460d4;'});
            const label = new St.Label({x: 520, y: 100, text: 'NORVI GLASS',
                style: 'font-size: 38px; color: white; font-weight: bold;'});
            this.plate.add_child(band);
            this.plate.add_child(label);
        }
    }

    async CaptureAsync([name], invocation) {
        try {
            if (!/^[a-z-]+\.png$/.test(name))
                throw new Error('Invalid capture filename');
            const file = Gio.File.new_for_path(GLib.build_filenamev([this.directory, name]));
            const stream = file.replace(null, false, Gio.FileCreateFlags.NONE, null);
            await new Shell.Screenshot().screenshot(false, stream);
            stream.close(null);
            invocation.return_value(null);
        } catch (error) {
            invocation.return_dbus_error('dev.norvi.OfficeTest.Error', error.message);
        }
    }

    disable() {
        this.exported.unexport();
        this.plate.destroy();
        this.pointer = null;
        this.keyboard = null;
    }
}
