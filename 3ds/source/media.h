// media.h: the Media panel on the top screen and the Media page on the bottom.
// While the panel shows, the relay sends what's playing on the PC every second
// ("media"), and the album art once per song ("media_art", 128 x 128 pixels).
// The Media page's buttons send "media_key"; the relay answers "media_result".
#pragma once
#include <3ds.h>
#include <jansson.h>
#include <stdbool.h>
#include "theme.h"

void media_init(void);
void media_exit(void);   // frees the album art texture; call before C2D_Fini()

// Call every frame. Tells the relay to start or stop sending what's playing
// when the panel appears or goes away, and again after the link comes back.
void media_update(bool connected, bool showing);

// Called with every message from the relay. Returns true if it was one of ours.
bool media_handle(const char *type, json_t *msg);

// The Media page's button colours, from the "deck" message's "media_colors" (kept as they
// are when it has none, as from an older relay).
void media_load_colors(json_t *deck_msg);

void media_draw_top(const Theme *theme);      // the panel, below the header bar
void media_draw_bottom(const Theme *theme);   // the Media page: six buttons

void media_tap(touchPosition touch);          // a tap on the Media page
void media_key(const char *key);              // press a Media page button by name, e.g. "next"
