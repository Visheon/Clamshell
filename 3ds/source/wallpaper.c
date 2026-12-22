#include "wallpaper.h"
#include "net.h"
#include "ui.h"

#include <stdio.h>
#include <string.h>

#define WALL_W 400
#define WALL_H 240
#define WALL_BYTES (WALL_W * WALL_H * 2)
// GPU textures must be a power of two wide and high, so the picture sits in the
// top-left corner of a 512 x 256 one.
#define TEX_W 512
#define TEX_H 256

static C3D_Tex tex;
static bool tex_made;
static char have[16];   // id of the pixels in tex, "" for none
static char want[16];   // id the theme names, "" for no wallpaper

// The part of the texture the picture fills. Texture rows count from the bottom,
// so the top edge is 1.0 and the bottom one is 1 - 240 / 256.
static const Tex3DS_SubTexture TOP_SUB = {
    WALL_W, WALL_H, 0.0f, 1.0f, WALL_W / (float)TEX_W, 1.0f - WALL_H / (float)TEX_H };
// The bottom screen is 320 wide: the middle of the picture, from x = 40 to 360.
static const Tex3DS_SubTexture BOTTOM_SUB = {
    320, WALL_H, 40.0f / TEX_W, 1.0f, 360.0f / TEX_W, 1.0f - WALL_H / (float)TEX_H };

void wallpaper_init(void)
{
    have[0] = want[0] = '\0';
}

void wallpaper_exit(void)
{
    if (tex_made)
        C3D_TexDelete(&tex);
    tex_made = false;
}

// New pixels: copy them into the texture in the GPU's tiled order (see load_art in media.c).
static void load_pixels(json_t *msg)
{
    size_t len;
    const u16 *pixels = net_payload(&len);
    if (!pixels || len != WALL_BYTES || json_integer_value(json_object_get(msg, "w")) != WALL_W
            || json_integer_value(json_object_get(msg, "h")) != WALL_H)
        return;   // not a size we can use
    if (!tex_made) {
        if (!C3D_TexInit(&tex, TEX_W, TEX_H, GPU_RGB565))
            return;   // no memory: no wallpaper, the theme's background shows instead
        C3D_TexSetFilter(&tex, GPU_LINEAR, GPU_LINEAR);
        tex_made = true;
    }
    u16 *dst = tex.data;
    for (int y = 0; y < WALL_H; y++) {
        for (int x = 0; x < WALL_W; x++) {
            // 8 x 8 tiles, each in a "Z" order: the same bit shuffle as the album art.
            int tile = (y / 8) * (TEX_W / 8) + x / 8;
            int in_tile = (x & 1) | ((y & 1) << 1) | ((x & 2) << 1) | ((y & 2) << 2)
                        | ((x & 4) << 2) | ((y & 4) << 3);
            dst[tile * 64 + in_tile] = pixels[y * WALL_W + x];
        }
    }
    C3D_TexFlush(&tex);
    const char *id = json_string_value(json_object_get(msg, "id"));
    snprintf(have, sizeof have, "%s", id ? id : "");
}

bool wallpaper_handle(const char *type, json_t *msg)
{
    if (strcmp(type, "wallpaper") == 0) {
        load_pixels(msg);
        return true;
    }
    if (strcmp(type, "theme") == 0) {
        const char *id = json_string_value(json_object_get(msg, "wallpaper"));
        snprintf(want, sizeof want, "%s", id ? id : "");
    }
    return false;   // the theme message goes on to theme_handle() as well
}

bool wallpaper_on(void)
{
    return tex_made && want[0] && strcmp(want, have) == 0;
}

static void draw(const Tex3DS_SubTexture *sub, float w, u8 darken)
{
    if (!wallpaper_on())
        return;
    C2D_Image image = { &tex, sub };
    C2D_DrawImageAt(image, 0, 0, 0, NULL, 1.0f, 1.0f);
    if (darken)
        C2D_DrawRectSolid(0, 0, 0, w, SCREEN_H, C2D_Color32(0, 0, 0, darken));
}

void wallpaper_draw_top(u8 darken)
{
    draw(&TOP_SUB, TOP_W, darken);
}

void wallpaper_draw_bottom(u8 darken)
{
    draw(&BOTTOM_SUB, BOTTOM_W, darken);
}
