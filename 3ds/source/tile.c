#include "tile.h"
#include "icons.h"

#include <stdlib.h>   // abs()
#include <string.h>

#define LABEL_BYTES 100

void tile_label(const char *label, float cx, float y, float max_w, float size, u32 color)
{
    float w = ui_text_width(label, size);

    // Find the space closest to the middle of the label.
    const char *split = NULL;
    int len = strlen(label);
    for (int i = 0; i < len; i++)
        if (label[i] == ' ' && (!split || abs(i - len / 2) < abs((int)(split - label) - len / 2)))
            split = label + i;

    if (w <= max_w || !split || len >= LABEL_BYTES) {
        if (w > max_w)
            size *= max_w / w;   // one long word: shrink it until it fits
        ui_text(label, cx, y, size, C2D_AlignCenter, color);
        return;
    }

    char first[LABEL_BYTES];
    int n = split - label;
    memcpy(first, label, n);
    first[n] = '\0';
    const char *second = split + 1;
    float widest = ui_text_width(first, size);
    if (ui_text_width(second, size) > widest)
        widest = ui_text_width(second, size);
    if (widest > max_w)
        size *= max_w / widest;
    ui_text(first, cx, y, size, C2D_AlignCenter, color);
    ui_text(second, cx, y + size * 28, size, C2D_AlignCenter, color);   // glyphs are ~30 px * size tall
}

// A tile's base: filled with a line round it, or, in Liquid Glass, see-through with a light edge
// (a line under a see-through fill would show through it).
static void base(const Theme *th, Rect r, u32 fill, u32 line)
{
    if (th->liquid) {
        ui_round_rect(r, TILE_RADIUS, fill);
        ui_shine(r, TILE_RADIUS, th->shine);
    } else {
        ui_round_box(r, TILE_RADIUS, fill, line);
    }
}

void tile_draw(const Theme *th, Rect r, int icon, u32 color, const char *label, bool pressed)
{
    // Small tiles (a 4 x 3 grid) get a smaller icon and text.
    bool small = r.h < 60;   // 3 x 3 and 4 x 3 grids
    float icon_size = small ? 16 : 22;
    float text_size = small ? 0.4f : 0.45f;
    u32 icon_color = color, text_color = th->text;

    if (pressed) {
        // While the PC runs it: the whole tile in its colour, whatever the style.
        ui_round_rect(r, TILE_RADIUS, color);
        icon_color = text_color = theme_on(color);
    } else if (th->tiles == TILES_TINTED) {
        base(th, r, theme_mix(th->card, color, 0.14f), theme_mix(th->card, color, 0.44f));
    } else if (th->tiles == TILES_SOLID) {
        ui_round_rect(r, TILE_RADIUS, color);
        icon_color = text_color = theme_on(color);
    } else if (th->tiles == TILES_OUTLINE) {
        ui_round_box(r, TILE_RADIUS, th->bg, color);
    } else {
        // Badge: a quiet tile, a coloured square behind the icon and a strip along the bottom.
        base(th, r, th->card, th->border);
        icon_size = small ? 13 : 17;
        float badge = small ? 19 : 26;
        Rect square = { r.x + (r.w - badge) / 2, r.y + r.h / 2 - badge + (small ? 1 : -1), badge, badge };
        ui_round_rect(square, 5, theme_mix(th->card, color, 0.18f));
        C2D_DrawRectSolid(r.x + 3, r.y + r.h - 3, 0, r.w - 6, 2, color);
        icon_draw(icon, square.x + (badge - icon_size) / 2, square.y + (badge - icon_size) / 2, icon_size, icon_color);
        tile_label(label, r.x + r.w / 2, square.y + badge + (small ? 2 : 4), r.w - 8, text_size, text_color);
        return;
    }
    float icon_y = r.y + r.h / 2 - icon_size - (small ? 0 : 2);
    icon_draw(icon, r.x + (r.w - icon_size) / 2, icon_y, icon_size, icon_color);
    tile_label(label, r.x + r.w / 2, icon_y + icon_size + (small ? 2 : 4), r.w - 8, text_size, text_color);
}
