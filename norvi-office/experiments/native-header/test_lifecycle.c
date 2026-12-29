#include "header.c"
#include <gtk/gtk-a11y.h>
#define G_SETTINGS_ENABLE_BACKEND
#include <gio/gsettingsbackend.h>

typedef struct { GtkWindowAccessible parent; } ClosingAccessible;
typedef struct { GtkWindowAccessibleClass parent; } ClosingAccessibleClass;
typedef struct { GtkWindow parent; } ClosingWindow;
typedef struct { GtkWindowClass parent; } ClosingWindowClass;

static gboolean close_on_states;
static guint state_hits, menu_hits, sensitivity_hits, timer_hits;
static guint focus_hits;
static gboolean close_menu_armed;
static gboolean destroy_pumps_context;
static guint destroy_pump_hits;

G_DEFINE_TYPE(ClosingAccessible, closing_accessible, GTK_TYPE_WINDOW_ACCESSIBLE)
G_DEFINE_TYPE(ClosingWindow, closing_window, GTK_TYPE_WINDOW)

static void close_owner(GtkWidget *window) {
    gtk_widget_destroy(window);
    /* Release ownership while the originating callback is still on-stack. */
    g_object_set_data(G_OBJECT(window), "norvi-header", NULL);
}

static AtkStateSet *closing_states(AtkObject *object) {
    if (close_on_states) {
        close_on_states = FALSE;
        state_hits++;
        GtkWidget *window = gtk_accessible_get_widget(GTK_ACCESSIBLE(object));
        g_assert_nonnull(window);
        close_owner(window);
        AtkStateSet *states = atk_state_set_new();
        atk_state_set_add_state(states, ATK_STATE_VISIBLE);
        atk_state_set_add_state(states, ATK_STATE_SHOWING);
        return states;
    }
    return ATK_OBJECT_CLASS(closing_accessible_parent_class)->ref_state_set(object);
}

static void closing_accessible_class_init(ClosingAccessibleClass *klass) {
    ATK_OBJECT_CLASS(klass)->ref_state_set = closing_states;
}
static void closing_accessible_init(ClosingAccessible *self) { (void)self; }
static void closing_window_class_init(ClosingWindowClass *klass) {
    gtk_widget_class_set_accessible_type(GTK_WIDGET_CLASS(klass), closing_accessible_get_type());
}
static void closing_window_init(ClosingWindow *self) { (void)self; }

static void pump_before_destroy(GtkWidget *widget, gpointer data) {
    (void)widget;
    (void)data;
    if (!destroy_pumps_context)
        return;
    destroy_pumps_context = FALSE;
    destroy_pump_hits++;
    for (guint i = 0; i < 64 && g_main_context_iteration(NULL, FALSE); i++) {}
}

static Header *fixture(GtkWidget **owned) {
    GtkWidget *window = g_object_ref_sink(g_object_new(closing_window_get_type(), NULL));
    gtk_window_set_default_size(GTK_WINDOW(window), 640, 480);
    Header *header = g_new0(Header, 1);
    header->refs = 1;
    header->identity = g_uuid_string_random();
    header->window = window;
    header->cancel = g_cancellable_new();
    header->bar = gtk_header_bar_new();
    gtk_window_set_titlebar(GTK_WINDOW(window), header->bar);
    header->menu = header_menu_new();
    gtk_header_bar_pack_end(GTK_HEADER_BAR(header->bar), header->menu);
    for (guint i = 0; i < G_N_ELEMENTS(header->buttons); i++) {
        header->buttons[i] = gtk_button_new();
        gtk_header_bar_pack_start(GTK_HEADER_BAR(header->bar), header->buttons[i]);
    }
    g_object_set_data_full(G_OBJECT(window), "norvi-header", header, header_unref);
    g_signal_connect(window, "destroy", G_CALLBACK(pump_before_destroy), NULL);
    connect_header(window, "destroy", G_CALLBACK(destroyed), header, 0);
    gtk_widget_show_all(window);
    gtk_widget_realize(window);
    *owned = window;
    return header;
}

static void report_destroyed_during_atk(void) {
    GtkWidget *window;
    Header *header = fixture(&window);
    guint before = state_hits;
    close_on_states = TRUE;
    /* The production function measures before its Wayland transport gate.
     * Xvfb must enter ref_state_set, not silently return at window_handle(). */
    g_assert_false(report_native_geometry(header, NULL));
    g_assert_cmpuint(state_hits, ==, before + 1);
    g_assert_null(g_object_get_data(G_OBJECT(window), "norvi-header"));
    g_object_unref(window);
}

static gboolean refresh_from_timer(gpointer data) {
    timer_hits++;
    close_on_states = TRUE;
    return refresh(data);
}

static void timer_destroyed_during_atk(void) {
    GtkWidget *window;
    Header *header = fixture(&window);
    guint before = state_hits;
    guint timers_before = timer_hits;
    start_header_timer(header, 1, refresh_from_timer);
    guint timer = header->timer;
    close_on_states = FALSE;
    gint64 deadline = g_get_monotonic_time() + G_TIME_SPAN_SECOND;
    while (state_hits == before && g_get_monotonic_time() < deadline)
        g_main_context_iteration(NULL, FALSE);
    g_assert_cmpuint(state_hits, ==, before + 1);
    g_assert_cmpuint(timer_hits, ==, timers_before + 1);
    g_assert_null(g_main_context_find_source_by_id(NULL, timer));
    g_assert_null(g_object_get_data(G_OBJECT(window), "norvi-header"));
    g_object_unref(window);
}

static gboolean refresh_counted(gpointer data) {
    timer_hits++;
    return refresh(data);
}

static void earlier_destroy_handler_removes_timer(void) {
    GtkWidget *window;
    Header *header = fixture(&window);
    guint before = timer_hits, pumps_before = destroy_pump_hits;
    start_header_timer(header, 0, refresh_counted);
    guint timer = header->timer;
    destroy_pumps_context = TRUE;
    gtk_widget_destroy(window);
    g_assert_cmpuint(destroy_pump_hits, ==, pumps_before + 1);
    g_assert_cmpuint(timer_hits, ==, before + 1);
    g_assert_cmpuint(header->timer, ==, 0);
    g_assert_null(g_main_context_find_source_by_id(NULL, timer));
    g_object_set_data(G_OBJECT(window), "norvi-header", NULL);
    g_object_unref(window);
}

static void close_during_menu(GObject *object, GParamSpec *property, gpointer data) {
    (void)object;
    (void)property;
    if (close_menu_armed) {
        close_menu_armed = FALSE;
        menu_hits++;
        close_owner(data);
    }
}

static void menu_install_destroys_window(void) {
    GtkWidget *window;
    Header *header = fixture(&window);
    GMenu *model = g_menu_new();
    g_menu_append(model, "Fixture", "win.fixture");
    GSimpleActionGroup *actions = g_simple_action_group_new();
    GSimpleAction *action = g_simple_action_new("fixture", NULL);
    g_action_map_add_action(G_ACTION_MAP(actions), G_ACTION(action));
    g_object_unref(action);
    GdkWindow *surface = gtk_widget_get_window(window);
    g_object_set_data_full(G_OBJECT(surface), "g-lo-menubar", model, g_object_unref);
    g_object_set_data_full(G_OBJECT(surface), "g-lo-action-group", actions, g_object_unref);
    guint before = menu_hits;
    close_menu_armed = TRUE;
    g_signal_connect(header->menu, "notify::menu-model", G_CALLBACK(close_during_menu), window);
    g_assert_false(refresh(header));
    g_assert_cmpuint(menu_hits, >=, before + 1);
    g_assert_null(g_object_get_data(G_OBJECT(window), "norvi-header"));
    g_object_unref(window);
}

static void close_when_enabled(GObject *object, GParamSpec *property, gpointer data) {
    (void)property;
    if (gtk_widget_get_sensitive(GTK_WIDGET(object))) {
        sensitivity_hits++;
        close_owner(data);
    }
}

static void async_description_destroys_window(void) {
    GtkWidget *window;
    Header *header = fixture(&window);
    guint before = sensitivity_hits;
    disable_actions(header); /* as a new header starts */
    g_signal_connect(header->buttons[0], "notify::sensitive", G_CALLBACK(close_when_enabled), window);
    GVariantBuilder builder;
    g_variant_builder_init(&builder, G_VARIANT_TYPE("a{sb}"));
    for (guint i = 0; i < G_N_ELEMENTS(commands); i++)
        g_variant_builder_add(&builder, "{sb}", commands[i], TRUE);
    GVariant *states = g_variant_ref_sink(g_variant_builder_end(&builder));
    apply_description(header, states);
    g_variant_unref(states);
    g_assert_cmpuint(sensitivity_hits, ==, before + 1);
    g_assert_null(g_object_get_data(G_OBJECT(window), "norvi-header"));
    g_object_unref(window);
}

static void close_during_focus(GObject *object, GParamSpec *property, gpointer data) {
    (void)object;
    (void)property;
    focus_hits++;
    close_owner(data);
}

static void focus_handoff_destroys_window(void) {
    GtkWidget *window;
    Header *header = fixture(&window);
    GtkWidget *client = gtk_fixed_new();
    gtk_container_add(GTK_CONTAINER(window), client);
    gtk_widget_show(client);
    gtk_window_set_focus(GTK_WINDOW(window), header->buttons[0]);
    g_signal_connect(client, "notify::can-focus", G_CALLBACK(close_during_focus), window);
    guint before = focus_hits;
    GdkEventKey event = {.keyval = GDK_KEY_F6};
    g_assert_true(header_key(window, &event, header));
    g_assert_cmpuint(focus_hits, ==, before + 1);
    g_assert_null(g_object_get_data(G_OBJECT(window), "norvi-header"));
    g_object_unref(window);
}

static GtkWidget *fixture_popup(Header *header) {
    GtkWidget *popup = g_object_ref_sink(gtk_menu_new());
    gtk_menu_shell_append(GTK_MENU_SHELL(popup), gtk_menu_item_new_with_label("Fixture item"));
    gtk_widget_show_all(popup);
    gtk_widget_hide(popup);
    gtk_menu_button_set_popup(GTK_MENU_BUTTON(header->menu), popup);
    gtk_widget_set_sensitive(header->menu, TRUE);
    return popup;
}

static void programmatic_menu_toggle_closes_popup(void) {
    GtkWidget *window;
    Header *header = fixture(&window);
    GtkWidget *popup = fixture_popup(header);
    g_assert_true(header_menu_anchor_live((NorviHeaderMenuButton *)header->menu));
    /* GTK documents a nullable trigger event but warns for ATK/programmatic
     * activation without one. That warning is not an invalid anchor. GTK logs
     * it as a structured message, which g_test_expect_message() cannot see,
     * so it is left to print. */
    gtk_button_clicked(GTK_BUTTON(header->menu));
    g_assert_true(gtk_toggle_button_get_active(GTK_TOGGLE_BUTTON(header->menu)));
    g_assert_true(gtk_widget_get_visible(popup));
    gtk_button_clicked(GTK_BUTTON(header->menu));
    g_assert_false(gtk_toggle_button_get_active(GTK_TOGGLE_BUTTON(header->menu)));
    g_assert_false(gtk_widget_get_visible(popup));
    close_owner(window);
    g_object_unref(popup);
    g_object_unref(window);
}

static guint queued_menu_hits, state_close_hits, anchor_close_hits;
static gboolean state_close_armed, anchor_close_armed;

static gboolean queued_menu_click(gpointer data) {
    GtkWidget *button = data;
    GtkWidget *top = gtk_widget_get_toplevel(button);
    queued_menu_hits++;
    g_assert_true(GTK_IS_WINDOW(top));
    g_assert_true(gtk_widget_in_destruction(top));
    g_assert_false(gtk_widget_get_realized(top));
    /* Catch the actual dangerous interval before the child is disposed and
     * clears its popup. A fully disposed button would be a false-pass fixture. */
    g_assert_nonnull(gtk_menu_button_get_popup(GTK_MENU_BUTTON(button)));
    gtk_button_clicked(GTK_BUTTON(button));
    g_assert_false(gtk_toggle_button_get_active(GTK_TOGGLE_BUTTON(button)));
    return G_SOURCE_REMOVE;
}

static void queued_menu_click_during_owner_teardown(void) {
    GtkWidget *window;
    Header *header = fixture(&window);
    GtkWidget *popup = fixture_popup(header);
    guint before = queued_menu_hits, pumps_before = destroy_pump_hits;
    g_idle_add_full(G_PRIORITY_DEFAULT, queued_menu_click, g_object_ref(header->menu), g_object_unref);
    destroy_pumps_context = TRUE;
    close_owner(window);
    g_assert_cmpuint(queued_menu_hits, ==, before + 1);
    g_assert_cmpuint(destroy_pump_hits, ==, pumps_before + 1);
    g_assert_false(gtk_widget_get_visible(popup));
    g_object_unref(popup);
    g_object_unref(window);
}

static void close_on_checked(GtkWidget *button, GtkStateFlags previous, gpointer data) {
    (void)previous;
    if (state_close_armed && (gtk_widget_get_state_flags(button) & GTK_STATE_FLAG_CHECKED)) {
        state_close_armed = FALSE;
        state_close_hits++;
        close_owner(data);
    }
}

static void menu_toggle_state_closes_owner(void) {
    GtkWidget *window;
    Header *header = fixture(&window);
    GtkWidget *popup = fixture_popup(header);
    GtkWidget *button = g_object_ref(header->menu);
    guint before = state_close_hits;
    state_close_armed = TRUE;
    g_signal_connect(button, "state-flags-changed", G_CALLBACK(close_on_checked), window);
    gtk_button_clicked(GTK_BUTTON(button));
    g_assert_cmpuint(state_close_hits, ==, before + 1);
    g_assert_false(gtk_toggle_button_get_active(GTK_TOGGLE_BUTTON(button)));
    g_assert_false(gtk_widget_get_visible(popup));
    g_object_unref(button);
    g_object_unref(popup);
    g_object_unref(window);
}

static void close_on_anchor(GObject *object, GParamSpec *property, gpointer data) {
    (void)object;
    (void)property;
    if (anchor_close_armed) {
        anchor_close_armed = FALSE;
        anchor_close_hits++;
        close_owner(data);
    }
}

static void menu_anchor_notification_closes_owner(void) {
    GtkWidget *window;
    Header *header = fixture(&window);
    GtkWidget *popup = fixture_popup(header);
    GtkWidget *button = g_object_ref(header->menu);
    guint before = anchor_close_hits;
    anchor_close_armed = TRUE;
    g_signal_connect(popup, "notify::anchor-hints", G_CALLBACK(close_on_anchor), window);
    gtk_button_clicked(GTK_BUTTON(button));
    g_assert_cmpuint(anchor_close_hits, ==, before + 1);
    g_assert_false(gtk_toggle_button_get_active(GTK_TOGGLE_BUTTON(button)));
    g_assert_false(gtk_widget_get_visible(popup));
    g_object_unref(button);
    g_object_unref(popup);
    g_object_unref(window);
}

static gchar *background(GtkWidget *widget) {
    GdkRGBA *color = NULL;
    gtk_style_context_get(gtk_widget_get_style_context(widget), GTK_STATE_FLAG_NORMAL,
                          "background-color", &color, NULL);
    gchar *text = g_strdup_printf("#%02x%02x%02x", (int)(color->red * 255 + .5),
                                  (int)(color->green * 255 + .5), (int)(color->blue * 255 + .5));
    gdk_rgba_free(color);
    return text;
}

/* A shown widget restyles on the next frame, so allow a few. */
static void assert_background(GtkWidget *widget, const char *expected) {
    gchar *actual = NULL;
    for (int attempt = 0; attempt < 100; attempt++) {
        while (g_main_context_iteration(NULL, FALSE)) {}
        g_free(actual);
        actual = background(widget);
        if (g_strcmp0(actual, expected) == 0)
            break;
        g_usleep(10000);
    }
    g_assert_cmpstr(actual, ==, expected);
    g_free(actual);
}

static void count_style_update(GtkWidget *widget, gpointer data) {
    (void)widget;
    (*(guint *)data)++;
}

static void destroy_parent_on_update(GtkWidget *widget, gpointer data) {
    (void)data;
    GtkWidget *parent = gtk_widget_get_parent(widget);
    if (parent)
        gtk_widget_destroy(parent);
}

/* The suite's accent follows the desktop setting at start and when it changes. */
static void accent_follows_desktop_setting(void) {
    GSettingsSchemaSource *source = g_settings_schema_source_get_default();
    g_assert_nonnull(source);
    GSettingsSchema *schema = g_settings_schema_source_lookup(source, "org.gnome.desktop.interface", TRUE);
    g_assert_nonnull(schema);
    g_assert_true(g_settings_schema_has_key(schema, "accent-color"));
    g_settings_schema_unref(schema);
    GSettingsBackend *backend = g_memory_settings_backend_new();
    GSettings *settings = g_settings_new_with_backend("org.gnome.desktop.interface", backend);
    g_assert_true(g_settings_set_string(settings, "accent-color", "orange"));
    gchar *folder = g_path_get_dirname(__FILE__);
    gchar *sheet = g_build_filename(folder, "office.css", NULL);
    GtkCssProvider *suite = gtk_css_provider_new();
    g_assert_true(gtk_css_provider_load_from_path(suite, sheet, NULL));
    GdkScreen *screen = gdk_screen_get_default();
    gtk_style_context_add_provider_for_screen(screen, GTK_STYLE_PROVIDER(suite), GTK_STYLE_PROVIDER_PRIORITY_USER + 2);
    GtkWidget *window = gtk_window_new(GTK_WINDOW_TOPLEVEL);
    GtkWidget *button = gtk_button_new_with_label("OK");
    gtk_style_context_add_class(gtk_widget_get_style_context(button), "default");
    gtk_container_add(GTK_CONTAINER(window), button);
    /* Only realized widgets are told; destruction unrealizes. */
    gtk_widget_show_all(window);
    assert_background(button, "#7456c3");
    guint updates = 0;
    /* LibreOffice listens on a widget inside the frame, not on the window. */
    g_signal_connect(button, "style-updated", G_CALLBACK(count_style_update), &updates);
    accent_install(settings, sheet);
    assert_background(button, "#ed5b00");
    updates = 0;
    g_assert_true(g_settings_set_string(settings, "accent-color", "blue"));
    assert_background(button, "#3584e4");
    /* LibreOffice re-reads its painted colours only when that widget reports this. */
    g_assert_cmpuint(updates, >=, 1);
    /* A handler that destroys its parent while others wait must not leave
     * a container walking freed children; the destroyed sibling is skipped. */
    GtkWidget *other = gtk_window_new(GTK_WINDOW_TOPLEVEL);
    GtkWidget *box = gtk_box_new(GTK_ORIENTATION_HORIZONTAL, 0);
    GtkWidget *first = gtk_button_new(), *second = gtk_button_new();
    gtk_container_add(GTK_CONTAINER(box), first);
    gtk_container_add(GTK_CONTAINER(box), second);
    gtk_container_add(GTK_CONTAINER(other), box);
    gtk_widget_show_all(other);
    g_signal_connect(first, "style-updated", G_CALLBACK(destroy_parent_on_update), NULL);
    guint late = 0;
    g_signal_connect(second, "style-updated", G_CALLBACK(count_style_update), &late);
    g_assert_true(g_settings_set_string(settings, "accent-color", "purple"));
    assert_background(button, "#7456c3");
    g_assert_null(gtk_bin_get_child(GTK_BIN(other)));
    g_assert_cmpuint(late, ==, 0);
    gtk_widget_destroy(other);
    g_signal_handlers_disconnect_by_func(settings, accent_changed, NULL);
    gtk_style_context_remove_provider_for_screen(screen, GTK_STYLE_PROVIDER(accent_provider));
    gtk_style_context_remove_provider_for_screen(screen, GTK_STYLE_PROVIDER(suite));
    g_clear_object(&accent_provider);
    g_clear_pointer(&accent_directory, g_free);
    gtk_widget_destroy(window);
    g_object_unref(suite);
    g_object_unref(settings);
    g_object_unref(backend);
    g_free(sheet);
    g_free(folder);
}

/* A resize paints a frame per step: an opaque window must not measure or report its geometry while
 * drawing (each report wrote a receipt and asked the Shell, ~10 ms a frame on the desktop). */
static void opaque_draw_does_no_geometry_work(void) {
    GtkWidget *window;
    Header *header = fixture(&window);
    gboolean saved = native_desktop;
    native_desktop = TRUE;
    guint before = state_hits;
    close_on_states = TRUE;
    g_assert_false(client_glass);
    g_assert_false(chrome_draw(window, NULL, header));
    g_assert_cmpuint(state_hits, ==, before);
    g_assert_false(header->reporting);
    close_on_states = FALSE;
    native_desktop = saved;
    gtk_widget_destroy(window);
    g_object_unref(window);
}

static gdouble pump_until_shown(Header *header, guint milliseconds) {
    for (guint i = 0; i < milliseconds / 5 && (header->reveal_quiet || header->reveal_tick); i++) {
        while (g_main_context_iteration(NULL, FALSE)) {}
        g_usleep(5000);
    }
    return header->cover;
}

/* The body stays hidden while a document loads, and appears once it is painted. Nothing may leave it hidden. */
static void body_appears_when_the_document_is_painted(void) {
    GtkWidget *owned;
    Header *header = fixture(&owned);
    gtk_widget_hide(owned);
    GtkWidget *body = gtk_grid_new();
    gtk_container_add(GTK_CONTAINER(owned), body);
    reveal_install(header, body);
    g_assert_cmpfloat(header->cover, ==, 1);
    gtk_window_set_title(GTK_WINDOW(owned), "Plan.ods — LibreOffice Calc");
    gtk_widget_show_all(owned);
    gint64 start = g_get_monotonic_time();
    g_assert_cmpfloat(pump_until_shown(header, 4000), ==, 0);
    g_assert_cmpint(g_get_monotonic_time() - start, <, 1500000);
    g_assert_cmpuint(header->reveal_limit, ==, 0);
    gtk_widget_destroy(owned);
    g_object_unref(owned);
}

static void slow_load_shows_the_body_at_the_limit(void) {
    GtkWidget *owned;
    Header *header = fixture(&owned);
    gtk_widget_hide(owned);
    GtkWidget *body = gtk_grid_new();
    gtk_container_add(GTK_CONTAINER(owned), body);
    reveal_install(header, body);
    gtk_widget_show_all(owned);
    /* LibreOffice never gets to rest: only the limit is left. */
    g_clear_handle_id(&header->reveal_quiet, g_source_remove);
    gint64 start = g_get_monotonic_time();
    while (header->reveal_limit || header->reveal_tick) {
        g_assert_cmpint(g_get_monotonic_time() - start, <, 4000000);
        while (g_main_context_iteration(NULL, FALSE)) {}
        g_usleep(5000);
    }
    g_assert_cmpfloat(header->cover, ==, 0);
    g_assert_cmpint(g_get_monotonic_time() - start, >, 1500000);
    gtk_widget_destroy(owned);
    g_object_unref(owned);
}

static void closing_while_hidden_removes_the_timers(void) {
    GtkWidget *owned;
    Header *header = header_ref(fixture(&owned));
    gtk_widget_hide(owned);
    GtkWidget *body = gtk_grid_new();
    gtk_container_add(GTK_CONTAINER(owned), body);
    reveal_install(header, body);
    gtk_widget_show_all(owned);
    g_assert_cmpuint(header->reveal_quiet, !=, 0);
    gtk_widget_destroy(owned);
    g_assert_cmpuint(header->reveal_quiet, ==, 0);
    g_assert_cmpuint(header->reveal_limit, ==, 0);
    g_object_unref(owned);
    header_unref(header);
}

static void count_state_changes(GtkWidget *widget, GtkStateFlags flags, gpointer data) {
    (void)widget;
    (void)flags;
    (*(guint *)data)++;
}

/* The header asks for its buttons' state all the time; an unchanged answer must not touch them. */
static void unchanged_description_leaves_buttons_alone(void) {
    GtkWidget *owned;
    Header *header = fixture(&owned);
    GVariant *states = g_variant_ref_sink(g_variant_new_parsed("{'open': true, 'save': true}"));
    apply_description(header, states);
    g_assert_true(gtk_widget_get_sensitive(header->buttons[0]));
    g_assert_false(gtk_widget_get_sensitive(header->buttons[2]));
    guint changes = 0;
    for (guint i = 0; i < G_N_ELEMENTS(header->buttons); i++)
        g_signal_connect(header->buttons[i], "state-flags-changed", G_CALLBACK(count_state_changes), &changes);
    apply_description(header, states);
    g_assert_cmpuint(changes, ==, 0);
    apply_description(header, NULL);
    g_assert_false(gtk_widget_get_sensitive(header->buttons[0]));
    g_variant_unref(states);
    gtk_widget_destroy(owned);
    g_object_unref(owned);
}

/* Tab from the main menu reaches every button of the header. */
static void tab_walks_the_header(void) {
    GtkWidget *owned;
    Header *header = fixture(&owned);
    /* Keys only arrive in a window that has the keyboard, and GTK moves the focus only there. */
    for (guint i = 0; i < 200 && !gtk_window_has_toplevel_focus(GTK_WINDOW(owned)); i++) {
        gdk_window_focus(gtk_widget_get_window(owned), GDK_CURRENT_TIME);
        while (g_main_context_iteration(NULL, FALSE)) {}
        g_usleep(5000);
    }
    g_assert_true(gtk_window_has_toplevel_focus(GTK_WINDOW(owned)));
    gtk_widget_set_sensitive(header->menu, TRUE);
    gtk_widget_grab_focus(header->menu);
    GdkEventKey back = {.type = GDK_KEY_PRESS, .keyval = GDK_KEY_ISO_Left_Tab, .state = GDK_SHIFT_MASK};
    guint reached = 0;
    for (guint press = 0; press < 5 && header_key(owned, &back, header); press++)
        for (guint i = 0; i < G_N_ELEMENTS(header->buttons); i++)
            if (gtk_window_get_focus(GTK_WINDOW(owned)) == header->buttons[i])
                reached |= 1u << i;
    g_assert_cmpuint(reached, ==, 31);
    gtk_widget_destroy(owned);
    g_object_unref(owned);
}

static gint lock_depth;
static guint locked_calls, unlocked_calls;
static guint lock_count;
static void test_lock(void) { lock_depth++; lock_count++; }
static void test_unlock(void) { lock_depth--; }

static gboolean lock_probe(gpointer data) {
    (void)data;
    if (lock_depth > 0)
        locked_calls++;
    else
        unlocked_calls++;
    return G_SOURCE_REMOVE;
}

static void lock_probe_notify(GObject *object, GParamSpec *property, gpointer data) {
    (void)object;
    (void)property;
    lock_probe(data);
}

/* LibreOffice's lock is what keeps other threads out of GTK: timers and replies must hold it. */
static void timers_and_replies_hold_the_toolkit_lock(void) {
    GtkWidget *owned;
    Header *header = fixture(&owned);
    locked_calls = unlocked_calls = 0;
    start_header_timer(header, 1, lock_probe);
    for (guint i = 0; i < 200 && !(locked_calls + unlocked_calls); i++) {
        g_main_context_iteration(NULL, FALSE);
        g_usleep(1000);
    }
    g_assert_cmpuint(locked_calls, ==, 1);
    /* A failed Describe switches the buttons off, from a D-Bus callback. */
    GError *error = NULL;
    header->bus = g_bus_get_sync(G_BUS_TYPE_SESSION, NULL, &error);
    g_assert_no_error(error);
    g_signal_connect(header->buttons[0], "notify::sensitive", G_CALLBACK(lock_probe_notify), NULL);
    header->describing = TRUE;
    g_dbus_connection_call(header->bus, "org.freedesktop.DBus", "/", "org.freedesktop.DBus", "NoSuchMethod", NULL,
        NULL, G_DBUS_CALL_FLAGS_NONE, 1000, NULL, described, request_new(header));
    while (header->describing)
        g_main_context_iteration(NULL, TRUE);
    g_assert_cmpuint(locked_calls, ==, 2);
    /* The Shell's answer to a geometry report may drop the last reference to a closed window. */
    GeometryReport *report = g_new0(GeometryReport, 1);
    report->header = header_ref(header);
    header->reporting = TRUE;
    g_dbus_connection_call(header->bus, "org.freedesktop.DBus", "/", "org.freedesktop.DBus", "NoSuchMethod", NULL,
        NULL, G_DBUS_CALL_FLAGS_NONE, 1000, NULL, geometry_reported, report);
    guint before = lock_count;
    while (header->reporting)
        g_main_context_iteration(NULL, TRUE);
    g_assert_cmpuint(lock_count, >, before);
    g_assert_cmpuint(unlocked_calls, ==, 0);
    g_assert_cmpint(lock_depth, ==, 0);
    gtk_widget_destroy(owned);
    g_object_unref(owned);
}

int main(int argc, char **argv) {
    G_GNUC_BEGIN_IGNORE_DEPRECATIONS
    gdk_threads_set_lock_functions(test_lock, test_unlock);
    gdk_threads_init();
    G_GNUC_END_IGNORE_DEPRECATIONS
    g_test_init(&argc, &argv, NULL);
    /* Missing display is a failed native check, never a successful skip. */
    g_assert_true(gtk_init_check(&argc, &argv));
    g_log_set_always_fatal(G_LOG_FATAL_MASK | G_LOG_LEVEL_CRITICAL);
    native_desktop = TRUE;
    g_test_add_func("/native-header/lifecycle/report-atk-destroy", report_destroyed_during_atk);
    g_test_add_func("/native-header/lifecycle/timer-atk-destroy", timer_destroyed_during_atk);
    g_test_add_func("/native-header/lifecycle/earlier-destroy-handler", earlier_destroy_handler_removes_timer);
    g_test_add_func("/native-header/lifecycle/menu-install-destroy", menu_install_destroys_window);
    g_test_add_func("/native-header/lifecycle/async-description-destroy", async_description_destroys_window);
    g_test_add_func("/native-header/lifecycle/focus-handoff-destroy", focus_handoff_destroys_window);
    g_test_add_func("/native-header/lifecycle/programmatic-menu-toggle", programmatic_menu_toggle_closes_popup);
    g_test_add_func("/native-header/lifecycle/queued-menu-click-teardown", queued_menu_click_during_owner_teardown);
    g_test_add_func("/native-header/lifecycle/menu-toggle-state-destroy", menu_toggle_state_closes_owner);
    g_test_add_func("/native-header/lifecycle/menu-anchor-notify-destroy", menu_anchor_notification_closes_owner);
    g_test_add_func("/native-header/lifecycle/accent-follows-setting", accent_follows_desktop_setting);
    g_test_add_func("/native-header/lifecycle/opaque-draw-no-geometry", opaque_draw_does_no_geometry_work);
    g_test_add_func("/native-header/reveal/painted", body_appears_when_the_document_is_painted);
    g_test_add_func("/native-header/reveal/limit", slow_load_shows_the_body_at_the_limit);
    g_test_add_func("/native-header/reveal/closed", closing_while_hidden_removes_the_timers);
    g_test_add_func("/native-header/lifecycle/steady-buttons", unchanged_description_leaves_buttons_alone);
    g_test_add_func("/native-header/lifecycle/tab-walk", tab_walks_the_header);
    g_test_add_func("/native-header/lifecycle/toolkit-lock", timers_and_replies_hold_the_toolkit_lock);
    return g_test_run();
}
