#include "ui.h"
#include <math.h>   // sinf, cosf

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
// ---- Rounded shapes ----

// A quarter circle as a fan of triangles from the corner's centre (cx, cy).
// start is the angle the quarter begins at, in radians.
static void quarter(float cx, float cy, float radius, float start, u32 color)
{
    const int steps = 4;   // enough for the small corners we draw
    for (int i = 0; i < steps; i++) {
        float a0 = start + (float)M_PI / 2 * i / steps;
        float a1 = start + (float)M_PI / 2 * (i + 1) / steps;
        C2D_DrawTriangle(cx, cy, color,
                         cx + cosf(a0) * radius, cy + sinf(a0) * radius, color,
                         cx + cosf(a1) * radius, cy + sinf(a1) * radius, color, 0);
    }
}

void ui_round_rect(Rect r, float radius, u32 color)
{
    if (radius * 2 > r.w)
        radius = r.w / 2;
    if (radius * 2 > r.h)
        radius = r.h / 2;
    if (radius < 1) {
        C2D_DrawRectSolid(r.x, r.y, 0, r.w, r.h, color);
        return;
    }
    // A tall middle strip, two side strips between the corners, then the corners.
    C2D_DrawRectSolid(r.x + radius, r.y, 0, r.w - 2 * radius, r.h, color);
    C2D_DrawRectSolid(r.x, r.y + radius, 0, radius, r.h - 2 * radius, color);
    C2D_DrawRectSolid(r.x + r.w - radius, r.y + radius, 0, radius, r.h - 2 * radius, color);
    float right = r.x + r.w - radius, bottom = r.y + r.h - radius;
    quarter(r.x + radius, r.y + radius, radius, (float)M_PI, color);         // top left
    quarter(right, r.y + radius, radius, (float)M_PI * 1.5f, color);         // top right
    quarter(right, bottom, radius, 0, color);                               // bottom right
    quarter(r.x + radius, bottom, radius, (float)M_PI / 2, color);          // bottom left
}

void ui_round_box(Rect r, float radius, u32 fill, u32 line)
{
    ui_round_rect(r, radius, line);
    Rect inside = { r.x + 1, r.y + 1, r.w - 2, r.h - 2 };
    ui_round_rect(inside, radius - 1, fill);
}

void ui_ring(float cx, float cy, float outer, float inner, float frac, u32 color)
{
    const int steps = 64;   // pieces in a whole ring
    if (frac > 1)
        frac = 1;
    int count = (int)(steps * frac + 0.5f);
    for (int i = 0; i < count; i++) {
        // Angles start at the top (-90 degrees) and go clockwise.
        float a0 = -(float)M_PI / 2 + 2 * (float)M_PI * i / steps;
        float a1 = -(float)M_PI / 2 + 2 * (float)M_PI * (i + 1) / steps;
        float ox0 = cx + cosf(a0) * outer, oy0 = cy + sinf(a0) * outer;
        float ox1 = cx + cosf(a1) * outer, oy1 = cy + sinf(a1) * outer;
        float ix0 = cx + cosf(a0) * inner, iy0 = cy + sinf(a0) * inner;
        float ix1 = cx + cosf(a1) * inner, iy1 = cy + sinf(a1) * inner;
        C2D_DrawTriangle(ox0, oy0, color, ox1, oy1, color, ix0, iy0, color, 0);
        C2D_DrawTriangle(ix0, iy0, color, ox1, oy1, color, ix1, iy1, color, 0);
    }
}

// The same colour with this alpha (kept here so ui.c needs nothing from theme.c).
static u32 with_alpha(u32 color, u8 alpha)
{
    return (color & 0x00FFFFFF) | ((u32)alpha << 24);
}

// A quarter of a 1 px circle line, for the corners of ui_shine()'s edge.
static void quarter_line(float cx, float cy, float radius, float start, u32 color)
{
    const int steps = 6;
    for (int i = 0; i < steps; i++) {
        float a0 = start + (float)M_PI / 2 * i / steps;
        float a1 = start + (float)M_PI / 2 * (i + 1) / steps;
        float c0 = cosf(a0), s0 = sinf(a0), c1 = cosf(a1), s1 = sinf(a1);
        C2D_DrawTriangle(cx + c0 * radius, cy + s0 * radius, color, cx + c1 * radius, cy + s1 * radius, color,
                         cx + c0 * (radius - 1), cy + s0 * (radius - 1), color, 0);
        C2D_DrawTriangle(cx + c0 * (radius - 1), cy + s0 * (radius - 1), color, cx + c1 * radius, cy + s1 * radius,
                         color, cx + c1 * (radius - 1), cy + s1 * (radius - 1), color, 0);
    }
}

void ui_shine(Rect r, float radius, u32 shine)
{
    if (radius * 2 > r.w)
        radius = r.w / 2;
    if (radius * 2 > r.h)
        radius = r.h / 2;
    u32 top = with_alpha(shine, 0xA0), side = with_alpha(shine, 0x48), low = with_alpha(shine, 0x28);
    // The edge all the way round: brightest on top, where the light comes from, faint at
    // the bottom. Pills (radius = half the height) are all corners and no sides.
    float right = r.x + r.w - radius, bottom = r.y + r.h - radius;
    C2D_DrawRectSolid(r.x + radius, r.y, 0, r.w - 2 * radius, 1, top);
    C2D_DrawRectSolid(r.x + radius, r.y + r.h - 1, 0, r.w - 2 * radius, 1, low);
    if (r.h > 2 * radius) {
        C2D_DrawRectSolid(r.x, r.y + radius, 0, 1, r.h - 2 * radius, side);
        C2D_DrawRectSolid(r.x + r.w - 1, r.y + radius, 0, 1, r.h - 2 * radius, side);
    }
    if (radius >= 1) {
        quarter_line(r.x + radius, r.y + radius, radius, (float)M_PI, top);          // top left
        quarter_line(right, r.y + radius, radius, (float)M_PI * 1.5f, top);          // top right
        quarter_line(right, bottom, radius, 0, low);                                 // bottom right
        quarter_line(r.x + radius, bottom, radius, (float)M_PI / 2, low);            // bottom left
    }
    // The sheen: light on the top 40%, fading to nothing, kept clear of the round corners.
    float inset = radius * 0.5f > 2 ? radius * 0.5f : 2;
    u32 light = with_alpha(shine, 0x22), none = with_alpha(shine, 0x00);
    C2D_DrawRectangle(r.x + inset, r.y + 2, 0, r.w - 2 * inset, r.h * 0.4f, light, light, none, none);
}

void ui_liquid_bg(float w, float h, u32 bg, u32 bg2, u32 glow1, u32 glow2)
{
    C2D_DrawRectangle(0, 0, 0, w, h, bg, bg, bg2, bg2);
    // A soft glow is three see-through circles, one inside the other.
    for (int i = 0; i < 3; i++) {
        float grow = 1.0f - i * 0.25f;
        C2D_DrawCircleSolid(w * 0.18f, h * 0.2f, 0, 110 * grow, with_alpha(glow1, 0x1C));
        C2D_DrawCircleSolid(w * 0.85f, h * 0.9f, 0, 120 * grow, with_alpha(glow2, 0x1C));
    }
}
