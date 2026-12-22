// wallpaper.h: the picture behind the top screen (and, if you choose, the bottom one).
// The relay sends it once per connection, and again when you pick a new one in the
// config app: a "wallpaper" line, then 400 x 240 pixels (RGB565). The "theme"
// message that follows names it, or says "" when there is none.
#pragma once
#include <jansson.h>
#include <stdbool.h>
#include "theme.h"

void wallpaper_init(void);
void wallpaper_exit(void);   // frees the texture; call before C2D_Fini()

// Called with every message from the relay. "wallpaper" keeps the pixels; "theme"
// says which picture is on (it returns false for "theme", so theme_handle() sees it too).
bool wallpaper_handle(const char *type, json_t *msg);

bool wallpaper_on(void);     // there is a picture to show

// Draw the whole picture on the top screen, or its middle 320 pixels on the
// bottom one, with darken (0-255) of black laid over it.
void wallpaper_draw_top(u8 darken);
void wallpaper_draw_bottom(u8 darken);
