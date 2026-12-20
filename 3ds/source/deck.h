// deck.h: the deck of buttons on the bottom screen. The relay sends the pages
// in a "deck" message; a tap sends "press" with the page and slot, and the
// relay answers with "action_result". The 3DS never knows what a button does.
// The deck message also says which job X, Y, SELECT and D-pad up / down have.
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

void deck_tap(touchPosition touch);   // a tap on the bottom screen
void deck_turn_page(int delta);       // -1 = previous page, +1 = next page

KeyJob deck_key_job(u32 key);         // the job of KEY_X, KEY_Y, KEY_SELECT, KEY_DUP or KEY_DDOWN
void deck_press_key(u32 key);         // ask the PC to run the button on a KEYJOB_PRESS key

void deck_draw(const Theme *theme);   // draws the whole bottom screen deck
