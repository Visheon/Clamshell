// tile.h: one deck button, drawn in the theme's tile style (Badge, Tinted, Solid
// or Outline). The deck and the Media page both use it, so they always match.
#pragma once
#include <stdbool.h>
#include "theme.h"
#include "ui.h"

#define TILE_RADIUS 6.0f

// Draw a button in rectangle r: its icon (an IconId or a number from icon_find())
// in color, and its label under it. pressed lights it up while the PC runs it.
void tile_draw(const Theme *th, Rect r, int icon, u32 color, const char *label, bool pressed);

// Draw a label with its top at y, centred on cx, on two lines if it needs them, shrunk to fit max_w.
void tile_label(const char *label, float cx, float y, float max_w, float size, u32 color);
