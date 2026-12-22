#include "theme.h"

#include <stddef.h>   // offsetof
#include <stdio.h>    // snprintf
#include <stdlib.h>   // strtoul
#include <string.h>   // strcmp, strlen

#define CLAMP_PERCENT(v) ((v) < 0 ? 0 : (v) > 100 ? 100 : (v))

// C2D_Color32(r, g, b, a) packs four 0-255 values into one u32.
// The hex values match "Clamshell Dark" in the relay's theme.py.
Theme theme_default(void)
{
    Theme t = {
        .bg        = C2D_Color32(0x12, 0x15, 0x1C, 0xFF), // #12151C
        .card      = C2D_Color32(0x1B, 0x1F, 0x29, 0xFF), // #1B1F29
        .border    = C2D_Color32(0x2A, 0x2F, 0x3B, 0xFF), // #2A2F3B
        .text      = C2D_Color32(0xE8, 0xEA, 0xF0, 0xFF), // #E8EAF0
        .muted     = C2D_Color32(0x9A, 0xA3, 0xB5, 0xFF), // #9AA3B5
        .accent    = C2D_Color32(0xFF, 0x8A, 0x3D, 0xFF), // #FF8A3D
        .bar       = C2D_Color32(0x0C, 0x0E, 0x13, 0xFF), // #0C0E13
        .on_accent = C2D_Color32(0x14, 0x16, 0x1B, 0xFF), // #14161B
        .good      = C2D_Color32(0x4A, 0xDE, 0x80, 0xFF), // #4ADE80
        .bad       = C2D_Color32(0xF8, 0x71, 0x71, 0xFF), // #F87171
        .shine     = C2D_Color32(0xFF, 0xFF, 0xFF, 0xFF), // #FFFFFF
        .bottom    = C2D_Color32(0x12, 0x15, 0x1C, 0xFF), // = bg
        .bar_text  = C2D_Color32(0x9A, 0xA3, 0xB5, 0xFF), // = muted
        .ring_track  = C2D_Color32(0x2A, 0x2F, 0x3B, 0xFF), // = border
        .ring_centre = C2D_Color32(0x1B, 0x1F, 0x29, 0x00), // clear
        .tiles     = TILES_BADGE,
        .status    = STATUS_CARDS,
        .glass     = 166,   // 65%
        .darken    = 51,    // 20%
        .wallpaper_bottom = false,
        .name      = "Clamshell Dark",
    };
    return t;
}

// ---- Colour sums ----

// The four channels of a C2D colour: red is the lowest byte, alpha the highest.
#define RED(c)   ((c) & 0xFF)
#define GREEN(c) (((c) >> 8) & 0xFF)
#define BLUE(c)  (((c) >> 16) & 0xFF)
#define ALPHA(c) (((c) >> 24) & 0xFF)

u32 theme_mix(u32 a, u32 b, float amount)
{
    float keep = 1.0f - amount;
    return C2D_Color32((u8)(RED(a) * keep + RED(b) * amount), (u8)(GREEN(a) * keep + GREEN(b) * amount),
                       (u8)(BLUE(a) * keep + BLUE(b) * amount), (u8)(ALPHA(a) * keep + ALPHA(b) * amount));
}

u32 theme_alpha(u32 color, u8 alpha)
{
    return (color & 0x00FFFFFF) | ((u32)alpha << 24);
}

u32 theme_on(u32 color)
{
    // Rough brightness, 0-255. Bright colours (orange, green, amber) get dark text.
    int light = (RED(color) * 299 + GREEN(color) * 587 + BLUE(color) * 114) / 1000;
    return light > 150 ? C2D_Color32(0x14, 0x16, 0x1B, 0xFF) : C2D_Color32(0xFF, 0xFF, 0xFF, 0xFF);
}

// ---- The "theme" message ----

// "#FF8A3D" -> a C2D colour. Leaves *out alone and returns false for anything else.
static bool parse_hex(const char *text, u32 *out)
{
    if (!text || text[0] != '#' || strlen(text) != 7)
        return false;
    char *end;
    unsigned long value = strtoul(text + 1, &end, 16);
    if (*end != '\0')
        return false;
    *out = C2D_Color32((value >> 16) & 0xFF, (value >> 8) & 0xFF, value & 0xFF, 0xFF);
    return true;
}

bool theme_parse_color(const char *text, u32 *out)
{
    return parse_hex(text, out);
}

// One of names[] -> its index, or fallback if the text isn't one of them.
static int pick(const char *text, const char *const *names, int count, int fallback)
{
    for (int i = 0; text && i < count; i++)
        if (strcmp(text, names[i]) == 0)
            return i;
    return fallback;
}

bool theme_handle(const char *type, json_t *msg, Theme *theme)
{
    if (strcmp(type, "theme") != 0)
        return false;

    // Every colour the message names; one it leaves out keeps its old value.
    static const struct { const char *key; size_t offset; } COLORS[] = {
        { "bg", offsetof(Theme, bg) }, { "surface", offsetof(Theme, card) },
        { "line", offsetof(Theme, border) }, { "text", offsetof(Theme, text) },
        { "muted", offsetof(Theme, muted) }, { "accent", offsetof(Theme, accent) },
        { "bar", offsetof(Theme, bar) }, { "on_accent", offsetof(Theme, on_accent) },
        { "good", offsetof(Theme, good) }, { "bad", offsetof(Theme, bad) },
        { "shine", offsetof(Theme, shine) },
    };
    json_t *colors = json_object_get(msg, "colors");
    // Relays from before these colours existed don't send them: copy bg and muted.
    bool has_bottom = json_is_string(json_object_get(colors, "bottom"));
    bool has_bar_text = json_is_string(json_object_get(colors, "bar_text"));
    for (size_t i = 0; i < sizeof COLORS / sizeof COLORS[0]; i++) {
        u32 *slot = (u32 *)((char *)theme + COLORS[i].offset);
        parse_hex(json_string_value(json_object_get(colors, COLORS[i].key)), slot);
    }

    static const char *const TILE_NAMES[] = { "badge", "tinted", "solid", "outline" };
    static const char *const STATUS_NAMES[] = { "cards", "rings", "minimal" };
    theme->tiles = pick(json_string_value(json_object_get(msg, "tiles")), TILE_NAMES, 4, TILES_BADGE);
    theme->status = pick(json_string_value(json_object_get(msg, "status")), STATUS_NAMES, 3, STATUS_CARDS);
    // Percentages from the PC become 0-255 for the colour's alpha byte.
    json_int_t glass = json_integer_value(json_object_get(msg, "glass"));     // 0 if missing
    json_int_t darken = json_integer_value(json_object_get(msg, "darken"));
    theme->glass = glass > 0 && glass <= 100 ? (u8)(glass * 255 / 100) : 255;
    theme->darken = darken >= 0 && darken <= 100 ? (u8)(darken * 255 / 100) : 0;
    theme->wallpaper_bottom = json_is_true(json_object_get(msg, "wallpaper_bottom"));
    theme->bottom = theme->bg;
    theme->bar_text = theme->muted;
    if (has_bottom)
        parse_hex(json_string_value(json_object_get(colors, "bottom")), &theme->bottom);
    if (has_bar_text)
        parse_hex(json_string_value(json_object_get(colors, "bar_text")), &theme->bar_text);

    // The rings. Without a "rings" object: the line colour, each reading's colour, no disc.
    json_t *rings = json_object_get(msg, "rings");
    theme->ring_track = theme->border;
    theme->ring_centre = theme_alpha(theme->card, 0);
    theme->ring_fill_set = false;
    theme->ring_glass = false;
    if (json_is_object(rings)) {
        json_int_t track_alpha = json_integer_value(json_object_get(rings, "track_alpha"));
        json_int_t centre_alpha = json_integer_value(json_object_get(rings, "centre_alpha"));
        parse_hex(json_string_value(json_object_get(rings, "track")), &theme->ring_track);
        parse_hex(json_string_value(json_object_get(rings, "centre")), &theme->ring_centre);
        theme->ring_track = theme_alpha(theme->ring_track, (u8)(CLAMP_PERCENT(track_alpha) * 255 / 100));
        theme->ring_centre = theme_alpha(theme->ring_centre, (u8)(CLAMP_PERCENT(centre_alpha) * 255 / 100));
        theme->ring_fill_set = parse_hex(json_string_value(json_object_get(rings, "fill")), &theme->ring_fill);
        theme->ring_glass = json_is_true(json_object_get(rings, "glass"));
    }
    const char *finish = json_string_value(json_object_get(msg, "finish"));
    theme->liquid = finish && strcmp(finish, "glass") == 0;
    const char *name = json_string_value(json_object_get(msg, "name"));
    snprintf(theme->name, sizeof theme->name, "%s", name ? name : "Theme");
    return true;
}
