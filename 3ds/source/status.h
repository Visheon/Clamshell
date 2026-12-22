// status.h: the PC status panel on the top screen. While it shows, the relay
// sends CPU, GPU, memory, network and disk readings every 1.5 seconds, and
// this file keeps the latest ones and draws them as six tiles.
#pragma once
#include <jansson.h>
#include <stdbool.h>
#include "theme.h"

void status_init(void);

// Call every frame. Tells the relay to start or stop sending stats when the
// panel appears or goes away, and again after the link comes back.
void status_update(bool connected, bool showing);

// Called with every message from the relay. Returns true if it was a "stats" message.
bool status_handle(const char *type, json_t *msg);

// The readings below the header bar, in the theme's Status style: six cards,
// rings for CPU, GPU and memory, or plain lines with a big clock.
void status_draw(const Theme *theme);
