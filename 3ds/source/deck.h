// deck.h: the deck of buttons on the bottom screen. The relay sends the pages
// in a "deck" message; a tap sends "press" with the page and slot, and the
// relay answers with "action_result". The 3DS never knows what a button does.
// The deck message also says which job X, Y, SELECT and D-pad up / down have,
// and each page's and button's icon and colour (milestone 11).
#pragma once
#include <3ds.h>
#include <jansson.h>
#include <stdbool.h>
#include "theme.h"

// What a key does, as set in the config app. PRESS runs a deck button on the PC;
// TYPE and NEW_CHAT are done by the 3DS itself.
typedef enum { KEYJOB_NONE, KEYJOB_PRESS, KEYJOB_TYPE, KEYJOB_NEW_CHAT } KeyJob;

void deck_init(void);

// Give it every message from the relay. Returns true if it was a deck message
// ("deck" or "action_result"), false if someone else should handle it.
bool deck_handle(const char *type, json_t *msg);

// Call every frame with whether we are connected. Gives up on a press the
// PC never answered.
void deck_update(bool connected);

void deck_tap(touchPosition touch);   // a tap on the bottom screen (grid, bar or Settings page)
void deck_turn_page(int delta);       // -1 = previous page, +1 = next page

// The Settings page, opened by the gear at the right end of the bottom bar.
bool deck_settings_open(void);
void deck_close_settings(void);       // B closes it

KeyJob deck_key_job(u32 key);         // the job of KEY_X, KEY_Y, KEY_SELECT, KEY_DUP or KEY_DDOWN
void deck_press_key(u32 key);         // ask the PC to run the button on a KEYJOB_PRESS key

// Draws the whole bottom screen deck. The page dots end at header_right, so
// main.c can put its "New chat" chip to their right.
void deck_draw(const Theme *theme, float header_right);
