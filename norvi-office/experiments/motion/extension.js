import Clutter from 'gi://Clutter';
import {Extension} from 'resource:///org/gnome/shell/extensions/extension.js';
import * as Main from 'resource:///org/gnome/shell/ui/main.js';
import {CLOSE_DURATION, isOfficePopup, openMotion, opensBelow} from './motionPolicy.js';

// Motion only. The shell animates NORMAL and DIALOG maps and nothing else, so
// LibreOffice's popups appear in a single frame. This adds a fade and a short
// settle on open and a fade on close. It reads no document, moves no window and
// never delays input: the popup is already mapped and receiving events while it
// fades. Durations pass through Clutter's easing, which honours the desktop's
// enable-animations setting and GNOME_SHELL_SLOWDOWN_FACTOR.
export default class OfficeMotion extends Extension {
    enable() {
        this.tracked = new Map();
        this.ghosts = new Set();
        this.mapId = global.window_manager.connect('map', (_wm, actor) => this.opened(actor));
        // Windows that were already open when the extension turned on.
        for (const actor of global.get_window_actors())
            if (this.qualifies(actor.meta_window))
                this.watch(actor);
    }

    qualifies(window) {
        return isOfficePopup(window.get_window_type(), window.get_wm_class(),
            window.get_transient_for()?.get_wm_class());
    }

    opened(actor) {
        const window = actor.meta_window;
        if (!window || !this.qualifies(window) || Main.overview.visible || !actor.get_texture())
            return;
        this.watch(actor);
        const [, pointerY] = global.get_pointer();
        const frame = window.get_frame_rect();
        const motion = openMotion(window.get_window_type(),
            opensBelow(frame.y, frame.height, pointerY));
        actor.remove_all_transitions();
        actor.opacity = 0;
        actor.translation_y = motion.offset;
        actor.ease({
            opacity: 255,
            translation_y: 0,
            duration: motion.duration,
            mode: Clutter.AnimationMode.EASE_OUT_CUBIC,
        });
    }

    watch(actor) {
        if (this.tracked.has(actor))
            return;
        const window = actor.meta_window;
        // "unmanaging" fires while the surface is still readable. By the time
        // the shell sees the destroy it has already released the actor.
        const id = window.connect('unmanaging', () => this.closing(actor));
        this.tracked.set(actor, {window, id});
        actor.connect('destroy', () => this.tracked.delete(actor));
    }

    closing(actor) {
        const entry = this.tracked.get(actor);
        if (!entry)
            return;
        entry.window.disconnect(entry.id);
        this.tracked.delete(actor);
        if (Main.overview.visible || !actor.mapped || actor.opacity < 8)
            return;
        const content = actor.paint_to_content(null);
        if (!content)
            return;
        const ghost = new Clutter.Actor({
            x: actor.x, y: actor.y + actor.translation_y,
            width: actor.width, height: actor.height,
            content, reactive: false,
            opacity: actor.opacity,
        });
        global.window_group.add_child(ghost);
        this.ghosts.add(ghost);
        ghost.ease({
            opacity: 0,
            duration: CLOSE_DURATION,
            mode: Clutter.AnimationMode.EASE_OUT_QUAD,
            onStopped: () => {
                this.ghosts.delete(ghost);
                ghost.destroy();
            },
        });
    }

    disable() {
        global.window_manager.disconnect(this.mapId);
        for (const [actor, {window, id}] of this.tracked) {
            window.disconnect(id);
            actor.remove_all_transitions();
            actor.opacity = 255;
            actor.translation_y = 0;
        }
        this.tracked.clear();
        for (const ghost of this.ghosts)
            ghost.destroy();
        this.ghosts.clear();
    }
}
