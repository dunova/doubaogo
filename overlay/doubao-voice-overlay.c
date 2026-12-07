#include <cairo.h>
#include <ctype.h>
#include <gio/gio.h>
#include <glib-unix.h>
#include <gtk/gtk.h>
#include <gtk4-layer-shell.h>
#include <math.h>
#include <pango/pangocairo.h>
#include <signal.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>

#ifndef M_PI
#define M_PI 3.14159265358979323846
#endif

#define FRAME_MARGIN 4
#define NUM_BARS 13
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
    double r;
    double g;
    double b;
} Rgb;

typedef struct {
    Rgb accent;
    Rgb accent_dim;
    Rgb fg;
    Rgb fg_muted;
    Rgb rec;
    Rgb key_fg;
    Rgb rail_bg;
    time_t mtime;
    ino_t ino;
    gboolean loaded;
} ThemeColors;

typedef struct {
    GMainLoop *loop;
    GtkWidget *win;
    GtkWidget *area;
    ThemeColors theme;
    OverlayState state;
    gboolean demo_mode;
    gboolean hiding;
    gboolean has_live_audio;
    double alpha;
    double anim_t;
    double target_level;
    double smooth_level;
    double noise_floor;
    double peak_ref;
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

static gboolean parse_hex_rgb(const char *s, Rgb *out) {
    if (!s) return FALSE;
    while (*s && isspace((unsigned char)*s)) s++;
    if (*s != '#') return FALSE;
    s++;
    unsigned int vals[6];
    for (int i = 0; i < 6; i++) {
        char c = s[i];
        if (c >= '0' && c <= '9') vals[i] = (unsigned int)(c - '0');
        else if (c >= 'a' && c <= 'f') vals[i] = (unsigned int)(c - 'a' + 10);
        else if (c >= 'A' && c <= 'F') vals[i] = (unsigned int)(c - 'A' + 10);
        else return FALSE;
    }
    if (s[6] != '\0' && !isspace((unsigned char)s[6]) && s[6] != '"' && s[6] != '\'')
        return FALSE;
    out->r = (double)((vals[0] << 4) | vals[1]) / 255.0;
    out->g = (double)((vals[2] << 4) | vals[3]) / 255.0;
    out->b = (double)((vals[4] << 4) | vals[5]) / 255.0;
    return TRUE;
}

static void apply_derived_theme(ThemeColors *th) {
    double lum = 0.2126 * th->accent.r + 0.7152 * th->accent.g + 0.0722 * th->accent.b;
    if (lum >= 0.5)
        th->key_fg = (Rgb){ 0.0, 0.0, 0.0 };
    else
        th->key_fg = (Rgb){ 1.0, 1.0, 1.0 };
    th->accent_dim = (Rgb){ th->accent.r * 0.52, th->accent.g * 0.52, th->accent.b * 0.52 };
    th->rail_bg = (Rgb){ th->accent.r * 0.18, th->accent.g * 0.18, th->accent.b * 0.18 };
}

static char *build_theme_colors_path(void) {
    const char *state_home = g_getenv("XDG_STATE_HOME");
    if (state_home && *state_home)
        return g_build_filename(state_home, "omarchy", "current", "theme", "colors.toml", NULL);
    return g_build_filename(g_get_home_dir(), ".local", "state", "omarchy", "current", "theme", "colors.toml", NULL);
}

static gboolean extract_toml_hex(const char *line, const char *key, Rgb *out) {
    const char *p = line;
    while (*p && isspace((unsigned char)*p)) p++;
    if (*p == '#' || *p == '[' || *p == '\0') return FALSE;
    size_t klen = strlen(key);
    if (strncmp(p, key, klen) != 0) return FALSE;
    p += klen;
    while (*p && isspace((unsigned char)*p)) p++;
    if (*p != '=') return FALSE;
    p++;
    while (*p && isspace((unsigned char)*p)) p++;
    if (*p == '"' || *p == '\'') p++;
    return parse_hex_rgb(p, out);
}

static void refresh_theme(App *app, gboolean force) {
    char *path = build_theme_colors_path();
    struct stat st;
    int st_rc = stat(path, &st);
    if (!force && app->theme.loaded && st_rc == 0 &&
        st.st_mtime == app->theme.mtime && st.st_ino == app->theme.ino) {
        g_free(path);
        return;
    }

    ThemeColors th = {0};
    parse_hex_rgb("#8bcbb1", &th.accent);
    parse_hex_rgb("#dfede5", &th.fg);
    parse_hex_rgb("#91ad9f", &th.fg_muted);
    parse_hex_rgb("#d88d91", &th.rec);

    gchar *contents = NULL;
    gsize len = 0;
    if (g_file_get_contents(path, &contents, &len, NULL) && contents) {
        gboolean has_dark_fg = FALSE;
        gchar **lines = g_strsplit(contents, "\n", -1);
        for (int i = 0; lines && lines[i]; i++) {
            const char *ln = lines[i];
            if (extract_toml_hex(ln, "accent", &th.accent)) continue;
            if (extract_toml_hex(ln, "foreground", &th.fg)) continue;
            if (extract_toml_hex(ln, "dark_foreground", &th.fg_muted)) {
                has_dark_fg = TRUE;
                continue;
            }
            if (!has_dark_fg && extract_toml_hex(ln, "muted", &th.fg_muted)) continue;
            extract_toml_hex(ln, "red", &th.rec);
        }
        g_strfreev(lines);
        g_free(contents);
    }

    const char *env_accent = g_getenv("DOUBAO_OVERLAY_ACCENT");
    if (env_accent && *env_accent)
        parse_hex_rgb(env_accent, &th.accent);

    apply_derived_theme(&th);
    if (st_rc == 0) {
        th.mtime = st.st_mtime;
        th.ino = st.st_ino;
    }
    th.loaded = TRUE;
    app->theme = th;
    g_free(path);
}

static PangoLayout *make_layout(GtkWidget *w, const char *family, double px_size, const char *text) {
    PangoLayout *layout = gtk_widget_create_pango_layout(w, NULL);
    PangoFontDescription *desc = pango_font_description_from_string(family);
    pango_font_description_set_absolute_size(desc, (int)(px_size * PANGO_SCALE));
    pango_layout_set_font_description(layout, desc);
    pango_font_description_free(desc);
    pango_layout_set_text(layout, text, -1);
    return layout;
}

static void measure_text(GtkWidget *w, const char *family, double px_size, const char *text, int *out_w, int *out_h) {
    PangoLayout *layout = make_layout(w, family, px_size, text);
    pango_layout_get_pixel_size(layout, out_w, out_h);
    g_object_unref(layout);
}

static void draw_text_at(cairo_t *cr, GtkWidget *w, const char *family, double px_size,
                         const char *text, double x, double cy, Rgb color, double alpha) {
    int tw = 0, th = 0;
    PangoLayout *layout = make_layout(w, family, px_size, text);
    pango_layout_get_pixel_size(layout, &tw, &th);
    cairo_set_source_rgba(cr, color.r, color.g, color.b, alpha);
    cairo_move_to(cr, x, cy - (double)th * 0.5);
    pango_cairo_show_layout(cr, layout);
    g_object_unref(layout);
}

static void draw_pixel_matrix(cairo_t *cr, double cx, double cy, const ThemeColors *th,
                              double anim_t, double alpha) {
    static const double dx[4] = { -1.0, 1.0, 1.0, -1.0 };
    static const double dy[4] = { -1.0, -1.0, 1.0, 1.0 };
    const double sq = 4.5;
    const double offset = (sq + 2.0) * 0.5;
    double active_f = fmod(anim_t * 3.2, 4.0);
    if (active_f < 0.0) active_f += 4.0;

    for (int i = 0; i < 4; i++) {
        double d1 = fmod(active_f - (double)i + 4.0, 4.0);
        double d2 = fmod((double)i - active_f + 4.0, 4.0);
        double d = (d1 < d2) ? d1 : d2;
        if (d < 0.75) {
            cairo_set_source_rgba(cr, th->accent.r, th->accent.g, th->accent.b, alpha);
        } else if (d < 1.5) {
            cairo_set_source_rgba(cr, th->accent.r, th->accent.g, th->accent.b, 0.55 * alpha);
        } else {
            cairo_set_source_rgba(cr, th->accent_dim.r, th->accent_dim.g, th->accent_dim.b, 0.85 * alpha);
        }
        double px = cx + dx[i] * offset - sq * 0.5;
        double py = cy + dy[i] * offset - sq * 0.5;
        cairo_rectangle(cr, floor(px + 0.5), floor(py + 0.5), sq, sq);
        cairo_fill(cr);
    }
}

static void draw_undo_glyph(cairo_t *cr, double cx, double cy, Rgb color, double alpha) {
    const double s = 11.0;
    cairo_save(cr);
    cairo_set_source_rgba(cr, color.r, color.g, color.b, alpha);
    cairo_set_line_width(cr, 1.5);
    cairo_set_line_cap(cr, CAIRO_LINE_CAP_SQUARE);
    cairo_set_line_join(cr, CAIRO_LINE_JOIN_MITER);
    cairo_move_to(cr, cx - s * 0.35, cy - s * 0.12);
    cairo_line_to(cr, cx + s * 0.30, cy - s * 0.12);
    cairo_line_to(cr, cx + s * 0.30, cy + s * 0.25);
    cairo_line_to(cr, cx - s * 0.20, cy + s * 0.25);
    cairo_stroke(cr);

    cairo_move_to(cr, cx - s * 0.15, cy - s * 0.32);
    cairo_line_to(cr, cx - s * 0.38, cy - s * 0.12);
    cairo_line_to(cr, cx - s * 0.15, cy + s * 0.08);
    cairo_stroke(cr);
    cairo_restore(cr);
}

static void draw_check_glyph(cairo_t *cr, double cx, double cy, Rgb color, double alpha) {
    const double s = 10.0;
    cairo_save(cr);
    cairo_set_source_rgba(cr, color.r, color.g, color.b, alpha);
    cairo_set_line_width(cr, 1.6);
    cairo_set_line_cap(cr, CAIRO_LINE_CAP_SQUARE);
    cairo_set_line_join(cr, CAIRO_LINE_JOIN_MITER);
    cairo_move_to(cr, cx - s * 0.34, cy + s * 0.02);
    cairo_line_to(cr, cx - s * 0.06, cy + s * 0.30);
    cairo_line_to(cr, cx + s * 0.38, cy - s * 0.26);
    cairo_stroke(cr);
    cairo_restore(cr);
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
        double raw_lvl = app->has_live_audio
            ? app->target_level
            : (app->demo_mode ? (0.18 + 0.10 * sin(t * 3.1) * cos(t * 1.7)) : 0.0);

        if (app->has_live_audio && raw_lvl < app->noise_floor + 0.025) {
            app->noise_floor += (raw_lvl - app->noise_floor) * fmin(1.0, 2.0 * dt);
            if (app->noise_floor < 0.008) app->noise_floor = 0.008;
            if (app->noise_floor > 0.060) app->noise_floor = 0.060;
        }
        double gate = app->noise_floor * 1.6 + 0.008;
        double excess = (raw_lvl > gate) ? (raw_lvl - gate) : 0.0;

        if (excess > app->peak_ref)
            app->peak_ref += (excess - app->peak_ref) * fmin(1.0, 6.0 * dt);
        else
            app->peak_ref += (0.22 - app->peak_ref) * fmin(1.0, 0.35 * dt);
        if (app->peak_ref < 0.16) app->peak_ref = 0.16;
        if (app->peak_ref > 0.70) app->peak_ref = 0.70;

        double norm = (excess > 0.0) ? fmin(1.0, excess / app->peak_ref) : 0.0;
        double voiced = (norm > 0.0) ? pow(norm, 0.58) : 0.0;

        double rate = (voiced > app->smooth_level) ? 0.65 : 0.28;
        app->smooth_level += (voiced - app->smooth_level) * fmin(1.0, rate * dt * 60.0);
        if (voiced == 0.0 && app->smooth_level < 0.004) app->smooth_level = 0.0;

        const double mid = (double)(NUM_BARS - 1) * 0.5;
        for (int i = 0; i < NUM_BARS; i++) {
            double target_h = 3.0;
            if (app->smooth_level > 0.004) {
                double bell = sin(M_PI * (double)i / (double)(NUM_BARS - 1));
                double dist = fabs((double)i - mid);
                double wave = 0.45 + 0.35 * sin(t * 13.0 + i * 0.85) + 0.20 * cos(t * 8.3 - dist * 1.10);
                double energy = app->smooth_level * (0.45 + 0.85 * wave);
                target_h = 3.0 + 15.0 * (0.22 + 0.78 * bell) * fmin(1.0, energy);
            }
            double br = (target_h > app->bars[i]) ? 0.60 : 0.28;
            app->bars[i] += (target_h - app->bars[i]) * fmin(1.0, br * dt * 60.0);
            if (target_h == 3.0 && app->bars[i] < 3.08) app->bars[i] = 3.0;
            if (app->bars[i] < 3.0) app->bars[i] = 3.0;
            if (app->bars[i] > 18.0) app->bars[i] = 18.0;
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
    app->pill_h = 30;
    if (st == STATE_RECORDING) {
        app->pill_w = 126;
    } else if (st == STATE_ORGANIZING) {
        int tw = 0, th = 0;
        measure_text(app->area, "Sans", 13.0, "智能整理中", &tw, &th);
        app->pill_w = (tw + 48 > 126) ? (tw + 48) : 126;
    } else if (st == STATE_TOAST_UNDO) {
        int w1 = 0, h1 = 0, key_w = 0, key_h = 0, w2 = 0, h2 = 0;
        measure_text(app->area, "Sans", 12.0, "已整理，按", &w1, &h1);
        measure_text(app->area, "Monospace Bold", 10.5, "Ctrl+Z", &key_w, &key_h);
        measure_text(app->area, "Sans", 12.0, "恢复原文", &w2, &h2);
        int kw = key_w + 10;
        app->pill_w = 2 + 12 + 10 + 7 + w1 + 6 + kw + 6 + w2 + 14;
    } else if (st == STATE_TOAST_UNDO_DONE) {
        int tw = 0, th = 0;
        measure_text(app->area, "Sans", 12.0, "已恢复原文", &tw, &th);
        app->pill_w = 2 + 12 + 10 + 8 + tw + 14;
    } else {
        int tw = 0, th = 0;
        measure_text(app->area, "Sans", 12.0, "请点击输入框后再唤起语音", &tw, &th);
        app->pill_w = 2 + 12 + 5 + 9 + tw + 14;
    }
}

static void set_state(App *app, OverlayState st, guint auto_hide_ms) {
    cancel_hide_timer(app);
    if (st == STATE_HIDDEN) {
        hide_overlay(app, FALSE);
        return;
    }
    refresh_theme(app, FALSE);
    gboolean was_hidden = (app->state == STATE_HIDDEN || !gtk_widget_get_visible(app->win));
    app->state = st;
    app->hiding = FALSE;
    if (st == STATE_RECORDING && was_hidden) {
        app->has_live_audio = FALSE;
        app->noise_floor = 0.020;
        app->peak_ref = 0.22;
        app->smooth_level = app->demo_mode ? 0.68 : 0.0;
        app->target_level = 0.0;
        for (int i = 0; i < NUM_BARS; i++) {
            if (app->demo_mode) {
                double bell = sin(M_PI * (double)i / (double)(NUM_BARS - 1));
                double wv = 0.68 + 0.30 * sin(i * 0.78);
                app->bars[i] = fmax(3.0, fmin(18.0, 3.0 + 15.0 * (0.14 + 0.86 * bell) * wv));
            } else {
                app->bars[i] = 3.0;
            }
        }
    }
    compute_pill_size(app, st);
    int total_w = app->pill_w + 2 * FRAME_MARGIN;
    int total_h = app->pill_h + 2 * FRAME_MARGIN;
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

static void on_draw(GtkDrawingArea *area, cairo_t *cr, int width, int height, gpointer data) {
    (void)area;
    App *app = data;
    cairo_save(cr);
    cairo_set_operator(cr, CAIRO_OPERATOR_CLEAR);
    cairo_paint(cr);
    cairo_restore(cr);
    if (app->state == STATE_HIDDEN || app->alpha <= 0.001) return;

    const ThemeColors *th = &app->theme;
    double a = app->alpha;
    double pw = (double)app->pill_w;
    double ph = (double)app->pill_h;
    double px = floor(((double)width - pw) * 0.5 + 0.5);
    double py = floor(((double)height - ph) * 0.5 + (1.0 - a) * 3.0 + 0.5);
    double cy = py + ph * 0.5;

    // Flat pure-black sharp container + 1px #242424 frame + 2px left theme accent bar
    cairo_set_source_rgba(cr, 0.0, 0.0, 0.0, a);
    cairo_rectangle(cr, px, py, pw, ph);
    cairo_fill(cr);

    cairo_set_source_rgba(cr, 0.141, 0.141, 0.141, a);
    cairo_set_line_width(cr, 1.0);
    cairo_rectangle(cr, px + 0.5, py + 0.5, pw - 1.0, ph - 1.0);
    cairo_stroke(cr);

    cairo_set_source_rgba(cr, th->accent.r, th->accent.g, th->accent.b, a);
    cairo_rectangle(cr, px, py, 2.0, ph);
    cairo_fill(cr);

    if (app->state == STATE_RECORDING) {
        cairo_set_source_rgba(cr, th->rec.r, th->rec.g, th->rec.b, a);
        cairo_rectangle(cr, px + 12.0, floor(cy - 2.5 + 0.5), 5.0, 5.0);
        cairo_fill(cr);

        const double bar_w = 3.0;
        const double step = 6.5;
        const double sx = px + 29.0;
        for (int i = 0; i < NUM_BARS; i++) {
            gboolean is_inner = (i >= 2 && i <= NUM_BARS - 3);
            Rgb col = is_inner ? th->accent : th->accent_dim;
            cairo_set_source_rgba(cr, col.r, col.g, col.b, 0.95 * a);
            double bh = floor(app->bars[i] + 0.5);
            double bx = floor(sx + (double)i * step + 0.5);
            double by = floor(cy - bh * 0.5 + 0.5);
            cairo_rectangle(cr, bx, by, bar_w, bh);
            cairo_fill(cr);
        }
    } else if (app->state == STATE_ORGANIZING) {
        double cy_txt = cy - 1.0;
        draw_pixel_matrix(cr, px + 19.5, cy_txt, th, app->anim_t, a);
        draw_text_at(cr, app->area, "Sans", 13.0, "智能整理中", px + 34.0, cy_txt, th->fg, 0.95 * a);

        double rail_x = px + 2.0;
        double rail_y = py + ph - 2.0;
        double rail_w = pw - 3.0;
        cairo_save(cr);
        cairo_rectangle(cr, rail_x, rail_y, rail_w, 2.0);
        cairo_clip(cr);

        cairo_set_source_rgba(cr, th->rail_bg.r, th->rail_bg.g, th->rail_bg.b, a);
        cairo_rectangle(cr, rail_x, rail_y, rail_w, 2.0);
        cairo_fill(cr);

        const double sweep_w = 34.0;
        double phase = fmod(app->anim_t * 0.85, 1.0);
        if (phase < 0.0) phase += 1.0;
        double sweep_x = (rail_x - sweep_w) + phase * (rail_w + sweep_w);
        cairo_set_source_rgba(cr, th->accent.r, th->accent.g, th->accent.b, a);
        cairo_rectangle(cr, sweep_x, rail_y, sweep_w, 2.0);
        cairo_fill(cr);
        cairo_restore(cr);
    } else if (app->state == STATE_TOAST_UNDO) {
        int w1 = 0, h1 = 0, key_w = 0, key_h = 0;
        measure_text(app->area, "Sans", 12.0, "已整理，按", &w1, &h1);
        measure_text(app->area, "Monospace Bold", 10.5, "Ctrl+Z", &key_w, &key_h);

        draw_undo_glyph(cr, px + 18.0, cy, th->accent, a);
        draw_text_at(cr, app->area, "Sans", 12.0, "已整理，按", px + 31.0, cy, th->fg, 0.95 * a);

        double kx = floor(px + 31.0 + (double)w1 + 6.0 + 0.5);
        double kw = (double)(key_w + 10);
        double kh = 18.0;
        double ky = floor(cy - kh * 0.5 + 0.5);
        cairo_set_source_rgba(cr, th->accent.r, th->accent.g, th->accent.b, a);
        cairo_rectangle(cr, kx, ky, kw, kh);
        cairo_fill(cr);

        draw_text_at(cr, app->area, "Monospace Bold", 10.5, "Ctrl+Z",
                     kx + (kw - (double)key_w) * 0.5, cy, th->key_fg, a);
        draw_text_at(cr, app->area, "Sans", 12.0, "恢复原文", kx + kw + 6.0, cy, th->fg_muted, 0.95 * a);
    } else if (app->state == STATE_TOAST_UNDO_DONE) {
        draw_check_glyph(cr, px + 18.0, cy, th->accent, a);
        draw_text_at(cr, app->area, "Sans", 12.0, "已恢复原文", px + 32.0, cy, th->fg, 0.95 * a);
    } else {
        cairo_set_source_rgba(cr, th->rec.r, th->rec.g, th->rec.b, a);
        cairo_rectangle(cr, px + 14.0, floor(cy - 2.5 + 0.5), 5.0, 5.0);
        cairo_fill(cr);
        draw_text_at(cr, app->area, "Sans", 12.0, "请点击输入框后再唤起语音", px + 28.0, cy, th->fg, 0.95 * a);
    }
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

static gboolean on_reload_theme_signal(gpointer data) {
    App *app = data;
    refresh_theme(app, TRUE);
    if (app->area && gtk_widget_get_visible(app->win))
        gtk_widget_queue_draw(app->area);
    return G_SOURCE_CONTINUE;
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
    app.noise_floor = 0.020;
    app.peak_ref = 0.22;
    for (int i = 0; i < NUM_BARS; i++) app.bars[i] = 3.0;
    refresh_theme(&app, TRUE);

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
    g_unix_signal_add(SIGUSR1, on_reload_theme_signal, &app);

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
    gtk_window_destroy(GTK_WINDOW(app.win));
    g_main_loop_unref(app.loop);
    return 0;
}
