// confirm.h: the card that Claude's "ask first" buttons wait on. The relay
// sends confirm_request with the button labels. A (or a tap on Run) says yes,
// B (or Cancel) says no, and after 20 seconds the card says no by itself.
#pragma once
#include <3ds.h>
#include <jansson.h>
#include <stdbool.h>
#include "theme.h"

void confirm_init(void);

// Give it every message from the relay. Returns true if it was a confirm
// message ("confirm_request" or "confirm_close"), false otherwise.
bool confirm_handle(const char *type, json_t *msg);

// Call every frame with whether we are connected. Runs the countdown and
// answers "no" when it reaches zero.
void confirm_update(bool connected);

bool confirm_active(void);              // true while the card is up
void confirm_answer(bool yes);          // send the answer and close the card
void confirm_tap(touchPosition touch);  // a tap on the bottom screen while the card is up

void confirm_draw(const Theme *theme);  // draws the card on the bottom screen
