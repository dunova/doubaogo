#include <cairo.h>
#include <gio/gio.h>
#include <glib-unix.h>
#include <gtk/gtk.h>
#include <gtk4-layer-shell.h>
#include <math.h>
#include <pango/pangocairo.h>
#include <stdlib.h>
#include <string.h>

#ifndef M_PI
#define M_PI 3.14159265358979323846
#endif

#define SHADOW_MARGIN 12
#define NUM_BARS 19
#define FADE_SPEED 7.5

typedef enum {
    STATE_HIDDEN = 0,
    STATE_RECORDING,
    STATE_ORGANIZING,
    STATE_TOAST_UNDO,
    STATE_TOAST_UNDO_DONE,
    STATE_TOAST_UNFOCUSED
} OverlayState;

typedef struct {
    GMainLoop *loop;
    GtkWidget *win;
    GtkWidget *area;
    cairo_surface_t *feather_png;
    cairo_surface_t *star_png;
    OverlayState state;
    gboolean demo_mode;
    gboolean hiding;
    gboolean has_live_audio;
    double alpha;
    double anim_t;
    double target_level;
    double smooth_level;
    double bars[NUM_BARS];
    int pill_w;
    int pill_h;
    guint tick_id;
    guint hide_timer_id;
    guint bus_owner_id;
    guint dbus_sub_id;
    guint dbus_owner_sub_id;
    guint dbus_obj_id;
    gint64 last_frame_us;
} App;

static const char *OVERLAY_XML =
    "<node><interface name='com.doubao.VoiceOverlay'>"
    "<method name='ShowState'><arg type='s' name='state' direction='in'/></method>"
    "<method name='Hide'/>"
    "</interface></node>";

static void rounded_rect(cairo_t *cr, double x, double y, double w, double h, double r) {
    if (r > w * 0.5) r = w * 0.5;
    if (r > h * 0.5) r = h * 0.5;
    cairo_new_sub_path(cr);
    cairo_arc(cr, x + w - r, y + r, r, -M_PI * 0.5, 0.0);
    cairo_arc(cr, x + w - r, y + h - r, r, 0.0, M_PI * 0.5);
    cairo_arc(cr, x + r, y + h - r, r, M_PI * 0.5, M_PI);
    cairo_arc(cr, x + r, y + r, r, M_PI, M_PI * 1.5);
    cairo_close_path(cr);
}

static PangoLayout *make_layout(GtkWidget *w, int px_size, const char *text, gboolean markup) {
    PangoLayout *layout = gtk_widget_create_pango_layout(w, NULL);
    PangoFontDescription *desc = pango_font_description_from_string("PingFang SC, Noto Sans CJK SC, sans-serif");
    pango_font_description_set_absolute_size(desc, px_size * PANGO_SCALE);
    pango_layout_set_font_description(layout, desc);
    pango_font_description_free(desc);
    if (markup)
        pango_layout_set_markup(layout, text, -1);
    else
        pango_layout_set_text(layout, text, -1);
    return layout;
}

static const char *toast_text(OverlayState st, int *px_size, gboolean *is_markup) {
    *is_markup = FALSE;
    switch (st) {
    case STATE_TOAST_UNDO:
        *px_size = 12;
        *is_markup = TRUE;
        return "<span foreground='#FFFFFF' alpha='85%'>已智能整理，按 </span>"
               "<span foreground='#5B8CFF' weight='semibold'>Ctrl+Z</span>"
               "<span foreground='#FFFFFF' alpha='85%'> 可恢复原文</span>";
    case STATE_TOAST_UNDO_DONE:
        *px_size = 12;
        return "已恢复原文";
    case STATE_TOAST_UNFOCUSED:
        *px_size = 13;
        return "请点击输入框后再唤起语音";
    default:
        *px_size = 13;
        return "智能整理中";
    }
}

static void apply_click_through(GtkWidget *w, gpointer data) {
    (void)data;
    GdkSurface *surf = gtk_native_get_surface(GTK_NATIVE(w));
    if (!surf) return;
    cairo_region_t *empty = cairo_region_create();
    gdk_surface_set_input_region(surf, empty);
    cairo_region_destroy(empty);
}

static void stop_tick(App *app) {
    if (app->tick_id) {
        gtk_widget_remove_tick_callback(app->area, app->tick_id);
        app->tick_id = 0;
    }
    app->last_frame_us = 0;
}

static void cancel_hide_timer(App *app) {
    if (app->hide_timer_id) {
        g_source_remove(app->hide_timer_id);
        app->hide_timer_id = 0;
    }
}

static gboolean is_animated_state(OverlayState st) {
    return st == STATE_RECORDING || st == STATE_ORGANIZING;
}

static gboolean on_tick(GtkWidget *widget, GdkFrameClock *clock, gpointer user_data) {
    App *app = user_data;
    gint64 now = gdk_frame_clock_get_frame_time(clock);
    double dt = app->last_frame_us ? (double)(now - app->last_frame_us) * 1e-6 : (1.0 / 60.0);
    if (dt < 0.001 || dt > 0.1) dt = 1.0 / 60.0;
    app->last_frame_us = now;
    app->anim_t += dt;

    if (app->hiding) {
        app->alpha -= FADE_SPEED * dt;
        if (app->alpha <= 0.005) {
            app->alpha = 0.0;
            app->hiding = FALSE;
            app->state = STATE_HIDDEN;
            app->tick_id = 0;
            app->last_frame_us = 0;
            gtk_widget_set_visible(app->win, FALSE);
            return G_SOURCE_REMOVE;
        }
    } else if (app->alpha < 1.0) {
        app->alpha += FADE_SPEED * dt;
        if (app->alpha >= 1.0) app->alpha = 1.0;
    }

    if (app->state == STATE_RECORDING) {
        double t = app->anim_t;
        double lvl = app->has_live_audio
            ? app->target_level
            : (app->demo_mode ? (0.58 + 0.24 * sin(t * 3.1) * cos(t * 1.7)) : 0.0);
        double rate = (lvl > app->smooth_level) ? 0.42 : 0.14;
        app->smooth_level += (lvl - app->smooth_level) * fmin(1.0, rate * dt * 60.0);
        for (int i = 0; i < NUM_BARS; i++) {
            double bell = sin(M_PI * (double)i / (double)(NUM_BARS - 1));
            double dist = fabs((double)i - 9.0);
            double ripple = 0.09 + 0.12 * (0.5 + 0.5 * sin(t * 4.2 - dist * 0.55));
            double wave = 0.5 + 0.30 * sin(t * 9.5 + i * 0.72) + 0.20 * cos(t * 6.1 - dist * 0.85);
            double energy = ripple + app->smooth_level * (0.55 + 0.75 * wave);
            double target_h = 3.5 + 20.5 * (0.14 + 0.86 * bell) * fmin(1.0, energy);
            double br = (target_h > app->bars[i]) ? 0.45 : 0.20;
            app->bars[i] += (target_h - app->bars[i]) * fmin(1.0, br * dt * 60.0);
            if (app->bars[i] < 3.5) app->bars[i] = 3.5;
            if (app->bars[i] > 24.0) app->bars[i] = 24.0;
        }
    }

    gtk_widget_queue_draw(widget);
    if (!app->hiding && app->alpha >= 1.0 && !is_animated_state(app->state)) {
        app->tick_id = 0;
        app->last_frame_us = 0;
        return G_SOURCE_REMOVE;
    }
    return G_SOURCE_CONTINUE;
}

static void ensure_tick(App *app) {
    if (!app->tick_id) {
        app->last_frame_us = 0;
        app->tick_id = gtk_widget_add_tick_callback(app->area, on_tick, app, NULL);
    }
}

static void hide_overlay(App *app, gboolean immediate) {
    cancel_hide_timer(app);
    if (app->state == STATE_HIDDEN) return;
    if (immediate || !gtk_widget_get_visible(app->win)) {
        stop_tick(app);
        app->hiding = FALSE;
        app->alpha = 0.0;
        app->state = STATE_HIDDEN;
        gtk_widget_set_visible(app->win, FALSE);
        return;
    }
    app->hiding = TRUE;
    ensure_tick(app);
}

static gboolean on_hide_timeout(gpointer data) {
    App *app = data;
    app->hide_timer_id = 0;
    hide_overlay(app, FALSE);
    return G_SOURCE_REMOVE;
}

static void compute_pill_size(App *app, OverlayState st) {
    if (st == STATE_RECORDING) {
        app->pill_w = 156;
        app->pill_h = 44;
    } else if (st == STATE_ORGANIZING) {
        app->pill_w = 158;
        app->pill_h = 44;
    } else {
        int px = 12, tw = 0, th = 0;
        gboolean mk = FALSE;
        const char *txt = toast_text(st, &px, &mk);
        PangoLayout *layout = make_layout(app->area, px, txt, mk);
        pango_layout_get_pixel_size(layout, &tw, &th);
        g_object_unref(layout);
        if (st == STATE_TOAST_UNFOCUSED) {
            app->pill_w = (tw + 36 > 224) ? (tw + 36) : 224;
            app->pill_h = 44;
        } else {
            app->pill_w = (tw + 32 > 122) ? (tw + 32) : 122;
            app->pill_h = 32;
        }
    }
}

static void set_state(App *app, OverlayState st, guint auto_hide_ms) {
    cancel_hide_timer(app);
    if (st == STATE_HIDDEN) {
        hide_overlay(app, FALSE);
        return;
    }
    gboolean was_hidden = (app->state == STATE_HIDDEN || !gtk_widget_get_visible(app->win));
    app->state = st;
    app->hiding = FALSE;
    if (st == STATE_RECORDING && was_hidden) {
        app->smooth_level = app->demo_mode ? 0.68 : 0.0;
        app->target_level = 0.0;
        for (int i = 0; i < NUM_BARS; i++) {
            if (app->demo_mode) {
                double bell = sin(M_PI * (double)i / (double)(NUM_BARS - 1));
                double wv = 0.68 + 0.30 * sin(i * 0.78);
                app->bars[i] = fmax(3.5, fmin(24.0, 3.5 + 20.5 * (0.14 + 0.86 * bell) * wv));
            } else {
                app->bars[i] = 3.5;
            }
        }
    }
    compute_pill_size(app, st);
    int total_w = app->pill_w + 2 * SHADOW_MARGIN;
    int total_h = app->pill_h + 2 * SHADOW_MARGIN;
    gtk_widget_set_size_request(app->area, total_w, total_h);
    gtk_window_set_default_size(GTK_WINDOW(app->win), total_w, total_h);
    gtk_widget_queue_resize(app->win);

    if (app->demo_mode) {
        app->alpha = 1.0;
    } else if (was_hidden) {
        app->alpha = 0.0;
    }
    gtk_widget_set_visible(app->win, TRUE);
    apply_click_through(app->win, NULL);

    if (is_animated_state(st) || app->alpha < 1.0)
        ensure_tick(app);
    else {
        stop_tick(app);
        gtk_widget_queue_draw(app->area);
    }
    if (auto_hide_ms > 0 && !app->demo_mode)
        app->hide_timer_id = g_timeout_add(auto_hide_ms, on_hide_timeout, app);
}

static void draw_png_scaled(cairo_t *cr, cairo_surface_t *img, double cx, double cy,
                            double target_h, double angle, double scale, double alpha) {
    if (!img || cairo_surface_status(img) != CAIRO_STATUS_SUCCESS) return;
    double iw = (double)cairo_image_surface_get_width(img);
    double ih = (double)cairo_image_surface_get_height(img);
    if (iw <= 0.0 || ih <= 0.0) return;
    double s = (target_h / ih) * scale;
    cairo_save(cr);
    cairo_translate(cr, cx, cy);
    if (angle != 0.0) cairo_rotate(cr, angle);
    cairo_scale(cr, s, s);
    cairo_set_source_surface(cr, img, -iw * 0.5, -ih * 0.5);
    cairo_pattern_set_filter(cairo_get_source(cr), CAIRO_FILTER_BEST);
    cairo_paint_with_alpha(cr, alpha);
    cairo_restore(cr);
}

static void on_draw(GtkDrawingArea *area, cairo_t *cr, int width, int height, gpointer data) {
    (void)area;
    App *app = data;
    cairo_save(cr);
    cairo_set_operator(cr, CAIRO_OPERATOR_CLEAR);
    cairo_paint(cr);
    cairo_restore(cr);
    if (app->state == STATE_HIDDEN || app->alpha <= 0.001) return;

    double a = app->alpha;
    double pw = (double)app->pill_w, ph = (double)app->pill_h, r = ph * 0.5;
    double px = ((double)width - pw) * 0.5;
    double py = ((double)height - ph) * 0.5 + (1.0 - a) * 4.0;
    double cy = py + ph * 0.5;

    static const struct { double dy, sp, op; } sh[4] = {
        { 4.5, 4.0, 0.05 }, { 3.2, 2.5, 0.09 }, { 2.0, 1.3, 0.14 }, { 1.0, 0.5, 0.18 }
    };
    for (int i = 0; i < 4; i++) {
        double s = sh[i].sp;
        rounded_rect(cr, px - s, py + sh[i].dy - s * 0.5, pw + 2.0 * s, ph + 2.0 * s, r + s);
        cairo_set_source_rgba(cr, 0.0, 0.0, 0.0, sh[i].op * a);
        cairo_fill(cr);
    }

    rounded_rect(cr, px, py, pw, ph, r);
    cairo_set_source_rgba(cr, 0.0, 0.0, 0.0, 0.96 * a);
    cairo_fill(cr);

    if (app->state == STATE_RECORDING) {
        double bar_w = 3.0, step = 6.5, span = (NUM_BARS - 1) * step + bar_w;
        double sx = px + (pw - span) * 0.5;
        cairo_pattern_t *grad = cairo_pattern_create_linear(sx, cy, sx + span, cy);
        cairo_pattern_add_color_stop_rgba(grad, 0.0, 0.133, 0.827, 0.933, a);
        cairo_pattern_add_color_stop_rgba(grad, 0.5, 0.220, 0.741, 0.973, a);
        cairo_pattern_add_color_stop_rgba(grad, 1.0, 0.357, 0.549, 1.000, a);
        cairo_set_source(cr, grad);
        for (int i = 0; i < NUM_BARS; i++) {
            double h = app->bars[i];
            rounded_rect(cr, sx + i * step, cy - h * 0.5, bar_w, h, bar_w * 0.5);
            cairo_fill(cr);
        }
        cairo_pattern_destroy(grad);
    } else if (app->state == STATE_ORGANIZING) {
        double t = app->anim_t;
        int tw = 0, th = 0;
        PangoLayout *layout = make_layout(app->area, 13, "智能整理中", FALSE);
        pango_layout_get_pixel_size(layout, &tw, &th);
        double icon_w = 24.0, gap = 8.0, total = icon_w + gap + (double)tw;
        double x0 = px + (pw - total) * 0.5;
        double float_y = sin(t * 3.2) * 1.4, rock = sin(t * 2.4) * 0.08;
        double pulse = 0.5 + 0.5 * sin(t * 5.0);
        draw_png_scaled(cr, app->feather_png, x0 + 9.5, cy + float_y, 20.0, rock, 1.0, a);
        draw_png_scaled(cr, app->star_png, x0 + 19.5, cy - 6.5 + float_y * 0.4,
                        11.0, 0.0, 0.78 + 0.28 * pulse, (0.60 + 0.40 * pulse) * a);
        cairo_set_source_rgba(cr, 1.0, 1.0, 1.0, 0.85 * a);
        cairo_move_to(cr, x0 + icon_w + gap, cy - (double)th * 0.5);
        pango_cairo_show_layout(cr, layout);
        g_object_unref(layout);

        cairo_save(cr);
        rounded_rect(cr, px + 1.0, py + 1.0, pw - 2.0, ph - 2.0, r - 1.0);
        cairo_clip(cr);
        double sweep = fmod(t, 1.8) / 1.8;
        double sx = px - 44.0 + sweep * (pw + 88.0);
        cairo_pattern_t *shimmer = cairo_pattern_create_linear(sx - 24.0, py, sx + 24.0, py + ph);
        cairo_pattern_add_color_stop_rgba(shimmer, 0.0, 1.0, 1.0, 1.0, 0.0);
        cairo_pattern_add_color_stop_rgba(shimmer, 0.5, 1.0, 1.0, 1.0, 0.14 * a);
        cairo_pattern_add_color_stop_rgba(shimmer, 1.0, 1.0, 1.0, 1.0, 0.0);
        cairo_set_source(cr, shimmer);
        cairo_paint(cr);
        cairo_pattern_destroy(shimmer);
        cairo_restore(cr);
    } else {
        int px_sz = 12, tw = 0, th = 0;
        gboolean mk = FALSE;
        const char *txt = toast_text(app->state, &px_sz, &mk);
        PangoLayout *layout = make_layout(app->area, px_sz, txt, mk);
        pango_layout_get_pixel_size(layout, &tw, &th);
        double tx = px + (pw - (double)tw) * 0.5, ty = cy - (double)th * 0.5;
        if (mk && a < 0.999) {
            cairo_push_group(cr);
            cairo_set_source_rgba(cr, 1.0, 1.0, 1.0, 1.0);
            cairo_move_to(cr, tx, ty);
            pango_cairo_show_layout(cr, layout);
            cairo_pop_group_to_source(cr);
            cairo_paint_with_alpha(cr, a);
        } else {
            cairo_set_source_rgba(cr, 1.0, 1.0, 1.0, mk ? 1.0 : 0.85 * a);
            cairo_move_to(cr, tx, ty);
            pango_cairo_show_layout(cr, layout);
        }
        g_object_unref(layout);
    }

    rounded_rect(cr, px + 0.5, py + 0.5, pw - 1.0, ph - 1.0, r - 0.5);
    cairo_set_source_rgba(cr, 0.243, 0.243, 0.243, a);
    cairo_set_line_width(cr, 1.0);
    cairo_stroke(cr);
}

static void apply_named_state(App *app, const char *name) {
    if (!name) return;
    if (strcmp(name, "recording") == 0 || strcmp(name, "recording_start") == 0)
        set_state(app, STATE_RECORDING, 0);
    else if (strcmp(name, "organizing") == 0 || strcmp(name, "inferring") == 0 || strcmp(name, "postprocessing") == 0)
        set_state(app, STATE_ORGANIZING, 0);
    else if (strcmp(name, "smart_undo") == 0)
        set_state(app, STATE_TOAST_UNDO, 4500);
    else if (strcmp(name, "unfocused") == 0)
        set_state(app, STATE_TOAST_UNFOCUSED, 2500);
    else if (strcmp(name, "undo_done") == 0)
        set_state(app, STATE_TOAST_UNDO_DONE, 1800);
    else if (strcmp(name, "hide") == 0)
        hide_overlay(app, TRUE);
}

static void on_vinput_signal(GDBusConnection *conn, const char *sender, const char *path,
                             const char *iface, const char *sig, GVariant *params, gpointer data) {
    (void)conn; (void)sender; (void)path; (void)iface;
    App *app = data;
    if (strcmp(sig, "StatusChanged") == 0 && g_variant_is_of_type(params, G_VARIANT_TYPE("(s)"))) {
        const char *st = NULL;
        g_variant_get(params, "(&s)", &st);
        if (strcmp(st, "recording") == 0)
            set_state(app, STATE_RECORDING, 0);
        else if (strcmp(st, "inferring") == 0 || strcmp(st, "postprocessing") == 0)
            set_state(app, STATE_ORGANIZING, 0);
        else if ((strcmp(st, "idle") == 0 || strcmp(st, "error") == 0) &&
                 (app->state == STATE_RECORDING || app->state == STATE_ORGANIZING))
            hide_overlay(app, FALSE);
    } else if (strcmp(sig, "AudioLevel") == 0 && g_variant_is_of_type(params, G_VARIANT_TYPE("(d)"))) {
        double lvl = 0.0;
        g_variant_get(params, "(d)", &lvl);
        app->target_level = fmax(0.0, fmin(1.0, lvl));
        app->has_live_audio = TRUE;
    } else if (strcmp(sig, "OverlayNotice") == 0 && g_variant_is_of_type(params, G_VARIANT_TYPE("(s)"))) {
        const char *notice = NULL;
        g_variant_get(params, "(&s)", &notice);
        apply_named_state(app, notice);
    }
}

static void on_method_call(GDBusConnection *conn, const char *sender, const char *path,
                           const char *iface, const char *method, GVariant *params,
                           GDBusMethodInvocation *inv, gpointer data) {
    (void)conn; (void)sender; (void)path; (void)iface;
    App *app = data;
    if (strcmp(method, "ShowState") == 0) {
        const char *st = NULL;
        g_variant_get(params, "(&s)", &st);
        apply_named_state(app, st);
    } else if (strcmp(method, "Hide") == 0) {
        hide_overlay(app, TRUE);
    }
    g_dbus_method_invocation_return_value(inv, NULL);
}

static void on_vinput_owner_changed(GDBusConnection *conn, const char *sender, const char *path,
                                    const char *iface, const char *sig, GVariant *params, gpointer data) {
    (void)conn; (void)sender; (void)path; (void)iface; (void)sig;
    App *app = data;
    const char *name = NULL, *old_owner = NULL, *new_owner = NULL;
    g_variant_get(params, "(&s&s&s)", &name, &old_owner, &new_owner);
    if (name && strcmp(name, "org.fcitx.Vinput") == 0 && (!new_owner || !*new_owner)) {
        if (app->state == STATE_RECORDING || app->state == STATE_ORGANIZING)
            hide_overlay(app, FALSE);
    }
}

static void on_bus_acquired(GDBusConnection *conn, const char *name, gpointer data) {
    (void)name;
    App *app = data;
    static const GDBusInterfaceVTable vt = { on_method_call, NULL, NULL, {0} };
    GDBusNodeInfo *info = g_dbus_node_info_new_for_xml(OVERLAY_XML, NULL);
    if (info) {
        app->dbus_obj_id = g_dbus_connection_register_object(
            conn, "/com/doubao/VoiceOverlay", info->interfaces[0], &vt, app, NULL, NULL);
        g_dbus_node_info_unref(info);
    }
    app->dbus_sub_id = g_dbus_connection_signal_subscribe(
        conn, "org.fcitx.Vinput", "org.fcitx.Vinput.Service", NULL,
        "/org/fcitx/Vinput", NULL, G_DBUS_SIGNAL_FLAGS_NONE, on_vinput_signal, app, NULL);
    app->dbus_owner_sub_id = g_dbus_connection_signal_subscribe(
        conn, "org.freedesktop.DBus", "org.freedesktop.DBus", "NameOwnerChanged",
        "/org/freedesktop/DBus", "org.fcitx.Vinput", G_DBUS_SIGNAL_FLAGS_NONE,
        on_vinput_owner_changed, app, NULL);
}

static gboolean on_unix_signal(gpointer data) {
    App *app = data;
    if (app->loop) g_main_loop_quit(app->loop);
    return G_SOURCE_REMOVE;
}

int main(int argc, char **argv) {
    const char *demo = g_getenv("DOUBAO_OVERLAY_DEMO");
    for (int i = 1; i < argc; i++) {
        if (strcmp(argv[i], "--demo") == 0 && i + 1 < argc)
            demo = argv[++i];
    }

    gtk_init();
    App app = {0};
    app.loop = g_main_loop_new(NULL, FALSE);
    app.demo_mode = (demo && *demo);
    for (int i = 0; i < NUM_BARS; i++) app.bars[i] = 3.5;

    char *p1 = g_build_filename(g_get_home_dir(), ".local", "share", "doubao-ime-linux",
                                "assets", "organize_feather.png", NULL);
    char *p2 = g_build_filename(g_get_home_dir(), ".local", "share", "doubao-ime-linux",
                                "assets", "organize_star.png", NULL);
    app.feather_png = cairo_image_surface_create_from_png(p1);
    app.star_png = cairo_image_surface_create_from_png(p2);
    g_free(p1);
    g_free(p2);

    GtkCssProvider *css = gtk_css_provider_new();
    gtk_css_provider_load_from_string(css,
        "window, drawingarea { background: transparent; background-color: transparent; box-shadow: none; }");
    gtk_style_context_add_provider_for_display(
        gdk_display_get_default(), GTK_STYLE_PROVIDER(css), GTK_STYLE_PROVIDER_PRIORITY_APPLICATION);
    g_object_unref(css);

    app.win = gtk_window_new();
    gtk_window_set_decorated(GTK_WINDOW(app.win), FALSE);
    gtk_window_set_resizable(GTK_WINDOW(app.win), FALSE);
    gtk_widget_set_can_focus(app.win, FALSE);
    gtk_widget_set_focusable(app.win, FALSE);

    if (gtk_layer_is_supported()) {
        gtk_layer_init_for_window(GTK_WINDOW(app.win));
        gtk_layer_set_namespace(GTK_WINDOW(app.win), "doubao-voice-overlay");
        gtk_layer_set_layer(GTK_WINDOW(app.win), GTK_LAYER_SHELL_LAYER_OVERLAY);
        gtk_layer_set_keyboard_mode(GTK_WINDOW(app.win), GTK_LAYER_SHELL_KEYBOARD_MODE_NONE);
        gtk_layer_set_anchor(GTK_WINDOW(app.win), GTK_LAYER_SHELL_EDGE_BOTTOM, TRUE);
        gtk_layer_set_margin(GTK_WINDOW(app.win), GTK_LAYER_SHELL_EDGE_BOTTOM, 14);
        gtk_layer_set_exclusive_zone(GTK_WINDOW(app.win), -1);
    }

    app.area = gtk_drawing_area_new();
    gtk_widget_set_can_target(app.area, FALSE);
    gtk_drawing_area_set_draw_func(GTK_DRAWING_AREA(app.area), on_draw, &app, NULL);
    gtk_window_set_child(GTK_WINDOW(app.win), app.area);
    g_signal_connect(app.win, "realize", G_CALLBACK(apply_click_through), NULL);
    g_signal_connect(app.win, "map", G_CALLBACK(apply_click_through), NULL);

    g_unix_signal_add(SIGTERM, on_unix_signal, &app);
    g_unix_signal_add(SIGINT, on_unix_signal, &app);

    if (app.demo_mode) {
        apply_named_state(&app, demo);
    } else {
        app.bus_owner_id = g_bus_own_name(
            G_BUS_TYPE_SESSION, "com.doubao.VoiceOverlay",
            G_BUS_NAME_OWNER_FLAGS_REPLACE | G_BUS_NAME_OWNER_FLAGS_ALLOW_REPLACEMENT,
            on_bus_acquired, NULL, NULL, &app, NULL);
    }

    g_main_loop_run(app.loop);

    cancel_hide_timer(&app);
    stop_tick(&app);
    if (app.bus_owner_id) g_bus_unown_name(app.bus_owner_id);
    if (app.feather_png) cairo_surface_destroy(app.feather_png);
    if (app.star_png) cairo_surface_destroy(app.star_png);
    gtk_window_destroy(GTK_WINDOW(app.win));
    g_main_loop_unref(app.loop);
    return 0;
}
