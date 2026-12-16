// theme.h: every colour the app draws with lives here.
// Rule for the whole project: no draw call uses a hard-coded colour.
// Later (milestone 10) the relay will send a theme.json and we fill this
// struct from it; for now theme_default() gives the built-in dark theme.
#pragma once
#include <citro2d.h>   // for u32 and C2D_Color32

typedef struct {
    u32 bg;      // screen background
    u32 card;    // panels / buttons
    u32 border;  // outlines and dividers
    u32 text;    // main text
    u32 muted;   // secondary text
    u32 accent;  // highlights (Clamshell orange)
    u32 good;    // "connected" and other OK states
    u32 bad;     // errors and lost connection
    float radius; // corner radius, used once we draw rounded cards
} Theme;

// Fills a Theme with the default dark values from the plan.
Theme theme_default(void);
