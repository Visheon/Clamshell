// theme.h: every colour the app draws with lives here.
// Rule for the whole project: no draw call uses a hard-coded colour.
// The relay sends a "theme" message (from theme.json on the PC) with every
// colour as "#RRGGBB"; theme_handle() fills this struct from it. Until then
// theme_default() gives the built-in Clamshell Dark.
#pragma once
#include <citro2d.h>   // for u32 and C2D_Color32
#include <jansson.h>
#include <stdbool.h>

// How a deck button looks (the config app's "Tile style").
typedef enum { TILES_BADGE, TILES_TINTED, TILES_SOLID, TILES_OUTLINE } TileStyle;
// How the Status panel looks.
typedef enum { STATUS_CARDS, STATUS_RINGS, STATUS_MINIMAL } StatusStyle;

typedef struct {
    u32 bg;         // screen background
    u32 card;       // panels / buttons ("surface" in theme.json)
    u32 border;     // outlines and dividers ("line")
    u32 text;       // main text
    u32 muted;      // secondary text
    u32 accent;     // highlights (Clamshell orange in the default theme)
    u32 bar;        // the bottom bar of page icons
    u32 on_accent;  // text drawn on the accent colour
    u32 good;       // "connected" and other OK states
    u32 bad;        // errors and lost connection
    u32 shine;      // the light edge and sheen on Liquid Glass cards
    u32 bottom;     // the bottom screen's background (bg unless the theme gives one)
    u32 bar_text;   // icons and words in the bottom bar (muted unless the theme gives one)
    // The Status panel's rings: the empty track, the fill (when ring_fill_set; else each
    // reading's own colour) and the disc inside (alpha 0 = clear). Alphas are baked in.
    u32 ring_track, ring_fill, ring_centre;
    bool ring_fill_set;
    bool ring_glass;   // liquid glass rings: light edges and a shine along the fill
    TileStyle tiles;
    StatusStyle status;
    u8  glass;      // 0-255: how solid cards are over the wallpaper
    u8  darken;     // 0-255: how much black goes over the wallpaper
    bool wallpaper_bottom;   // the wallpaper shows behind the deck too
    bool liquid;    // "finish": "glass": see-through cards with a light edge, a glowing background
    char name[32];  // "Clamshell Dark", shown on the 3DS's Settings page
} Theme;

// A solid colour that can go in a constant (C2D_Color32 is a function, so it can't).
#define THEME_RGB(r, g, b) ((u32)(r) | ((u32)(g) << 8) | ((u32)(b) << 16) | 0xFF000000u)

// Fills a Theme with the default dark values from the plan.
Theme theme_default(void);

// Called with every message from the relay. A "theme" message updates *theme
// and returns true; anything else returns false.
bool theme_handle(const char *type, json_t *msg, Theme *theme);

// Colour sums. Colours are C2D_Color32 values (red in the low byte, alpha in the high one).
u32 theme_mix(u32 a, u32 b, float amount);   // amount 0 = all a, 1 = all b
u32 theme_alpha(u32 color, u8 alpha);         // the same colour, see-through
u32 theme_on(u32 color);                      // dark or white text, whichever reads better on color
bool theme_parse_color(const char *text, u32 *out);   // "#FF8A3D" -> *out; false if it isn't one
