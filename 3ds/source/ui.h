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