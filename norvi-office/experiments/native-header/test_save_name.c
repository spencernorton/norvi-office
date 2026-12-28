/* Typing in a real GTK Save dialog, with the keyboard focus where a click leaves it. */
#include "header.c"
#include <glib/gstdio.h>

typedef struct {
    GtkWidget *dialog;
    GtkWidget *name;
    gchar *folder;
    gchar *item;
} Fixture;

static void settle(void) {
    for (guint i = 0; i < 40; i++) {
        while (gtk_events_pending())
            gtk_main_iteration();
        g_usleep(5000);
    }
}

static GtkWidget *descendant(GtkWidget *widget, GType type) {
    if (G_TYPE_CHECK_INSTANCE_TYPE(widget, type) && gtk_widget_get_mapped(widget))
        return widget;
    if (!GTK_IS_CONTAINER(widget))
        return NULL;
    GtkWidget *found = NULL;
    GList *children = gtk_container_get_children(GTK_CONTAINER(widget));
    for (GList *node = children; node && !found; node = node->next)
        found = descendant(node->data, type);
    g_list_free(children);
    return found;
}

static void open_dialog(Fixture *fixture, GtkFileChooserAction action, const char *file) {
    fixture->folder = g_dir_make_tmp("norvi-save-XXXXXX", NULL);
    fixture->item = g_build_filename(fixture->folder, file ? file : "Reports", NULL);
    g_assert_true(file ? g_file_set_contents(fixture->item, "x", 1, NULL) : g_mkdir(fixture->item, 0700) == 0);
    fixture->dialog = gtk_file_chooser_dialog_new("Files", NULL, action,
        "_Cancel", GTK_RESPONSE_CANCEL, "_Save", GTK_RESPONSE_ACCEPT, NULL);
    gtk_file_chooser_set_current_folder(GTK_FILE_CHOOSER(fixture->dialog), fixture->folder);
    if (action == GTK_FILE_CHOOSER_ACTION_SAVE)
        gtk_file_chooser_set_current_name(GTK_FILE_CHOOSER(fixture->dialog), "Untitled 1");
    gtk_widget_show(fixture->dialog);
    settle();
    fixture->name = NULL;
    gtk_container_forall(GTK_CONTAINER(fixture->dialog), save_name_find, &fixture->name);
}

static void close_dialog(Fixture *fixture) {
    gtk_widget_destroy(fixture->dialog);
    settle();
    g_remove(fixture->item);
    g_rmdir(fixture->folder);
    g_free(fixture->item);
    g_free(fixture->folder);
}

static void type_key(Fixture *fixture, guint keyval, guint state) {
    GdkKeymapKey *keys = NULL;
    gint count = 0;
    GdkEvent *event = gdk_event_new(GDK_KEY_PRESS);
    event->key.window = g_object_ref(gtk_widget_get_window(fixture->dialog));
    event->key.send_event = TRUE;
    event->key.time = GDK_CURRENT_TIME;
    event->key.keyval = keyval;
    event->key.state = state;
    if (gdk_keymap_get_entries_for_keyval(gdk_keymap_get_for_display(gdk_display_get_default()), keyval, &keys, &count)) {
        event->key.hardware_keycode = keys[0].keycode;
        event->key.group = keys[0].group;
        g_free(keys);
    }
    gdk_event_set_device(event, gdk_seat_get_keyboard(gdk_display_get_default_seat(gdk_display_get_default())));
    gtk_widget_event(fixture->dialog, event);
    gdk_event_free(event);
    settle();
}

static void focus_files(Fixture *fixture) {
    GtkWidget *files = descendant(fixture->dialog, GTK_TYPE_TREE_VIEW);
    g_assert_nonnull(files);
    gtk_widget_grab_focus(files);
    settle();
    g_assert_true(gtk_window_get_focus(GTK_WINDOW(fixture->dialog)) == files);
}

#define assert_name(expected) g_assert_cmpstr(gtk_entry_get_text(GTK_ENTRY(fixture.name)), ==, (expected))
#define focus_of(fixture) gtk_window_get_focus(GTK_WINDOW((fixture).dialog))

static void name_after_a_click_in_the_files(void) {
    Fixture fixture;
    open_dialog(&fixture, GTK_FILE_CHOOSER_ACTION_SAVE, NULL);
    g_assert_nonnull(fixture.name);
    focus_files(&fixture);
    type_key(&fixture, GDK_KEY_a, 0);
    type_key(&fixture, GDK_KEY_B, GDK_SHIFT_MASK);
    g_assert_true(focus_of(fixture) == fixture.name);
    assert_name("aB");
    close_dialog(&fixture);
}

static void name_after_choosing_the_file_type(void) {
    Fixture fixture;
    open_dialog(&fixture, GTK_FILE_CHOOSER_ACTION_SAVE, NULL);
    GtkWidget *type = gtk_combo_box_text_new();
    gtk_combo_box_text_append_text(GTK_COMBO_BOX_TEXT(type), "Excel");
    gtk_file_chooser_set_extra_widget(GTK_FILE_CHOOSER(fixture.dialog), type);
    gtk_widget_show(type);
    settle();
    gtk_widget_grab_focus(type);
    settle();
    g_assert_false(GTK_IS_EDITABLE(focus_of(fixture)));
    type_key(&fixture, GDK_KEY_q, 0);
    assert_name("q");
    close_dialog(&fixture);
}

static void half_typed_name_continues(void) {
    Fixture fixture;
    open_dialog(&fixture, GTK_FILE_CHOOSER_ACTION_SAVE, NULL);
    type_key(&fixture, GDK_KEY_a, 0);
    type_key(&fixture, GDK_KEY_b, 0);
    focus_files(&fixture);
    type_key(&fixture, GDK_KEY_c, 0);
    assert_name("abc");
    close_dialog(&fixture);
}

static void name_filled_from_a_file_is_replaced(void) {
    Fixture fixture;
    open_dialog(&fixture, GTK_FILE_CHOOSER_ACTION_SAVE, "Budget.xlsx");
    focus_files(&fixture); /* selects the file, and GTK offers its name */
    assert_name("Budget.xlsx");
    type_key(&fixture, GDK_KEY_n, 0);
    assert_name("n.xlsx");
    close_dialog(&fixture);
}

static void shortcuts_and_the_open_dialog_are_untouched(void) {
    Fixture fixture;
    open_dialog(&fixture, GTK_FILE_CHOOSER_ACTION_SAVE, NULL);
    focus_files(&fixture);
    type_key(&fixture, GDK_KEY_e, GDK_CONTROL_MASK);
    type_key(&fixture, GDK_KEY_Down, 0);
    g_assert_true(focus_of(fixture) != fixture.name);
    assert_name("Untitled 1");
    close_dialog(&fixture);
    open_dialog(&fixture, GTK_FILE_CHOOSER_ACTION_OPEN, NULL);
    focus_files(&fixture);
    type_key(&fixture, GDK_KEY_b, 0);
    g_assert_true(GTK_IS_SEARCH_ENTRY(focus_of(fixture)));
    close_dialog(&fixture);
}

int main(int argc, char **argv) {
    gtk_test_init(&argc, &argv, NULL);
    save_name_install();
    save_name_install(); /* every document window calls it; it must hook once */
    g_assert_true(save_name_next != save_name_key);
    g_test_add_func("/native-header/save-name/after-files", name_after_a_click_in_the_files);
    g_test_add_func("/native-header/save-name/after-file-type", name_after_choosing_the_file_type);
    g_test_add_func("/native-header/save-name/half-typed", half_typed_name_continues);
    g_test_add_func("/native-header/save-name/filled-from-file", name_filled_from_a_file_is_replaced);
    g_test_add_func("/native-header/save-name/untouched", shortcuts_and_the_open_dialog_are_untouched);
    return g_test_run();
}
