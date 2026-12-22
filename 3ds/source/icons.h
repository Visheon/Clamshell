// icons.h: the line icons for pages, buttons, panels and the gear.
// The pictures are 48 x 48 white lines in 3ds/gfx/icons, packed into one texture
// (gfx/iconset.t3s) when the app is built. The relay names an icon ("music",
// "mic-off", ...) and icon_find() turns the name into its place in that texture.
// Drawing tints the white lines any colour, so one picture serves every theme.
#pragma once
#include <3ds.h>
#include <stdbool.h>

// The icons the app itself uses, by their place in NAMES (icons.c). The rest only
// come from the relay by name.
typedef enum {
    ICON_MUSIC = 0, ICON_PLAY = 1, ICON_PAUSE = 2, ICON_PREV = 3, ICON_NEXT = 4,
    ICON_VOL_DOWN = 6, ICON_VOL_UP = 7, ICON_MIC = 8, ICON_HEADPHONES = 10, ICON_CAMERA = 25,
    ICON_CHAT = 41, ICON_GLOBE = 42, ICON_MONITOR = 93, ICON_CPU = 94, ICON_FOLDER = 95,
    ICON_GAUGE = 98, ICON_BOLT = 100, ICON_GEAR = 101, ICON_HOME = 137, ICON_STAR = 138,
    ICON_PLUS = 161,
} IconId;

bool icons_init(void);   // load the texture; call once after C2D_Prepare()
void icons_exit(void);

// The icon with this name, or fallback if there is none (an older 3DS app and a newer relay).
int  icon_find(const char *name, int fallback);

// Draw icon number id as a size x size square at (x, y), in one colour.
void icon_draw(int id, float x, float y, float size, u32 color);
