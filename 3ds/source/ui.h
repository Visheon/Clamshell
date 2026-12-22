// ui.h: small drawing helpers shared by every screen.
#pragma once
#include <3ds.h>
#include <citro2d.h>
#include <stdbool.h>

#define TOP_W    400.0f
#define BOTTOM_W 320.0f
#define SCREEN_H 240.0f

typedef struct {
    float x, y, w, h;
} Rect;

void  ui_init(void);         // make the text buffers; call once after C2D_Prepare()
void  ui_exit(void);
void  ui_begin_frame(void);  // call once per frame, before drawing any text

// Draw one line of text. flags: 0, C2D_AlignCenter or C2D_AlignRight.
void  ui_text(const char *str, float x, float y, float size, u32 flags, u32 color);

// How wide a line of text would be on screen, in pixels.
float ui_text_width(const char *str, float size);

// A filled box with a centred label.
void  ui_button(Rect r, const char *label, u32 fill, u32 text_color);

// True if the stylus position is inside the rectangle.
bool  ui_hit(Rect r, touchPosition touch);

// A filled rectangle with rounded corners. Made of pieces that never overlap, so a
// see-through colour comes out even all over.
void  ui_round_rect(Rect r, float radius, u32 color);

// A rounded box with a 1 px outline: the outline colour, then the fill inside it.
// Both colours should be solid (alpha 255).
void  ui_round_box(Rect r, float radius, u32 fill, u32 line);

// Part of a ring around (cx, cy), from the top going clockwise. frac 1 = all the way round.
// Liquid Glass: a light edge (bright along the top) and a soft sheen over a card
// that is already drawn. shine is the light's colour, usually white.
void  ui_shine(Rect r, float radius, u32 shine);

// Liquid Glass's background: bg fading to bg2 from top to bottom, with two soft
// glows (glow1 top left, glow2 bottom right). w x h is the screen.
void  ui_liquid_bg(float w, float h, u32 bg, u32 bg2, u32 glow1, u32 glow2);

void  ui_ring(float cx, float cy, float outer, float inner, float frac, u32 color);
