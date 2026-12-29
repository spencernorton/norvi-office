/* Launch-scoped GTK3 header for the isolated Norvi Office preview.
 * Public GTK APIs only; no LibreOffice binary or system files are patched. */
#include <gtk/gtk.h>
#include <gmodule.h>
#include <gdk/gdkwayland.h>
#include <string.h>
#include <unistd.h>
#include "glass_pixels.h"
#include "smooth_scroll.h"

#undef G_LOG_DOMAIN
#define G_LOG_DOMAIN "norvi-office"

typedef struct {
    gint refs;
    GtkWidget *window, *bar, *menu, *buttons[5];
    GDBusConnection *bus;
    GCancellable *cancel;
    GMenuModel *model;
    GActionGroup *actions;
    guint timer;
    GtkWidget *body;
    guint reveal_quiet, reveal_limit, reveal_tick;
    gint64 mapped_at, drawn_at, reveal_at;
    gdouble cover;
    gboolean painted, destroyed, describing, activating;
    gchar *identity, *menu_signature;
    gchar *reported_title;
    gint geometry[5];
    gint64 reported_at;
    gboolean geometry_ack, reporting;
    GdkFrameClock *clock;
    gulong frame_handler;
    gint64 complete_frame, receipt_at;
    guint64 draws, glass_frames, glass_results[GLASS_RESULT_COUNT];
    gint64 glass_time, glass_max_time;
    GlassPaint glass_paint;
    const char *glass_mode;
} Header;

static const char *commands[] = {"open", "save", "undo", "redo", "settings"};
static const char *labels[] = {"Open", "Save", "Undo", "Redo", "Settings"};
static const char *icons[] = {"document-open-symbolic", "document-save-symbolic",
    "edit-undo-symbolic", "edit-redo-symbolic", "emblem-system-symbolic"};
static const char *study_paths[] = {
    "M2 7V4h7l3 3h10v3M2 7h20l-3 12H2Z",
    "M4 3h13l4 4v14H3V3h1m3 0v7h10V3M7 21v-7h10v7",
    "m8 4-5 5 5 5M3 9h11a6 6 0 0 1 0 12",
    "m16 4 5 5-5 5m5-5H10a6 6 0 0 0 0 12",
    "M12 5.5a6.5 6.5 0 1 0 0 13 6.5 6.5 0 0 0 0-13Zm0 4a2.5 2.5 0 1 0 0 5 2.5 2.5 0 0 0 0-5Z"
    "M12 5.5v-3m0 16v3M5.5 12h-3m16 0h3M7.4 7.4 5.3 5.3m11.3 11.3 2.1 2.1M7.4 16.6l-2.1 2.1M16.6 7.4l2.1-2.1",
    "M4 7h16M4 12h16M4 17h16",
};

/* Drawn at the scale the window opens with, so the lines stay sharp on a dense display. */
static GtkWidget *study_icon(guint index, gint scale) {
    gchar *svg = g_strdup_printf(
        "<svg xmlns='http://www.w3.org/2000/svg' width='%d' height='%d' viewBox='0 0 24 24'>"
        "<path d='%s' fill='none' stroke='#f2eff8' stroke-width='1.55' "
        "stroke-linecap='round' stroke-linejoin='round'/></svg>", 17 * scale, 17 * scale, study_paths[index]);
    GdkPixbufLoader *loader = gdk_pixbuf_loader_new();
    gboolean written = gdk_pixbuf_loader_write(loader, (const guchar *)svg, strlen(svg), NULL);
    gboolean closed = gdk_pixbuf_loader_close(loader, NULL);
    GdkPixbuf *pixbuf = written && closed ? gdk_pixbuf_loader_get_pixbuf(loader) : NULL;
    cairo_surface_t *surface = pixbuf ? gdk_cairo_surface_create_from_pixbuf(pixbuf, scale, NULL) : NULL;
    GtkWidget *image = surface ? gtk_image_new_from_surface(surface) : NULL;
    if (surface)
        cairo_surface_destroy(surface);
    g_object_unref(loader);
    g_free(svg);
    return image;
}

/* This titlebar owns a downward GtkMenu button. Programmatic/accessible clicks
 * can arrive after unmapping, without the pointer grab that normally dismisses
 * a GtkMenu. Keep that behavior local to our subclass, using public GTK APIs. */
typedef struct { GtkMenuButton parent; gboolean closed, dismissing; } NorviHeaderMenuButton;
typedef struct { GtkMenuButtonClass parent; } NorviHeaderMenuButtonClass;
G_DEFINE_TYPE(NorviHeaderMenuButton, norvi_header_menu_button, GTK_TYPE_MENU_BUTTON)

static gboolean header_menu_anchor_live(NorviHeaderMenuButton *button) {
    GtkWidget *widget = GTK_WIDGET(button);
    if (button->closed || gtk_widget_in_destruction(widget) ||
            !gtk_widget_get_realized(widget) || !gtk_widget_get_mapped(widget))
        return FALSE;
    GtkWidget *top = gtk_widget_get_toplevel(widget);
    GdkWindow *surface = gtk_widget_get_window(widget);
    return GTK_IS_WINDOW(top) && !gtk_widget_in_destruction(top) &&
        gtk_widget_get_realized(top) && gtk_widget_get_mapped(top) &&
        surface && !gdk_window_is_destroyed(surface);
}

static void header_menu_popdown(NorviHeaderMenuButton *button) {
    if (button->dismissing)
        return;
    GtkMenu *borrowed = gtk_menu_button_get_popup(GTK_MENU_BUTTON(button));
    g_autoptr(GtkWidget) popup = borrowed ? g_object_ref(GTK_WIDGET(borrowed)) : NULL;
    if (popup && gtk_widget_get_visible(popup)) {
        button->dismissing = TRUE;
        gtk_menu_popdown(GTK_MENU(popup));
        button->dismissing = FALSE;
    }
}

static void header_menu_clicked(GtkButton *widget) {
    g_autoptr(GtkWidget) keep = g_object_ref(GTK_WIDGET(widget));
    NorviHeaderMenuButton *button = (NorviHeaderMenuButton *)widget;
    /* GTK deactivation itself calls clicked to clear an active toggle. */
    if (!gtk_toggle_button_get_active(GTK_TOGGLE_BUTTON(widget)) && !header_menu_anchor_live(button))
        return;
    GTK_BUTTON_CLASS(norvi_header_menu_button_parent_class)->clicked(widget);
}

static void header_menu_toggled(GtkToggleButton *widget) {
    g_autoptr(GtkWidget) keep = g_object_ref(GTK_WIDGET(widget));
    NorviHeaderMenuButton *button = (NorviHeaderMenuButton *)widget;
    if (!gtk_toggle_button_get_active(widget)) {
        header_menu_popdown(button);
        GTK_TOGGLE_BUTTON_CLASS(norvi_header_menu_button_parent_class)->toggled(widget);
        return;
    }
    if (!header_menu_anchor_live(button)) {
        gtk_toggle_button_set_active(widget, FALSE);
        return;
    }
    GtkMenu *borrowed = gtk_menu_button_get_popup(GTK_MENU_BUTTON(widget));
    if (!borrowed) {
        GTK_TOGGLE_BUTTON_CLASS(norvi_header_menu_button_parent_class)->toggled(widget);
        return;
    }
    g_autoptr(GtkWidget) popup = g_object_ref(GTK_WIDGET(borrowed));
    if (gtk_widget_get_visible(popup))
        return;
    /* Stock GtkMenuButton changes these properties after its toggled entry.
     * Their notifications can close the owner, so recheck before popup. */
    g_object_set(popup, "anchor-hints", GDK_ANCHOR_FLIP_Y | GDK_ANCHOR_SLIDE | GDK_ANCHOR_RESIZE,
        "menu-type-hint", GDK_WINDOW_TYPE_HINT_DROPDOWN_MENU, NULL);
    if (!header_menu_anchor_live(button) ||
            gtk_menu_button_get_popup(GTK_MENU_BUTTON(widget)) != GTK_MENU(popup)) {
        gtk_toggle_button_set_active(widget, FALSE);
        return;
    }
    GdkGravity anchor = GDK_GRAVITY_SOUTH_WEST, menu_anchor = GDK_GRAVITY_NORTH_WEST;
    if (gtk_widget_get_halign(popup) == GTK_ALIGN_END) {
        anchor = GDK_GRAVITY_SOUTH_EAST;
        menu_anchor = GDK_GRAVITY_NORTH_EAST;
    } else if (gtk_widget_get_halign(popup) == GTK_ALIGN_CENTER) {
        anchor = GDK_GRAVITY_SOUTH;
        menu_anchor = GDK_GRAVITY_NORTH;
    }
    GdkEvent *event = gtk_get_current_event();
    gtk_menu_popup_at_widget(GTK_MENU(popup), GTK_WIDGET(widget), anchor, menu_anchor, event);
    if (header_menu_anchor_live(button) && (!event || event->type == GDK_KEY_PRESS || event->type == GDK_KEY_RELEASE))
        gtk_menu_shell_select_first(GTK_MENU_SHELL(popup), FALSE);
    g_clear_pointer(&event, gdk_event_free);
}

static void header_menu_destroy(GtkWidget *widget) {
    ((NorviHeaderMenuButton *)widget)->closed = TRUE;
    header_menu_popdown((NorviHeaderMenuButton *)widget);
    GTK_WIDGET_CLASS(norvi_header_menu_button_parent_class)->destroy(widget);
}

static void norvi_header_menu_button_class_init(NorviHeaderMenuButtonClass *klass) {
    GTK_BUTTON_CLASS(klass)->clicked = header_menu_clicked;
    GTK_TOGGLE_BUTTON_CLASS(klass)->toggled = header_menu_toggled;
    GTK_WIDGET_CLASS(klass)->destroy = header_menu_destroy;
}
static void norvi_header_menu_button_init(NorviHeaderMenuButton *self) { (void)self; }

static GtkWidget *header_menu_new(void) {
    return g_object_new(norvi_header_menu_button_get_type(), "use-popover", FALSE, NULL);
}

static GSettings *popup_settings, *interface_settings, *contrast_settings;

/* The desktop accent colour. accents/<name>.css beside the suite sheet defines
 * the sheet's accent colours; it is loaded above the sheet, so its definitions
 * win, and reloaded when the setting changes. GTK restyles every widget on a
 * reload, and LibreOffice reads its colours back from GTK. An unknown accent or
 * a desktop without the setting leaves the sheet's own colours. */
static GtkCssProvider *accent_provider;
static gchar *accent_directory;

static gchar *accent_name(GSettings *settings) {
    GSettingsSchema *schema = NULL;
    g_object_get(settings, "settings-schema", &schema, NULL);
    gchar *name = schema && g_settings_schema_has_key(schema, "accent-color") ?
        g_settings_get_string(settings, "accent-color") : NULL;
    if (schema)
        g_settings_schema_unref(schema);
    /* Only a plain lower-case name becomes part of a path. */
    if (name && (!*name || strspn(name, "abcdefghijklmnopqrstuvwxyz") != strlen(name)))
        g_clear_pointer(&name, g_free);
    return name;
}

static void accent_load(GSettings *settings) {
    gchar *name = accent_name(settings);
    gchar *path = name ? g_strdup_printf("%s/%s.css", accent_directory, name) : NULL;
    if (!path || !g_file_test(path, G_FILE_TEST_IS_REGULAR) ||
            !gtk_css_provider_load_from_path(accent_provider, path, NULL))
        gtk_css_provider_load_from_data(accent_provider, "", -1, NULL);
    g_free(path);
    g_free(name);
}

/* GTK restyles its own widgets after a reload, but LibreOffice copies the
 * colours it paints (selection, tabs, the ribbon's background) once, and copies
 * them again only when the event widget inside a frame reports "style-updated"
 * (vcl/unx/gtk3/gtkframe.cxx). A reload that changes none of that widget's own
 * properties does not report it, so tell every widget; LibreOffice then
 * re-reads its colours and repaints. */
static void accent_collect(GtkWidget *widget, gpointer data) {
    g_ptr_array_add(data, g_object_ref(widget));
    if (GTK_IS_CONTAINER(widget))
        gtk_container_forall(GTK_CONTAINER(widget), accent_collect, data);
}

static void accent_restyle(void) {
    /* Take the whole tree first. A handler may destroy or move widgets, which
     * must not happen while a container walks its own children. */
    GPtrArray *widgets = g_ptr_array_new_with_free_func(g_object_unref);
    GList *windows = gtk_window_list_toplevels();
    for (GList *item = windows; item; item = item->next)
        accent_collect(item->data, widgets);
    g_list_free(windows);
    for (guint index = 0; index < widgets->len; index++) {
        GtkWidget *widget = g_ptr_array_index(widgets, index);
        /* Skip what an earlier handler destroyed: destruction unrealizes. */
        if (gtk_widget_get_realized(widget) && !gtk_widget_in_destruction(widget))
            g_signal_emit_by_name(widget, "style-updated");
    }
    g_ptr_array_unref(widgets);
}

/* LibreOffice guards GTK with its own global lock and takes it in every GDK source. A plain GLib timeout, a
 * D-Bus reply or a GSettings change runs on the main thread without it, while another thread may be inside
 * GTK (a UNO client closing a document): that corrupted the heap. Every such entry point takes the lock. */
G_GNUC_BEGIN_IGNORE_DEPRECATIONS
static void gui_lock(void) { gdk_threads_enter(); }
static void gui_unlock(void) { gdk_threads_leave(); }
G_GNUC_END_IGNORE_DEPRECATIONS

static void accent_changed(GSettings *settings, gchar *key, gpointer data) {
    (void)key;
    (void)data;
    gui_lock();
    accent_load(settings);
    accent_restyle();
    gui_unlock();
}

static void accent_install(GSettings *settings, const char *sheet) {
    gchar *folder = g_path_get_dirname(sheet);
    accent_directory = g_build_filename(folder, "accents", NULL);
    g_free(folder);
    accent_provider = gtk_css_provider_new();
    /* GSettings signals a change only for a key read after connecting. */
    g_signal_connect(settings, "changed::accent-color", G_CALLBACK(accent_changed), NULL);
    accent_load(settings);
    gtk_style_context_add_provider_for_screen(gdk_screen_get_default(),
        GTK_STYLE_PROVIDER(accent_provider), GTK_STYLE_PROVIDER_PRIORITY_USER + 3);
}

static const char *token;
static const char *broker_name;
static gboolean native_desktop;
/* Kept disabled: GTK copies a cached VCL image, so draw-time ATK geometry is
 * not yet associated with those pixels. No environment flag may enable this
 * unqualified adapter. The pure pixel primitive remains separately testable. */
static gboolean client_glass;

static Header *header_ref(Header *header) {
    g_atomic_int_inc(&header->refs);
    return header;
}

static void header_unref(gpointer data) {
    Header *header = data;
    if (!g_atomic_int_dec_and_test(&header->refs))
        return;
    g_clear_object(&header->bus);
    g_clear_object(&header->cancel);
    g_clear_object(&header->model);
    g_clear_object(&header->actions);
    g_clear_object(&header->clock);
    g_free(header->identity);
    g_free(header->menu_signature);
    g_free(header->reported_title);
    g_free(header);
}

/* GTK/ATK/model callbacks can close a document or run a nested main loop.
 * Keep callback data and borrowed widgets alive, then check logical liveness
 * again after every call into those providers. A ref alone is not liveness. */
typedef struct {
    Header *header;
    GtkWidget *window, *bar, *menu, *buttons[5];
    GMenuModel *model;
    GActionGroup *actions;
} HeaderCall;

static HeaderCall header_call(Header *header) {
    HeaderCall call = {.header = header_ref(header)};
    if (header->destroyed || !header->window)
        return call;
    call.window = g_object_ref(header->window);
    /* An earlier destroy handler can already have torn down child controls.
     * Keep the window/data alive without touching those borrowed descendants. */
    if (gtk_widget_in_destruction(call.window))
        return call;
    if (header->bar)
        call.bar = g_object_ref(header->bar);
    if (header->menu)
        call.menu = g_object_ref(header->menu);
    for (guint i = 0; i < G_N_ELEMENTS(call.buttons); i++)
        if (header->buttons[i])
            call.buttons[i] = g_object_ref(header->buttons[i]);
    if (header->model)
        call.model = g_object_ref(header->model);
    if (header->actions)
        call.actions = g_object_ref(header->actions);
    return call;
}

static gboolean header_call_live(const HeaderCall *call) {
    return !call->header->destroyed && call->window && call->header->window == call->window &&
        !gtk_widget_in_destruction(call->window);
}

static void header_call_clear(HeaderCall *call) {
    g_clear_object(&call->model);
    g_clear_object(&call->actions);
    for (guint i = 0; i < G_N_ELEMENTS(call->buttons); i++)
        g_clear_object(&call->buttons[i]);
    g_clear_object(&call->menu);
    g_clear_object(&call->bar);
    g_clear_object(&call->window);
    header_unref(call->header);
}

G_DEFINE_AUTO_CLEANUP_CLEAR_FUNC(HeaderCall, header_call_clear)

static void signal_header_unref(gpointer data, GClosure *closure) {
    (void)closure;
    header_unref(data);
}

static gulong connect_header(gpointer object, const gchar *signal, GCallback callback,
        Header *header, GConnectFlags flags) {
    return g_signal_connect_data(object, signal, callback, header_ref(header), signal_header_unref, flags);
}

static void destroyed(GtkWidget *widget, gpointer data) {
    (void)widget;
    Header *header = header_ref(data);
    header->destroyed = TRUE;
    if (header->clock && header->frame_handler) {
        gulong handler = header->frame_handler;
        header->frame_handler = 0;
        g_signal_handler_disconnect(header->clock, handler);
    }
    header->window = NULL;
    header->bar = header->menu = NULL;
    memset(header->buttons, 0, sizeof(header->buttons));
    if (header->timer) {
        guint timer = header->timer;
        header->timer = 0;
        g_source_remove(timer);
    }
    /* The tick callback goes with its widget. */
    header->body = NULL;
    header->reveal_tick = 0;
    g_clear_handle_id(&header->reveal_quiet, g_source_remove);
    g_clear_handle_id(&header->reveal_limit, g_source_remove);
    g_cancellable_cancel(header->cancel);
    header_unref(header);
}

static void disable_actions(Header *header) {
    g_auto(HeaderCall) call = header_call(header);
    for (guint i = 0; header_call_live(&call) && i < G_N_ELEMENTS(commands); i++)
        if (call.buttons[i])
            gtk_widget_set_sensitive(call.buttons[i], FALSE);
}

typedef struct { Header *header; } Request;

static guint64 window_handle(Header *header) {
    g_auto(HeaderCall) call = header_call(header);
    if (!header_call_live(&call) || !gtk_widget_get_realized(call.window))
        return 0;
    GdkWindow *surface = gtk_widget_get_window(call.window);
    if (!surface || !GDK_IS_WAYLAND_DISPLAY(gdk_window_get_display(surface)))
        return 0;
    return (guint64)(guintptr)gdk_wayland_window_get_wl_surface(surface);
}

typedef struct { gint x, y, width, height; } ChromeRect;

static gboolean chrome_rect(HeaderCall *call, AtkObject *object, ChromeRect *rect) {
    if (!header_call_live(call) || !object || !ATK_IS_COMPONENT(object))
        return FALSE;
    AtkStateSet *states = atk_object_ref_state_set(object);
    if (!states)
        return FALSE;
    gboolean showing = header_call_live(call) && atk_state_set_contains_state(states, ATK_STATE_VISIBLE) &&
        atk_state_set_contains_state(states, ATK_STATE_SHOWING);
    g_object_unref(states);
    if (!showing || !header_call_live(call))
        return FALSE;
    atk_component_get_extents(ATK_COMPONENT(object), &rect->x, &rect->y,
        &rect->width, &rect->height, ATK_XY_WINDOW);
    return header_call_live(call) && rect->x >= 0 && rect->y >= 0 && rect->width > 0 && rect->height > 0;
}

/* Only inspect chrome containers. Never walk a document, table or its cells. */
static void chrome_roots(HeaderCall *call, AtkObject *object, guint depth, AtkObject **found, guint *count) {
    if (!header_call_live(call))
        return;
    AtkRole role = atk_object_get_role(object);
    if (!header_call_live(call))
        return;
    if (role == ATK_ROLE_ROOT_PANE) {
        (*count)++;
        if (!*found)
            *found = g_object_ref(object);
        return;
    }
    if (depth >= 4 || (role != ATK_ROLE_FRAME && role != ATK_ROLE_PANEL && role != ATK_ROLE_FILLER))
        return;
    gint children = atk_object_get_n_accessible_children(object);
    if (!header_call_live(call))
        return;
    if (children < 0 || children > 64) {
        *count = 2;
        return;
    }
    for (gint i = 0; header_call_live(call) && i < children; i++) {
        AtkObject *child = atk_object_ref_accessible_child(object, i);
        if (child) {
            chrome_roots(call, child, depth + 1, found, count);
            g_object_unref(child);
        }
    }
}

static gboolean native_geometry(Header *header, gint geometry[5]) {
    g_auto(HeaderCall) call = header_call(header);
    if (!header_call_live(&call) || !call.bar)
        return FALSE;
    AtkObject *accessible = gtk_widget_get_accessible(call.window);
    g_autoptr(GObject) frame_owner = accessible ? G_OBJECT(g_object_ref(accessible)) : NULL;
    AtkObject *frame = frame_owner ? ATK_OBJECT(frame_owner) : NULL;
    AtkObject *pane = NULL;
    guint roots = 0, bodies = 0;
    ChromeRect bounds = {0}, root = {0}, body = {0}, bar = {0};
    if (!frame || !chrome_rect(&call, frame, &bounds))
        return FALSE;
    chrome_roots(&call, frame, 0, &pane, &roots);
    gboolean valid = header_call_live(&call) && roots == 1 && pane && chrome_rect(&call, pane, &root);
    if (valid) {
        gint children = atk_object_get_n_accessible_children(pane);
        valid = header_call_live(&call) && children >= 0 && children <= 64;
        for (gint i = 0; valid && i < children; i++) {
            AtkObject *child = atk_object_ref_accessible_child(pane, i);
            ChromeRect box;
            if (header_call_live(&call) && child && atk_object_get_role(child) == ATK_ROLE_PANEL &&
                    chrome_rect(&call, child, &box) &&
                    box.width > root.width / 2 && box.height > root.height / 2) {
                body = box;
                bodies++;
            }
            g_clear_object(&child);
            valid = valid && header_call_live(&call);
        }
        valid = valid && bodies == 1 && root.y < body.y && body.y < bounds.height / 2 &&
            root.x <= body.x && body.x + body.width <= root.x + root.width &&
            body.y + body.height <= root.y + root.height &&
            header_call_live(&call);
        if (valid) {
            AtkObject *object = gtk_widget_get_accessible(call.bar);
            g_autoptr(GObject) bar_owner = object ? G_OBJECT(g_object_ref(object)) : NULL;
            valid = chrome_rect(&call, bar_owner ? ATK_OBJECT(bar_owner) : NULL, &bar);
        }
    }
    g_clear_object(&pane);
    if (!valid || !header_call_live(&call))
        return FALSE;
    geometry[0] = bounds.width;
    geometry[1] = bounds.height;
    geometry[2] = body.y - 1;
    geometry[3] = MIN(bar.y + bar.height + 3, geometry[2] - 1);
    geometry[4] = MAX(0, bar.y + bar.height - 1);
    return geometry[4] < geometry[3] && geometry[3] < geometry[2];
}

static void geometry_receipt(Header *header, const gint measured[5], gboolean changed) {
    g_auto(HeaderCall) call = header_call(header);
    /* Diagnostics for the isolated harness. On the desktop nothing reads them, and writing one on the
     * main thread for each change put file I/O in every frame of a window resize. */
    if (!header_call_live(&call) || native_desktop)
        return;
    /* The opaque installed path needs initial/changed diagnostics only. */
    if (!client_glass && !changed)
        return;
    gint64 now = g_get_monotonic_time();
    if (!changed && now - header->receipt_at < 250000)
        return;
    gchar *name = g_strdup_printf("geometry-%s.json", header->identity);
    gchar *path = g_build_filename(g_getenv("NORVI_OFFICE_SESSION_DIR"), name, NULL);
    gchar *receipt = g_strdup_printf("{\"pid\":%u,\"handle\":%" G_GUINT64_FORMAT
        ",\"width\":%d,\"height\":%d,\"edge\":%d,\"join\":%d,\"join_start\":%d,\"render_ack\":%s,"
        "\"client_glass_requested\":%s,\"client_glass_reason\":\"%s\",\"draws\":%" G_GUINT64_FORMAT
        ",\"glass_frames\":%" G_GUINT64_FORMAT ",\"alpha_bounds\":[%d,%d,%d,%d],\"alpha_pixels\":%lu,"
        "\"compose_us_total\":%" G_GINT64_FORMAT ",\"compose_us_max\":%" G_GINT64_FORMAT
        ",\"results\":{\"applied\":%" G_GUINT64_FORMAT ",\"geometry\":%" G_GUINT64_FORMAT
        ",\"target\":%" G_GUINT64_FORMAT ",\"format\":%" G_GUINT64_FORMAT
        ",\"transform\":%" G_GUINT64_FORMAT ",\"clip\":%" G_GUINT64_FORMAT
        ",\"bounds\":%" G_GUINT64_FORMAT ",\"source_alpha\":%" G_GUINT64_FORMAT "}}\n",
        (guint)getpid(), window_handle(header), measured[0], measured[1], measured[2],
        measured[3], measured[4], header->geometry_ack ? "true" : "false",
        client_glass ? "true" : "false", header->glass_mode ? header->glass_mode : "disabled",
        header->draws, header->glass_frames, header->glass_paint.x, header->glass_paint.y,
        header->glass_paint.width, header->glass_paint.edge, header->glass_paint.pixels,
        header->glass_time, header->glass_max_time,
        header->glass_results[0], header->glass_results[1], header->glass_results[2],
        header->glass_results[3], header->glass_results[4], header->glass_results[5],
        header->glass_results[6], header->glass_results[7]);
    g_file_set_contents_full(path, receipt, -1, G_FILE_SET_CONTENTS_NONE, 0600, NULL);
    g_free(receipt);
    g_free(path);
    g_free(name);
    header->receipt_at = now;
}

/* The Shell side of the glass experiment reads these reports. It is off unless someone enables it; then
 * the Shell answers that nothing is there, and reports pause rather than cost each window a round trip. */
static gint64 geometry_retry_at;

typedef struct { Header *header; gint measured[5]; gchar *title; gint64 at; } GeometryReport;

static gboolean no_reader(const GError *error) {
    return error && (g_error_matches(error, G_DBUS_ERROR, G_DBUS_ERROR_UNKNOWN_METHOD) ||
        g_error_matches(error, G_DBUS_ERROR, G_DBUS_ERROR_UNKNOWN_OBJECT) ||
        g_error_matches(error, G_DBUS_ERROR, G_DBUS_ERROR_UNKNOWN_INTERFACE) ||
        g_error_matches(error, G_DBUS_ERROR, G_DBUS_ERROR_SERVICE_UNKNOWN) ||
        g_error_matches(error, G_DBUS_ERROR, G_DBUS_ERROR_NAME_HAS_NO_OWNER));
}

static void geometry_reported(GObject *source, GAsyncResult *result, gpointer data) {
    GeometryReport *report = data;
    g_autoptr(GError) error = NULL;
    GVariant *reply = g_dbus_connection_call_finish(G_DBUS_CONNECTION(source), result, &error);
    gboolean acknowledged = FALSE;
    if (reply)
        g_variant_get(reply, "(b)", &acknowledged);
    g_clear_pointer(&reply, g_variant_unref);
    if (no_reader(error))
        geometry_retry_at = g_get_monotonic_time() + 30 * G_USEC_PER_SEC;
    gui_lock();
    Header *header = report->header;
    header->reporting = FALSE;
    if (!g_error_matches(error, G_IO_ERROR, G_IO_ERROR_CANCELLED)) {
        g_auto(HeaderCall) call = header_call(header);
        if (header_call_live(&call)) {
            gboolean changed = memcmp(report->measured, header->geometry, sizeof(report->measured)) != 0 ||
                g_strcmp0(report->title, header->reported_title) != 0 || acknowledged != header->geometry_ack;
            header->geometry_ack = acknowledged;
            memcpy(header->geometry, report->measured, sizeof(report->measured));
            g_free(header->reported_title);
            header->reported_title = g_strdup(report->title);
            header->reported_at = report->at;
            geometry_receipt(header, report->measured, changed);
        }
    }
    header_unref(header);
    gui_unlock();
    g_free(report->title);
    g_free(report);
}

static gboolean report_native_geometry(Header *header, const gint *current) {
    g_auto(HeaderCall) call = header_call(header);
    if (!native_desktop || !header_call_live(&call))
        return FALSE;
    gint measured[5] = {gtk_widget_get_allocated_width(call.window),
        gtk_widget_get_allocated_height(call.window), 0, 0, 0};
    if (current)
        memcpy(measured, current, sizeof(measured));
    else if (!native_geometry(header, measured))
        measured[2] = measured[3] = measured[4] = 0;
    if (!header_call_live(&call))
        return FALSE;
    guint64 handle = window_handle(header);
    if (!handle || !header->bus)
        return FALSE;
    g_autofree gchar *title = g_strdup(gtk_window_get_title(GTK_WINDOW(call.window)));
    if (!title)
        title = g_strdup("");
    gint64 now = g_get_monotonic_time();
    gboolean changed = memcmp(measured, header->geometry, sizeof(measured)) != 0 ||
        g_strcmp0(title, header->reported_title) != 0;
    if (now - header->reported_at < 250000 &&
            !changed)
        return header->geometry_ack;
    if (!client_glass) {
        /* Opaque windows need no answer before painting: never wait for the Shell on the main thread. */
        if (header->reporting || now < geometry_retry_at)
            return header->geometry_ack;
        GeometryReport *report = g_new0(GeometryReport, 1);
        report->header = header_ref(header);
        memcpy(report->measured, measured, sizeof(measured));
        report->title = g_strdup(title);
        report->at = now;
        header->reporting = TRUE;
        g_dbus_connection_call(header->bus, "org.gnome.Shell", "/dev/norvi/OfficeGeometry",
            "dev.norvi.OfficeGeometry", "ReportNative",
            g_variant_new("(tsiiiii)", handle, title, measured[0], measured[1], measured[2], measured[3],
                measured[4]),
            G_VARIANT_TYPE("(b)"), G_DBUS_CALL_FLAGS_NO_AUTO_START, 1000, header->cancel, geometry_reported,
            report);
        return header->geometry_ack;
    }
    GVariant *reply = g_dbus_connection_call_sync(header->bus, "org.gnome.Shell",
        "/dev/norvi/OfficeGeometry", "dev.norvi.OfficeGeometry",
        client_glass ? "ReportClientGlass" : "ReportNative",
        g_variant_new("(tsiiiii)", handle, title,
            measured[0], measured[1], measured[2], measured[3], measured[4]),
        G_VARIANT_TYPE("(b)"), G_DBUS_CALL_FLAGS_NO_AUTO_START, 100, header->cancel, NULL);
    gboolean acknowledged = FALSE;
    if (reply)
        g_variant_get(reply, "(b)", &acknowledged);
    g_clear_pointer(&reply, g_variant_unref);
    if (!header_call_live(&call))
        return FALSE;
    gboolean lost = header->geometry_ack && !acknowledged;
    changed = changed || acknowledged != header->geometry_ack;
    header->geometry_ack = acknowledged;
    memcpy(header->geometry, measured, sizeof(measured));
    g_free(header->reported_title);
    header->reported_title = g_strdup(title);
    header->reported_at = now;
    geometry_receipt(header, measured, changed);
    if (client_glass && lost)
        gtk_widget_queue_draw(call.window);
    return acknowledged;
}

static void complete_frame(GdkFrameClock *clock, gpointer data) {
    Header *header = data;
    g_auto(HeaderCall) call = header_call(header);
    if (!header_call_live(&call) || !gtk_widget_get_mapped(call.window))
        return;
    /* Expand damage before GDK allocates the paint buffer. This does not start
     * a continuous animation; it runs only on frames GTK already requested.
     * Full repaint is an intentional, measurable experimental performance cost. */
    header->complete_frame = gdk_frame_clock_get_frame_counter(clock);
    GdkWindow *surface = gtk_widget_get_window(call.window);
    if (surface)
        gdk_window_invalidate_rect(surface, NULL, TRUE);
}

static void glass_realized(GtkWidget *widget, gpointer data) {
    Header *header = data;
    g_auto(HeaderCall) call = header_call(header);
    if (!header_call_live(&call) || header->clock)
        return;
    header->clock = g_object_ref(gtk_widget_get_frame_clock(widget));
    header->frame_handler = connect_header(header->clock, "before-paint",
        G_CALLBACK(complete_frame), header, 0);
    gtk_widget_queue_draw(widget);
}

static void glass_unrealized(GtkWidget *widget, gpointer data) {
    (void)widget;
    Header *header = data;
    g_auto(HeaderCall) call = header_call(header);
    if (header->clock && header->frame_handler) {
        gulong handler = header->frame_handler;
        header->frame_handler = 0;
        g_signal_handler_disconnect(header->clock, handler);
    }
    header->frame_handler = 0;
    header->complete_frame = -1;
    g_clear_object(&header->clock);
}

static void glass_appearance_changed(GSettings *settings, gchar *key, gpointer data) {
    (void)settings;
    (void)key;
    gtk_widget_queue_draw(GTK_WIDGET(data));
}

static gboolean glass_appearance(GtkWidget *widget) {
    gchar *scheme = g_settings_get_string(interface_settings, "color-scheme");
    gchar *theme = g_settings_get_string(interface_settings, "gtk-theme");
    gboolean supported = g_strcmp0(scheme, "prefer-dark") == 0 &&
        !g_settings_get_boolean(contrast_settings, "high-contrast") &&
        !g_strrstr(theme, "HighContrast") && gtk_widget_get_scale_factor(widget) == 1 &&
        !(gdk_window_get_state(gtk_widget_get_window(widget)) & GDK_WINDOW_STATE_FULLSCREEN);
    g_free(scheme);
    g_free(theme);
    return supported;
}

static gboolean chrome_draw(GtkWidget *widget, cairo_t *context, gpointer data) {
    Header *header = data;
    /* Opaque windows report their geometry from the refresh timer instead: measuring and reporting here
     * ran on every frame, and a resize paints one per step. */
    if (!client_glass)
        return FALSE;
    g_auto(HeaderCall) call = header_call(header);
    if (!native_desktop || !header_call_live(&call))
        return FALSE;
    const char *previous_mode = header->glass_mode;
    header->draws++;
    header->glass_paint = (GlassPaint){0};
    gint measured[5] = {gtk_widget_get_allocated_width(widget),
        gtk_widget_get_allocated_height(widget), 0, 0, 0};
    gboolean geometry = native_geometry(header, measured);
    if (!header_call_live(&call))
        return FALSE;
    gboolean acknowledged = report_native_geometry(header, measured);
    if (!client_glass || !header_call_live(&call))
        return FALSE;
    /* Shell acknowledges backdrop capability, never a particular buffer. It
     * cannot change surface alpha in this protocol. Every alpha write below
     * belongs to the same freshly painted client pixels and Wayland commit. */
    gdk_window_set_opaque_region(gtk_widget_get_window(widget), NULL);
    if (!geometry || measured[0] != gtk_widget_get_allocated_width(widget) ||
            measured[1] != gtk_widget_get_allocated_height(widget)) {
        header->glass_mode = "geometry";
    } else if (!acknowledged) {
        header->glass_mode = "backdrop-unavailable";
    } else if (!glass_appearance(widget)) {
        header->glass_mode = "appearance-or-scale";
    } else if (!header->clock || header->complete_frame !=
            gdk_frame_clock_get_frame_counter(header->clock)) {
        header->glass_mode = "incomplete-frame";
    } else {
        gint64 start = g_get_monotonic_time();
        GlassResult result = glass_compose(context, measured[0], measured[1], measured[2],
            &header->glass_paint);
        gint64 elapsed = g_get_monotonic_time() - start;
        header->glass_time += elapsed;
        header->glass_max_time = MAX(header->glass_max_time, elapsed);
        header->glass_results[result]++;
        header->glass_mode = glass_reason(result);
        if (result == GLASS_APPLIED)
            header->glass_frames++;
    }
    geometry_receipt(header, measured, previous_mode != header->glass_mode);
    return FALSE;
}

static Request *request_new(Header *header) {
    Request *request = g_new0(Request, 1);
    request->header = header_ref(header);
    return request;
}

static void request_free(Request *request) {
    header_unref(request->header);
    g_free(request);
}

static void apply_description(Header *header, GVariant *states) {
    g_auto(HeaderCall) call = header_call(header);
    /* Straight to the new state: switching a button off and on again at every poll restarted its transition
     * and dropped the keyboard focus from it. */
    for (guint i = 0; header_call_live(&call) && !header->activating && i < G_N_ELEMENTS(commands); i++) {
        gboolean enabled = FALSE;
        if (states)
            g_variant_lookup(states, commands[i], "b", &enabled);
        if (call.buttons[i])
            gtk_widget_set_sensitive(call.buttons[i], enabled);
    }
}

static void described(GObject *source, GAsyncResult *result, gpointer data) {
    Request *request = data;
    Header *header = request->header;
    gui_lock();
    HeaderCall call = header_call(header);
    GError *error = NULL;
    GVariant *reply = g_dbus_connection_call_finish(G_DBUS_CONNECTION(source), result, &error);
    header->describing = FALSE;
    if (header_call_live(&call) && !header->activating) {
        GVariant *states = NULL;
        if (reply) {
            states = g_variant_get_child_value(reply, 0);
        }
        apply_description(header, states);
        g_clear_pointer(&states, g_variant_unref);
    }
    g_clear_pointer(&reply, g_variant_unref);
    g_clear_error(&error);
    header_call_clear(&call);
    request_free(request);
    gui_unlock();
}

static void activated(GObject *source, GAsyncResult *result, gpointer data) {
    Request *request = data;
    GError *error = NULL;
    GVariant *reply = g_dbus_connection_call_finish(G_DBUS_CONNECTION(source), result, &error);
    request->header->activating = FALSE;
    g_clear_pointer(&reply, g_variant_unref);
    g_clear_error(&error);
    gui_lock(); /* the last reference may release widgets */
    request_free(request);
    gui_unlock();
}

static void clicked(GtkButton *button, gpointer data) {
    Header *header = data;
    g_auto(HeaderCall) call = header_call(header);
    if (!header_call_live(&call) || header->activating || !header->bus)
        return;
    const char *command = g_object_get_data(G_OBJECT(button), "norvi-command");
    if (!command)
        return;
    header->activating = TRUE;
    disable_actions(header);
    if (!header_call_live(&call))
        return;
    guint64 handle = window_handle(header);
    if (!handle) {
        header->activating = FALSE;
        return;
    }
    Request *request = request_new(header);
    g_dbus_connection_call(header->bus, broker_name, "/dev/norvi/OfficeHeader",
        "dev.norvi.OfficeHeader", "Activate",
        g_variant_new("(utsss)", (guint)getpid(), handle, header->identity, command, token),
        G_VARIANT_TYPE("(b)"), G_DBUS_CALL_FLAGS_NO_AUTO_START, 30000,
        header->cancel, activated, request);
}

static GtkWidget *document_focus(GtkWidget *widget) {
    if (!widget)
        return NULL;
    if (GTK_IS_FIXED(widget))
        return g_object_ref(widget);
    if (!GTK_IS_CONTAINER(widget))
        return NULL;
    GList *children = gtk_container_get_children(GTK_CONTAINER(widget));
    for (GList *node = children; node; node = node->next)
        g_object_ref(node->data);
    GtkWidget *found = NULL;
    for (GList *node = children; node && !found; node = node->next)
        found = document_focus(node->data);
    g_list_free_full(children, g_object_unref);
    return found;
}

static gboolean header_key(GtkWidget *window, GdkEventKey *event, gpointer data) {
    Header *header = data;
    g_auto(HeaderCall) call = header_call(header);
    if (!header_call_live(&call) || !call.menu || !call.bar)
        return FALSE;
    guint modifiers = event->state & gtk_accelerator_get_default_mod_mask();
    if (event->keyval == GDK_KEY_F10 && modifiers == 0 && gtk_widget_get_sensitive(call.menu)) {
        gtk_widget_grab_focus(call.menu);
        if (header_call_live(&call))
            gtk_toggle_button_set_active(GTK_TOGGLE_BUTTON(call.menu), TRUE);
        return TRUE;
    }
    GtkWidget *focus = gtk_window_get_focus(GTK_WINDOW(window));
    gboolean inside = focus && gtk_widget_is_ancestor(focus, call.bar);
    /* LibreOffice takes Tab for its own controls, so the header walks its buttons itself. Past either end
     * the focus returns to the document. */
    gboolean back = event->keyval == GDK_KEY_ISO_Left_Tab ||
        (event->keyval == GDK_KEY_Tab && modifiers == GDK_SHIFT_MASK);
    gboolean walk = inside && (back || (event->keyval == GDK_KEY_Tab && modifiers == 0));
    if (walk && gtk_widget_child_focus(call.bar, back ? GTK_DIR_TAB_BACKWARD : GTK_DIR_TAB_FORWARD))
        return TRUE;
    if (!header_call_live(&call))
        return TRUE;
    if (inside && (walk || (modifiers == 0 &&
            (event->keyval == GDK_KEY_Escape || event->keyval == GDK_KEY_F6)))) {
        g_autoptr(GtkWidget) client = document_focus(gtk_bin_get_child(GTK_BIN(window)));
        if (client && header_call_live(&call)) {
            gtk_widget_set_can_focus(client, TRUE);
            if (header_call_live(&call))
                gtk_widget_grab_focus(client);
            return TRUE;
        }
    }
    return FALSE;
}

static gboolean blurred_menu(void) {
    gchar *theme = NULL;
    gboolean prefer_dark = FALSE;
    g_object_get(gtk_settings_get_default(), "gtk-theme-name", &theme,
        "gtk-application-prefer-dark-theme", &prefer_dark, NULL);
    gchar *lower = g_ascii_strdown(theme ? theme : "", -1);
    const char *forced = g_getenv("GTK_THEME");
    gboolean contrast = strstr(lower, "highcontrast") != NULL ||
        (forced && g_strrstr(forced, "HighContrast")) ||
        g_settings_get_boolean(contrast_settings, "high-contrast");
    gchar *scheme = g_settings_get_string(interface_settings, "color-scheme");
    gboolean dark = prefer_dark || strstr(lower, "dark") ||
        (forced && strstr(forced, "dark")) || g_strcmp0(scheme, "prefer-dark") == 0;
    gboolean blur = popup_settings && g_settings_get_boolean(popup_settings, "blur");
    g_free(theme);
    g_free(lower);
    g_free(scheme);
    return blur && dark && !contrast;
}

static void style_menu(HeaderCall *call, GtkWidget *menu) {
    g_autoptr(GtkWidget) keep = g_object_ref(menu);
    if (!header_call_live(call))
        return;
    g_autoptr(GtkStyleContext) style = g_object_ref(gtk_widget_get_style_context(menu));
    gtk_style_context_add_class(style, "norvi-header-menu");
    if (!header_call_live(call))
        return;
    if (blurred_menu())
        gtk_style_context_add_class(style, "norvi-blurred-menu");
    else
        gtk_style_context_remove_class(style, "norvi-blurred-menu");
    if (!header_call_live(call))
        return;
    g_autoptr(GtkWidget) top = g_object_ref(gtk_widget_get_toplevel(menu));
    if (GTK_IS_WINDOW(top))
        gtk_style_context_add_class(gtk_widget_get_style_context(top), "norvi-header-popup");
    if (!header_call_live(call))
        return;
    GList *children = gtk_container_get_children(GTK_CONTAINER(menu));
    for (GList *node = children; node; node = node->next)
        g_object_ref(node->data);
    for (GList *node = children; header_call_live(call) && node; node = node->next) {
        if (GTK_IS_MENU_ITEM(node->data)) {
            GtkWidget *sub = gtk_menu_item_get_submenu(GTK_MENU_ITEM(node->data));
            if (sub)
                style_menu(call, sub);
        }
    }
    g_list_free_full(children, g_object_unref);
}

static void append_menus(GMenuModel *source, GMenu *target, GHashTable *seen,
        GString *signature, guint depth, HeaderCall *call) {
    if (depth > 4 || (call && !header_call_live(call)))
        return;
    gint count = g_menu_model_get_n_items(source);
    for (gint i = 0; i < count && (!call || header_call_live(call)); i++) {
        g_autoptr(GMenuModel) section = g_menu_model_get_item_link(source, i, G_MENU_LINK_SECTION);
        if (call && !header_call_live(call))
            return;
        if (section) {
            append_menus(section, target, seen, signature, depth + 1, call);
            continue;
        }
        g_autofree gchar *action = NULL, *label = NULL;
        g_menu_model_get_item_attribute(source, i, "submenu-action", "s", &action);
        if (call && !header_call_live(call))
            return;
        if (!action)
            g_menu_model_get_item_attribute(source, i, G_MENU_ATTRIBUTE_ACTION, "s", &action);
        if (call && !header_call_live(call))
            return;
        g_menu_model_get_item_attribute(source, i, G_MENU_ATTRIBUTE_LABEL, "s", &label);
        if (call && !header_call_live(call))
            return;
        if (action && !g_hash_table_contains(seen, action)) {
            g_hash_table_add(seen, g_strdup(action));
            GMenuItem *item = g_menu_item_new_from_model(source, i);
            if (call && !header_call_live(call)) {
                g_object_unref(item);
                return;
            }
            g_menu_append_item(target, item);
            g_object_unref(item);
            g_string_append_printf(signature, "%s:%s;", action, label ? label : "");
        }
    }
}

static gboolean refresh(gpointer data) {
    Header *header = data;
    g_auto(HeaderCall) call = header_call(header);
    if (!header_call_live(&call))
        return G_SOURCE_REMOVE;
    if (!gtk_widget_get_realized(call.window))
        return G_SOURCE_CONTINUE;
    report_native_geometry(header, NULL);
    if (!header_call_live(&call))
        return G_SOURCE_REMOVE;
    GdkWindow *borrowed = gtk_widget_get_window(call.window);
    if (!borrowed || !call.menu)
        return G_SOURCE_CONTINUE;
    g_autoptr(GdkWindow) surface = g_object_ref(borrowed);
    /* Exported models are borrowed and their virtual methods can close the
     * frame. Retain both before calling providers, then recheck liveness. */
    GMenuModel *borrowed_model = g_object_get_data(G_OBJECT(surface), "g-lo-menubar");
    GActionGroup *borrowed_actions = g_object_get_data(G_OBJECT(surface), "g-lo-action-group");
    g_autoptr(GMenuModel) model = G_IS_MENU_MODEL(borrowed_model) ? g_object_ref(borrowed_model) : NULL;
    g_autoptr(GObject) actions_owner = G_IS_ACTION_GROUP(borrowed_actions) ?
        G_OBJECT(g_object_ref(borrowed_actions)) : NULL;
    GActionGroup *actions = actions_owner ? G_ACTION_GROUP(actions_owner) : NULL;
    /* The menu can wait until the document is on screen. */
    if (!header->reveal_quiet && model && actions && g_menu_model_get_n_items(model) > 0 && header_call_live(&call)) {
        g_autoptr(GMenu) flat = g_menu_new();
        g_autoptr(GHashTable) seen = g_hash_table_new_full(g_str_hash, g_str_equal, g_free, NULL);
        GString *signature = g_string_new(NULL);
        append_menus(model, flat, seen, signature, 0, &call);
        if (header_call_live(&call) && g_menu_model_get_n_items(G_MENU_MODEL(flat)) &&
                g_strcmp0(signature->str, header->menu_signature) != 0 &&
                !gtk_toggle_button_get_active(GTK_TOGGLE_BUTTON(call.menu))) {
            g_free(header->menu_signature);
            header->menu_signature = g_strdup(signature->str);
            g_set_object(&header->model, model);
            g_set_object(&header->actions, actions);
            if (header_call_live(&call))
                gtk_widget_insert_action_group(call.menu, "win", actions);
            if (header_call_live(&call))
                gtk_menu_button_set_menu_model(GTK_MENU_BUTTON(call.menu), G_MENU_MODEL(flat));
            if (header_call_live(&call))
                gtk_widget_set_sensitive(call.menu, TRUE);
        }
        g_string_free(signature, TRUE);
    }
    if (!header_call_live(&call))
        return G_SOURCE_REMOVE;
    GtkWidget *popup = GTK_WIDGET(gtk_menu_button_get_popup(GTK_MENU_BUTTON(call.menu)));
    if (popup)
        style_menu(&call, popup);
    if (!header_call_live(&call))
        return G_SOURCE_REMOVE;
    if (!header->bus || header->describing || header->activating)
        return G_SOURCE_CONTINUE;
    guint64 handle = window_handle(header);
    if (!handle)
        return G_SOURCE_CONTINUE;
    header->describing = TRUE;
    Request *request = request_new(header);
    g_dbus_connection_call(header->bus, broker_name, "/dev/norvi/OfficeHeader",
        "dev.norvi.OfficeHeader", "Describe",
        g_variant_new("(utss)", (guint)getpid(), handle, header->identity, token),
        G_VARIANT_TYPE("(a{sb})"),
        G_DBUS_CALL_FLAGS_NO_AUTO_START, 1000, header->cancel, described, request);
    return G_SOURCE_CONTINUE;
}

typedef struct { Header *header; guint id; GSourceFunc callback; } HeaderTimer;

static void header_timer_free(gpointer data) {
    HeaderTimer *timer = data;
    /* Returning REMOVE can precede our window::destroy handler when another
     * destroy handler runs a nested main loop. Never retain its removed ID. */
    if (timer->header->timer == timer->id)
        timer->header->timer = 0;
    header_unref(timer->header);
    g_free(timer);
}

static gboolean header_timer_dispatch(gpointer data) {
    HeaderTimer *timer = data;
    Header *header = header_ref(timer->header);
    GSourceFunc callback = timer->callback;
    /* The callback can remove and free its own HeaderTimer. */
    gboolean keep = callback(header);
    header_unref(header);
    return keep;
}

static void start_header_timer(Header *header, guint interval, GSourceFunc callback) {
    HeaderTimer *timer = g_new0(HeaderTimer, 1);
    timer->header = header_ref(header);
    timer->callback = callback;
    timer->id = gdk_threads_add_timeout_full(G_PRIORITY_DEFAULT, interval, header_timer_dispatch, timer, header_timer_free);
    header->timer = timer->id;
}

/* Opening a document without its unfinished frames.
 *
 * LibreOffice maps the window first and then loads, lays out and paints in steps; between them the screen
 * showed font boxes floating over a sheet without its ribbon. A plain cover hides the body until LibreOffice
 * has nothing left to do, and then fades away once. (A cover costs one blend a frame; fading the body itself
 * composites it twice, which a 4K window cannot do smoothly.) A slow load shows its progress after
 * REVEAL_LIMIT_MS whatever happens. */
#define REVEAL_LIMIT_MS 2000
#define REVEAL_FADE_US 140000

static gboolean reveal_step(GtkWidget *window, GdkFrameClock *clock, gpointer data) {
    (void)window;
    Header *header = data;
    if (!header->body)
        return G_SOURCE_REMOVE;
    gint64 now = gdk_frame_clock_get_frame_time(clock);
    if (!header->reveal_at)
        header->reveal_at = now;
    gdouble left = 1 - CLAMP((gdouble)(now - header->reveal_at) / REVEAL_FADE_US, 0, 1);
    header->cover = left * left * left;
    gtk_widget_queue_draw(header->body);
    if (left > 0)
        return G_SOURCE_CONTINUE;
    header->reveal_tick = 0;
    return G_SOURCE_REMOVE;
}

static void reveal(Header *header) {
    g_clear_handle_id(&header->reveal_quiet, g_source_remove);
    g_clear_handle_id(&header->reveal_limit, g_source_remove);
    if (!header->body || header->reveal_tick)
        return;
    gboolean animations = TRUE;
    g_object_get(gtk_settings_get_default(), "gtk-enable-animations", &animations, NULL);
    if (animations)
        header->reveal_tick = gtk_widget_add_tick_callback(header->window, reveal_step, header_ref(header),
            header_unref);
    else {
        header->cover = 0;
        gtk_widget_queue_draw(header->body);
    }
}

static gboolean reveal_limit(gpointer data) {
    Header *header = data;
    header->reveal_limit = 0;
    reveal(header);
    return G_SOURCE_REMOVE;
}

/* Runs below LibreOffice's own idle work, so it is only reached when that is done. */
static gboolean reveal_quiet(gpointer data) {
    Header *header = data;
    gint64 now = g_get_monotonic_time();
    /* A window that never holds a document (the start centre) counts once it has been still for a while. */
    if (!header->painted && now - MAX(header->drawn_at, header->mapped_at) < 400000)
        return G_SOURCE_CONTINUE;
    g_debug("body shown %d ms after the window", (gint)((now - header->mapped_at) / 1000));
    header->reveal_quiet = 0;
    reveal(header);
    return G_SOURCE_REMOVE;
}

static gboolean reveal_drawn(GtkWidget *body, cairo_t *context, gpointer data) {
    Header *header = data;
    if (header->cover > 0) {
        GdkRGBA colour = {0.145, 0.141, 0.176, 1}; /* the suite sheet's window colour */
        gtk_style_context_lookup_color(gtk_widget_get_style_context(body), "chrome", &colour);
        colour.alpha = header->cover;
        gdk_cairo_set_source_rgba(context, &colour);
        cairo_paint(context);
    }
    if (!header->reveal_quiet)
        return FALSE;
    header->drawn_at = g_get_monotonic_time();
    /* A document's title arrives with its contents. */
    const gchar *title = header->window ? gtk_window_get_title(GTK_WINDOW(header->window)) : NULL;
    header->painted = title && strstr(title, " — LibreOffice ");
    return FALSE;
}

static void reveal_mapped(GtkWidget *window, gpointer data) {
    (void)window;
    Header *header = data;
    if (header->mapped_at || !header->body)
        return;
    header->mapped_at = g_get_monotonic_time();
    header->reveal_quiet = gdk_threads_add_timeout_full(G_PRIORITY_LOW + 100, 10, reveal_quiet,
        header_ref(header), header_unref);
    header->reveal_limit = gdk_threads_add_timeout_full(G_PRIORITY_DEFAULT, REVEAL_LIMIT_MS, reveal_limit,
        header_ref(header), header_unref);
}

static void reveal_body_gone(GtkWidget *body, gpointer data) {
    (void)body;
    ((Header *)data)->body = NULL;
}

static void reveal_install(Header *header, GtkWidget *body) {
    header->body = body;
    header->cover = 1;
    connect_header(header->window, "map", G_CALLBACK(reveal_mapped), header, G_CONNECT_AFTER);
    connect_header(body, "draw", G_CALLBACK(reveal_drawn), header, G_CONNECT_AFTER);
    connect_header(body, "destroy", G_CALLBACK(reveal_body_gone), header, 0);
}

/* "Name — LibreOffice Module" becomes the study's "Name · Module" caption. */
static gboolean office_caption(GBinding *binding, const GValue *source,
        GValue *target, gpointer data) {
    (void)binding;
    (void)data;
    const gchar *title = g_value_get_string(source);
    const gchar *mark = " — LibreOffice ";
    const gchar *module = title ? g_strrstr(title, mark) : NULL;
    if (module) {
        gchar *name = g_markup_escape_text(title, module - title);
        gchar *suffix = g_markup_escape_text(module + strlen(mark), -1);
        g_value_take_string(target, g_strdup_printf("%s <span weight='normal' alpha='75%%'>· %s</span>",
            name, suffix));
        g_free(name);
        g_free(suffix);
    } else {
        g_value_take_string(target, g_markup_escape_text(title ? title : "", -1));
    }
    return TRUE;
}

/* Engine versions the header is qualified on; compatibility.json lists the
 * same ones. Any other engine keeps LibreOffice's own window. */
static const char *const qualified_engines[] = {"26.2.6.3", "26.2.7.3"};

static gboolean engine_qualified(const char *version) {
    for (guint i = 0; i < G_N_ELEMENTS(qualified_engines); i++)
        if (g_strcmp0(version, qualified_engines[i]) == 0)
            return TRUE;
    return FALSE;
}

static void scroll_install(void);
static void save_name_install(void);

static gboolean child_added(GSignalInvocationHint *hint, guint count,
        const GValue *values, gpointer data) {
    (void)hint;
    (void)data;
    if (count < 2)
        return TRUE;
    GtkWidget *window = g_value_get_object(values);
    GtkWidget *child = g_value_get_object(values + 1);
    if (!GTK_IS_WINDOW(window) || GTK_IS_DIALOG(window) || !GTK_IS_GRID(child) ||
            gtk_widget_get_realized(window) ||
            gtk_window_get_window_type(GTK_WINDOW(window)) != GTK_WINDOW_TOPLEVEL ||
            gtk_window_get_type_hint(GTK_WINDOW(window)) != GDK_WINDOW_TYPE_HINT_NORMAL ||
            gtk_window_get_transient_for(GTK_WINDOW(window)) ||
            g_object_get_data(G_OBJECT(window), "norvi-header"))
        return TRUE;
    if (!engine_qualified(g_object_get_data(G_OBJECT(window), "libo-version")))
        return TRUE;

    scroll_install();
    save_name_install();
    Header *header = g_new0(Header, 1);
    header->refs = 1;
    header->identity = g_uuid_string_random();
    header->window = window;
    header->cancel = g_cancellable_new();
    header->complete_frame = -1;
    header->bus = g_bus_get_sync(G_BUS_TYPE_SESSION, NULL, NULL);
    g_object_set_data_full(G_OBJECT(window), "norvi-header", header, header_unref);
    connect_header(window, "destroy", G_CALLBACK(destroyed), header, 0);
    if (client_glass) {
        GdkVisual *visual = gdk_screen_get_rgba_visual(gtk_widget_get_screen(window));
        if (visual) {
            gtk_widget_set_visual(window, visual);
            connect_header(window, "realize", G_CALLBACK(glass_realized), header, 0);
            connect_header(window, "unrealize", G_CALLBACK(glass_unrealized), header, 0);
            g_signal_connect_object(interface_settings, "changed", G_CALLBACK(glass_appearance_changed), window, 0);
            g_signal_connect_object(contrast_settings, "changed", G_CALLBACK(glass_appearance_changed), window, 0);
        }
    }
    header->bar = gtk_window_get_titlebar(GTK_WINDOW(window));
    if (!GTK_IS_HEADER_BAR(header->bar)) {
        header->bar = gtk_header_bar_new();
        gtk_window_set_titlebar(GTK_WINDOW(window), header->bar);
    }
    gtk_header_bar_set_show_close_button(GTK_HEADER_BAR(header->bar), TRUE);
    gtk_header_bar_set_has_subtitle(GTK_HEADER_BAR(header->bar), FALSE);
    atk_object_set_name(gtk_widget_get_accessible(header->bar), "Document controls");
    gtk_style_context_add_class(gtk_widget_get_style_context(header->bar), "norvi-office-header");
    GtkWidget *title = gtk_label_new(NULL);
    gtk_label_set_ellipsize(GTK_LABEL(title), PANGO_ELLIPSIZE_END);
    gtk_label_set_max_width_chars(GTK_LABEL(title), 46);
    gtk_style_context_add_class(gtk_widget_get_style_context(title), "title");
    if (g_strcmp0(g_getenv("NORVI_OFFICE_CALC_RIBBON"), "1") == 0) {
        gtk_label_set_use_markup(GTK_LABEL(title), TRUE);
        g_object_bind_property_full(window, "title", title, "label", G_BINDING_SYNC_CREATE,
            office_caption, NULL, NULL, NULL);
    } else {
        g_object_bind_property(window, "title", title, "label", G_BINDING_SYNC_CREATE);
    }
    gtk_header_bar_set_custom_title(GTK_HEADER_BAR(header->bar), title);
    const gchar *theme = g_getenv("GTK_THEME");
    gboolean study = g_strcmp0(g_getenv("NORVI_OFFICE_CALC_RIBBON"), "1") == 0 &&
        theme && strstr(theme, "dark");
    gint scale = gtk_widget_get_scale_factor(GTK_WIDGET(window));
    for (guint i = 0; i < G_N_ELEMENTS(commands); i++) {
        GtkWidget *button = gtk_button_new_from_icon_name(icons[i], GTK_ICON_SIZE_BUTTON);
        /* Settings keeps the theme's gear (emblem-system-symbolic), the one Helios shows. */
        GtkWidget *image = study && i < G_N_ELEMENTS(study_paths) && g_strcmp0(commands[i], "settings") != 0 ?
            study_icon(i, scale) : NULL;
        if (image)
            gtk_button_set_image(GTK_BUTTON(button), image);
        header->buttons[i] = button;
        gtk_widget_set_focus_on_click(button, FALSE);
        gtk_widget_set_tooltip_text(button, labels[i]);
        atk_object_set_name(gtk_widget_get_accessible(button), labels[i]);
        gtk_style_context_add_class(gtk_widget_get_style_context(button), "flat");
        g_object_set_data(G_OBJECT(button), "norvi-command", (gpointer)commands[i]);
        connect_header(button, "clicked", G_CALLBACK(clicked), header, 0);
        if (i == 4)
            gtk_header_bar_pack_end(GTK_HEADER_BAR(header->bar), button);
        else
            gtk_header_bar_pack_start(GTK_HEADER_BAR(header->bar), button);
    }
    disable_actions(header);
    header->menu = header_menu_new();
    gtk_menu_button_set_use_popover(GTK_MENU_BUTTON(header->menu), FALSE);
    GtkWidget *menu_image = study ? study_icon(5, scale) : NULL;
    gtk_button_set_image(GTK_BUTTON(header->menu), menu_image ? menu_image :
        gtk_image_new_from_icon_name("open-menu-symbolic", GTK_ICON_SIZE_BUTTON));
    gtk_style_context_add_class(gtk_widget_get_style_context(header->menu), "flat");
    gtk_widget_set_tooltip_text(header->menu, "Main menu");
    atk_object_set_name(gtk_widget_get_accessible(header->menu), "Main menu");
    gtk_widget_set_sensitive(header->menu, FALSE);
    gtk_header_bar_pack_end(GTK_HEADER_BAR(header->bar), header->menu);
    connect_header(window, "key-press-event", G_CALLBACK(header_key), header, 0);
    gtk_widget_show_all(header->bar);
    start_header_timer(header, 350, refresh);
    reveal_install(header, child);
    connect_header(window, "draw", G_CALLBACK(chrome_draw), header, G_CONNECT_AFTER);
    return TRUE;
}

/* Suspend the compositor mask before GTK forwards chrome input to VCL.
 * Root coordinates are not needed on Wayland: translate the event surface
 * back to the native GtkWindow. The compositor decides whether y is chrome. */
static void prepare_chrome(GDBusConnection *bus, gint y) {
    if (!bus)
        return;
    g_autoptr(GDBusConnection) keep = g_object_ref(bus);
    GVariant *reply = g_dbus_connection_call_sync(keep, "org.gnome.Shell",
        "/dev/norvi/OfficeGeometry", "dev.norvi.OfficeGeometry", "PrepareChrome",
        g_variant_new("(i)", y), G_VARIANT_TYPE("()"), G_DBUS_CALL_FLAGS_NO_AUTO_START,
        120, NULL, NULL);
    g_clear_pointer(&reply, g_variant_unref);
}

static gboolean chrome_input(GSignalInvocationHint *hint, guint count,
        const GValue *values, gpointer data) {
    (void)hint;
    (void)data;
    if (count < 2)
        return TRUE;
    GdkEvent *event = g_value_get_boxed(values + 1);
    if (!event || (event->type != GDK_BUTTON_PRESS && event->type != GDK_BUTTON_RELEASE))
        return TRUE;
    GtkWidget *widget = g_value_get_object(values);
    GtkWidget *window = gtk_widget_get_toplevel(widget);
    Header *header = g_object_get_data(G_OBJECT(window), "norvi-header");
    if (!header)
        return TRUE;
    g_auto(HeaderCall) call = header_call(header);
    if (!header_call_live(&call))
        return TRUE;
    GdkWindow *surface = gdk_event_get_window(event);
    GdkWindow *top = gtk_widget_get_window(window);
    gdouble x, y;
    if (!top || !gdk_event_get_coords(event, &x, &y))
        return TRUE;
    while (surface && surface != top) {
        gdk_window_coords_to_parent(surface, x, y, &x, &y);
        surface = gdk_window_get_parent(surface);
    }
    if (surface == top && y >= 0 && y < 360)
        prepare_chrome(header->bus, (gint)y);
    return TRUE;
}

static gboolean menu_activation(GSignalInvocationHint *hint, guint count,
        const GValue *values, gpointer data) {
    (void)hint;
    (void)count;
    (void)values;
    (void)data;
    GList *windows = gtk_window_list_toplevels();
    for (GList *item = windows; item; item = item->next)
        g_object_ref(item->data);
    for (GList *item = windows; item; item = item->next) {
        Header *header = g_object_get_data(G_OBJECT(item->data), "norvi-header");
        if (!header)
            continue;
        g_auto(HeaderCall) call = header_call(header);
        if (header_call_live(&call) && gtk_widget_get_mapped(call.window)) {
            prepare_chrome(header->bus, -1);
            break;
        }
    }
    g_list_free_full(windows, g_object_unref);
    return TRUE;
}

/* Smooth wheel scrolling in documents.
 *
 * A wheel click reaches GTK as one discrete GDK_SCROLL_UP/DOWN/LEFT/RIGHT,
 * which LibreOffice turns into a jump of three lines. LibreOffice already
 * handles GDK_SCROLL_SMOOTH deltas (the touchpad path): it sums them, scales
 * by 120 and carries the fraction of a line it could not scroll. So a click is
 * replayed here as a short run of smooth events that add up to exactly one
 * click. Only plain wheel clicks over a document of a header-managed window are
 * taken. Ctrl, Shift, Alt and Super clicks (zoom, sideways scrolling), every
 * smooth or touchpad event, the ribbon, the sidebar and dialogs pass through
 * untouched, and nothing is taken when the document cannot be located. */
/* One click is spent over this long. NORVI_OFFICE_SCROLL_MS (60 to 2000) lets a
 * lab stretch it to sample the motion; users keep the default. */
static gint64 scroll_duration_us = 180 * 1000;
#define SCROLL_MODS (GDK_CONTROL_MASK | GDK_SHIFT_MASK | GDK_MOD1_MASK | GDK_SUPER_MASK | GDK_META_MASK)

typedef struct {
    GtkWidget *toplevel;
    GdkWindow *window;
    GdkDevice *device;
    ScrollAxis horizontal, vertical;
    gdouble x, y, x_root, y_root;
    guint state;
    guint32 time;
    gint64 time_at;
    guint tick;
    ChromeRect document;
    gint64 document_at;
} SmoothScroll;
static SmoothScroll smooth_scroll;

static gboolean scroll_document_role(AtkRole role) {
    return role == ATK_ROLE_DOCUMENT_TEXT || role == ATK_ROLE_DOCUMENT_SPREADSHEET ||
        role == ATK_ROLE_DOCUMENT_PRESENTATION || role == ATK_ROLE_DOCUMENT_FRAME;
}

/* Chrome containers only; stops at the document and never walks into it. */
static gboolean scroll_find_document(HeaderCall *call, AtkObject *object, guint depth, ChromeRect *rect) {
    if (!header_call_live(call))
        return FALSE;
    AtkRole role = atk_object_get_role(object);
    if (!header_call_live(call))
        return FALSE;
    if (scroll_document_role(role))
        return chrome_rect(call, object, rect);
    if (depth >= 7 || (role != ATK_ROLE_FRAME && role != ATK_ROLE_PANEL && role != ATK_ROLE_FILLER &&
            role != ATK_ROLE_ROOT_PANE && role != ATK_ROLE_SPLIT_PANE && role != ATK_ROLE_LAYERED_PANE))
        return FALSE;
    gint children = atk_object_get_n_accessible_children(object);
    if (!header_call_live(call) || children < 0 || children > 64)
        return FALSE;
    for (gint i = 0; header_call_live(call) && i < children; i++) {
        AtkObject *child = atk_object_ref_accessible_child(object, i);
        if (!child)
            continue;
        gboolean found = scroll_find_document(call, child, depth + 1, rect);
        g_object_unref(child);
        if (found)
            return TRUE;
    }
    return FALSE;
}

static void scroll_stop(void) {
    if (smooth_scroll.tick && smooth_scroll.toplevel)
        gtk_widget_remove_tick_callback(smooth_scroll.toplevel, smooth_scroll.tick);
    smooth_scroll.tick = 0;
    if (smooth_scroll.toplevel)
        g_object_remove_weak_pointer(G_OBJECT(smooth_scroll.toplevel), (gpointer *)&smooth_scroll.toplevel);
    smooth_scroll.toplevel = NULL;
    g_clear_object(&smooth_scroll.window);
    g_clear_object(&smooth_scroll.device);
    scroll_axis_clear(&smooth_scroll.horizontal);
    scroll_axis_clear(&smooth_scroll.vertical);
}

static void scroll_emit(gint units_x, gint units_y) {
    if (!units_x && !units_y)
        return;
    GdkEvent *event = gdk_event_new(GDK_SCROLL);
    event->scroll.window = g_object_ref(smooth_scroll.window);
    event->scroll.send_event = TRUE;
    event->scroll.time = smooth_scroll.time + (guint32)((g_get_monotonic_time() - smooth_scroll.time_at) / 1000);
    event->scroll.x = smooth_scroll.x;
    event->scroll.y = smooth_scroll.y;
    event->scroll.x_root = smooth_scroll.x_root;
    event->scroll.y_root = smooth_scroll.y_root;
    event->scroll.state = smooth_scroll.state;
    event->scroll.direction = GDK_SCROLL_SMOOTH;
    /* LibreOffice truncates delta * 120 to a whole number; the quarter unit
     * keeps 40/120 from landing on 39.999 and losing a unit on every notch. */
    event->scroll.delta_x = units_x ? (units_x + (units_x < 0 ? -0.25 : 0.25)) / SCROLL_UNITS_PER_NOTCH : 0;
    event->scroll.delta_y = units_y ? (units_y + (units_y < 0 ? -0.25 : 0.25)) / SCROLL_UNITS_PER_NOTCH : 0;
    gdk_event_set_device(event, smooth_scroll.device);
    gtk_main_do_event(event);
    gdk_event_free(event);
}

static gboolean scroll_tick(GtkWidget *widget, GdkFrameClock *clock, gpointer data) {
    (void)widget;
    (void)data;
    if (!smooth_scroll.window || gdk_window_is_destroyed(smooth_scroll.window)) {
        smooth_scroll.tick = 0; /* the callback is removed by returning */
        scroll_stop();
        return G_SOURCE_REMOVE;
    }
    gint64 now = gdk_frame_clock_get_frame_time(clock);
    gint x = scroll_axis_step(&smooth_scroll.horizontal, now, scroll_duration_us);
    gint y = scroll_axis_step(&smooth_scroll.vertical, now, scroll_duration_us);
    scroll_emit(x, y);
    if (!smooth_scroll.window || (!scroll_axis_busy(&smooth_scroll.horizontal) && !scroll_axis_busy(&smooth_scroll.vertical))) {
        smooth_scroll.tick = 0; /* the callback is removed by returning */
        scroll_stop();
        return G_SOURCE_REMOVE;
    }
    return G_SOURCE_CONTINUE;
}

/* Is the point (window coordinates of the toplevel) over the document canvas? */
static gboolean scroll_over_document(GtkWidget *toplevel, gdouble x, gdouble y) {
    Header *header = g_object_get_data(G_OBJECT(toplevel), "norvi-header");
    if (!header)
        return FALSE;
    gint64 now = g_get_monotonic_time();
    if (smooth_scroll.toplevel != toplevel || now - smooth_scroll.document_at > 300000 ||
            smooth_scroll.document.width <= 0) {
        g_auto(HeaderCall) call = header_call(header);
        ChromeRect rect = {0};
        AtkObject *accessible = header_call_live(&call) ? gtk_widget_get_accessible(call.window) : NULL;
        g_autoptr(GObject) owner = accessible ? G_OBJECT(g_object_ref(accessible)) : NULL;
        gboolean found = owner && scroll_find_document(&call, ATK_OBJECT(owner), 0, &rect);
        smooth_scroll.document = found ? rect : (ChromeRect){0};
        smooth_scroll.document_at = now;
    }
    ChromeRect box = smooth_scroll.document;
    return box.width > 0 && x >= box.x && x < box.x + box.width && y >= box.y && y < box.y + box.height;
}

/* On Wayland every wheel click arrives twice with one timestamp: a discrete
 * GDK_SCROLL_UP/DOWN/LEFT/RIGHT for the toplevel, then a GDK_SCROLL_SMOOTH twin
 * (delta of 1.0 per click) for the frame's event box. LibreOffice acts on the
 * twin. A touchpad sends only smooth events. So the discrete half is only noted,
 * and the twin that follows it is the click that gets replayed. */
static gint scroll_units(gdouble delta) {
    gdouble units = delta * SCROLL_UNITS_PER_NOTCH;
    return (gint)(units + (units < 0 ? -0.5 : 0.5));
}

static guint32 scroll_click_time;
static gint64 scroll_click_at;

static gboolean scroll_take(GdkEvent *event) {
    GdkEventScroll *scroll = &event->scroll;
    if (scroll->send_event)
        return FALSE;
    if (scroll->direction != GDK_SCROLL_SMOOTH) {
        scroll_click_time = scroll->time;
        scroll_click_at = g_get_monotonic_time();
        return FALSE;
    }
    if (!scroll_click_at || scroll->time != scroll_click_time ||
            g_get_monotonic_time() - scroll_click_at > 50000 || (scroll->state & SCROLL_MODS) ||
            !scroll->window || gdk_window_is_destroyed(scroll->window))
        return FALSE;
    scroll_click_at = 0;
    gint units_x = scroll_units(scroll->delta_x);
    gint units_y = scroll_units(scroll->delta_y);
    if (!units_x && !units_y)
        return FALSE;
    gboolean animations = TRUE;
    g_object_get(gtk_settings_get_default(), "gtk-enable-animations", &animations, NULL);
    GtkWidget *widget = gtk_get_event_widget(event);
    GtkWidget *toplevel = widget ? gtk_widget_get_toplevel(widget) : NULL;
    /* LibreOffice's frame surface only: a GTK list, entry or scrolled window inside
     * a dialog or panel is another widget, and a dialog has no header. */
    if (!animations || !widget || !GTK_IS_EVENT_BOX(widget) || !toplevel || !GTK_IS_WINDOW(toplevel) ||
            !g_object_get_data(G_OBJECT(toplevel), "norvi-header"))
        return FALSE;
    gdouble x = scroll->x, y = scroll->y;
    GdkWindow *top = gtk_widget_get_window(toplevel), *surface = scroll->window;
    while (surface && surface != top) {
        gdk_window_coords_to_parent(surface, x, y, &x, &y);
        surface = gdk_window_get_parent(surface);
    }
    if (surface != top || !scroll_over_document(toplevel, x, y)) {
        g_debug("wheel click passed: %.0f,%.0f is not over a located document", x, y);
        return FALSE;
    }
    if (smooth_scroll.toplevel && (smooth_scroll.toplevel != toplevel || smooth_scroll.window != scroll->window))
        scroll_stop();
    if (!smooth_scroll.toplevel) {
        scroll_stop(); /* drops anything left by a window that has gone */
        smooth_scroll.toplevel = toplevel;
        g_object_add_weak_pointer(G_OBJECT(toplevel), (gpointer *)&smooth_scroll.toplevel);
        g_clear_object(&smooth_scroll.window);
        smooth_scroll.window = g_object_ref(scroll->window);
        smooth_scroll.tick = gtk_widget_add_tick_callback(toplevel, scroll_tick, NULL, NULL);
    }
    g_clear_object(&smooth_scroll.device);
    smooth_scroll.device = gdk_event_get_device(event) ? g_object_ref(gdk_event_get_device(event)) : NULL;
    if (!smooth_scroll.device) {
        scroll_stop();
        return FALSE;
    }
    smooth_scroll.x = scroll->x;
    smooth_scroll.y = scroll->y;
    smooth_scroll.x_root = scroll->x_root;
    smooth_scroll.y_root = scroll->y_root;
    smooth_scroll.state = scroll->state;
    smooth_scroll.time = scroll->time;
    smooth_scroll.time_at = g_get_monotonic_time();
    if (units_x)
        scroll_axis_add(&smooth_scroll.horizontal, smooth_scroll.time_at, units_x);
    if (units_y)
        scroll_axis_add(&smooth_scroll.vertical, smooth_scroll.time_at, units_y);
    g_debug("wheel click smoothed (%d,%d units)", units_x, units_y);
    return TRUE;
}

static gboolean smooth_scroll_enabled;

static void scroll_event_handler(GdkEvent *event, gpointer data);

/* GTK installs its own event handler after modules initialise, so ours goes in
 * when the first Office window is set up. It passes every event it does not
 * take straight to gtk_main_do_event. */
static void scroll_install(void) {
    static gboolean installed;
    if (installed || !smooth_scroll_enabled)
        return;
    installed = TRUE;
    gdk_event_handler_set(scroll_event_handler, NULL, NULL);
}

static void scroll_event_handler(GdkEvent *event, gpointer data) {
    (void)data;
    if (event->type == GDK_SCROLL && scroll_take(event))
        return;
    gtk_main_do_event(event);
}

/* Naming a file in a Save dialog.
 *
 * The dialog opens with its Name field ready for typing. A click on a folder,
 * a place or the file type moves the keyboard focus there, and GTK then sends
 * the next letters to its file search instead of the name. In a Save dialog,
 * text typed outside a text field continues the name. Open and folder dialogs
 * keep GTK's search, as do the search field itself and every shortcut. */
static gboolean (*save_name_next)(GtkWidget *dialog, GdkEventKey *event);

static void save_name_find(GtkWidget *widget, gpointer data) {
    GtkWidget **found = data;
    if (*found)
        return;
    if (g_strcmp0(G_OBJECT_TYPE_NAME(widget), "GtkFileChooserEntry") == 0) {
        if (gtk_widget_get_mapped(widget) && gtk_widget_is_sensitive(widget))
            *found = widget;
    } else if (GTK_IS_CONTAINER(widget)) {
        gtk_container_forall(GTK_CONTAINER(widget), save_name_find, data);
    }
}

static gboolean save_name_text(const GdkEventKey *event) {
    /* Shift and AltGr write characters; the other modifiers make shortcuts. */
    if (event->state & (GDK_CONTROL_MASK | GDK_MOD1_MASK | GDK_SUPER_MASK | GDK_HYPER_MASK | GDK_META_MASK))
        return FALSE;
    /* Accents start as a dead key or Compose. Space stays with the focused control. */
    return g_unichar_isgraph(gdk_keyval_to_unicode(event->keyval)) || event->keyval == GDK_KEY_Multi_key ||
        (event->keyval >= GDK_KEY_dead_grave && event->keyval <= GDK_KEY_dead_greek);
}

static gboolean save_name_key(GtkWidget *dialog, GdkEventKey *event) {
    if (gtk_file_chooser_get_action(GTK_FILE_CHOOSER(dialog)) == GTK_FILE_CHOOSER_ACTION_SAVE &&
            !GTK_IS_EDITABLE(gtk_window_get_focus(GTK_WINDOW(dialog))) && save_name_text(event)) {
        GtkWidget *name = NULL;
        gtk_container_forall(GTK_CONTAINER(dialog), save_name_find, &name);
        /* Keep the field's own selection: a suggested name is selected, so typing replaces it, and
         * a half-typed one continues at its cursor. */
        if (name)
            gtk_entry_grab_focus_without_selecting(GTK_ENTRY(name));
    }
    return save_name_next(dialog, event);
}

static void save_name_install(void) {
    if (save_name_next)
        return;
    GtkWidgetClass *dialogs = g_type_class_ref(GTK_TYPE_FILE_CHOOSER_DIALOG);
    save_name_next = dialogs->key_press_event;
    dialogs->key_press_event = save_name_key;
}

G_MODULE_EXPORT void gtk_module_init(gint *argc, gchar ***argv) {
    (void)argc;
    (void)argv;
    const char *root = g_getenv("NORVI_OFFICE_TEST_DIR");
    const char *session = g_getenv("NORVI_OFFICE_SESSION_DIR");
    token = g_getenv("NORVI_OFFICE_HEADER_TOKEN");
    if ((!root && !session) || !token || strlen(token) < 32)
        return;
    gchar *config = root ? g_build_filename(root, "config", NULL) : NULL;
    gboolean isolated = root && g_strcmp0(config, g_getenv("XDG_CONFIG_HOME")) == 0;
    g_free(config);
    gchar *marker = session ? g_build_filename(session, "native-session.json", NULL) : NULL;
    gboolean desktop = marker && g_file_test(marker, G_FILE_TEST_IS_REGULAR);
    g_free(marker);
    if (!isolated && !desktop)
        return;
    native_desktop = desktop && !isolated;
    client_glass = FALSE;
    broker_name = g_getenv("NORVI_OFFICE_HEADER_BUS");
    if (!broker_name)
        broker_name = "dev.norvi.OfficeHeader";
    if (!g_dbus_is_name(broker_name) || broker_name[0] == ':')
        return;
    interface_settings = g_settings_new("org.gnome.desktop.interface");
    contrast_settings = g_settings_new("org.gnome.desktop.a11y.interface");
    const char *schemas = g_getenv("NORVI_OFFICE_POPUP_SCHEMAS");
    if (schemas) {
        GSettingsSchemaSource *source = g_settings_schema_source_new_from_directory(schemas,
            g_settings_schema_source_get_default(), FALSE, NULL);
        if (source) {
            GSettingsSchema *schema = g_settings_schema_source_lookup(source,
                "org.gnome.shell.extensions.blur-my-shell.popup", FALSE);
            if (schema) {
                popup_settings = g_settings_new_full(schema, NULL, NULL);
                g_settings_schema_unref(schema);
            }
            g_settings_schema_source_unref(source);
        }
    }
    GtkCssProvider *css = gtk_css_provider_new();
    gtk_css_provider_load_from_data(css,
        "headerbar.norvi-office-header { background-image: none; background-color: @theme_bg_color;"
        " box-shadow: none; border: 0; margin: 0; }"
        ".norvi-header-menu { background-image: none; background-color: @theme_bg_color;"
        " color: @theme_fg_color; border-radius: 20px; padding: 6px; }"
        ".norvi-office-header button.flat, .norvi-header-menu menuitem {"
        " transition: background-color 110ms ease-out; }"
        ".norvi-office-header button.flat:hover, .norvi-header-menu menuitem:hover {"
        " background-color: alpha(@theme_fg_color, 0.11); }"
        ".norvi-header-menu menuitem { border-radius: 8px; padding: 6px 10px; }"
        ".norvi-header-menu.norvi-blurred-menu { background-color: rgba(45,45,50,0.88); color: white; }"
        "window.norvi-header-popup, window.norvi-header-popup.background { background-color: transparent; }",
        -1, NULL);
    gtk_style_context_add_provider_for_screen(gdk_screen_get_default(), GTK_STYLE_PROVIDER(css),
        GTK_STYLE_PROVIDER_PRIORITY_USER + 1);
    g_object_unref(css);
    /* The suite stylesheet restyles the native controls LibreOffice draws
     * through GTK. It is launch-scoped: no theme or system file is replaced. */
    const char *sheet = g_getenv("NORVI_OFFICE_STYLE");
    if (sheet && g_file_test(sheet, G_FILE_TEST_IS_REGULAR)) {
        GtkCssProvider *suite = gtk_css_provider_new();
        if (gtk_css_provider_load_from_path(suite, sheet, NULL)) {
            gtk_style_context_add_provider_for_screen(gdk_screen_get_default(),
                GTK_STYLE_PROVIDER(suite), GTK_STYLE_PROVIDER_PRIORITY_USER + 2);
            accent_install(interface_settings, sheet);
        }
        g_object_unref(suite);
    }
    g_type_class_ref(GTK_TYPE_WIDGET);
    g_type_class_ref(GTK_TYPE_MENU_ITEM);
    g_signal_add_emission_hook(g_signal_lookup("event", GTK_TYPE_WIDGET), 0, chrome_input, NULL, NULL);
    g_signal_add_emission_hook(g_signal_lookup("activate", GTK_TYPE_MENU_ITEM), 0, menu_activation, NULL, NULL);
    const char *scroll_ms = g_getenv("NORVI_OFFICE_SCROLL_MS");
    if (scroll_ms) {
        gint64 ms = g_ascii_strtoll(scroll_ms, NULL, 10);
        if (ms >= 60 && ms <= 2000)
            scroll_duration_us = ms * 1000;
    }
    smooth_scroll_enabled = g_strcmp0(g_getenv("NORVI_OFFICE_SMOOTH_SCROLL"), "0") != 0;
    g_type_class_ref(GTK_TYPE_CONTAINER);
    g_signal_add_emission_hook(g_signal_lookup("add", GTK_TYPE_CONTAINER), 0, child_added, NULL, NULL);
}
