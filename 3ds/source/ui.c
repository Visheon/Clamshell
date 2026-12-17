#include "ui.h"

static C2D_TextBuf draw_buf;     // text drawn this frame, cleared every frame
static C2D_TextBuf measure_buf;  // scratch space for ui_text_width()

void ui_init(void)
{
    draw_buf = C2D_TextBufNew(4096);   // room for 4096 glyphs per frame
    measure_buf = C2D_TextBufNew(256);
}

void ui_exit(void)
{
    C2D_TextBufDelete(draw_buf);
    C2D_TextBufDelete(measure_buf);
}

void ui_begin_frame(void)
{
    C2D_TextBufClear(draw_buf);
}

void ui_text(const char *str, float x, float y, float size, u32 flags, u32 color)
{
    C2D_Text text;
    C2D_TextParse(&text, draw_buf, str);
    C2D_TextOptimize(&text);
    C2D_DrawText(&text, flags | C2D_WithColor, x, y, 0, size, size, color);
}

float ui_text_width(const char *str, float size)
{
    C2D_Text text;
    float w = 0, h = 0;
    C2D_TextBufClear(measure_buf);
    C2D_TextParse(&text, measure_buf, str);
    C2D_TextGetDimensions(&text, size, size, &w, &h);
    return w;
}

void ui_button(Rect r, const char *label, u32 fill, u32 text_color)
{
    C2D_DrawRectSolid(r.x, r.y, 0, r.w, r.h, fill);
    // System font glyphs are about 30 px tall at size 1.0, so 0.55 is about 16 px.
    ui_text(label, r.x + r.w / 2, r.y + r.h / 2 - 9, 0.55f, C2D_AlignCenter, text_color);
}

bool ui_hit(Rect r, touchPosition touch)
{
    return touch.px >= r.x && touch.px < r.x + r.w &&
           touch.py >= r.y && touch.py < r.y + r.h;
}