// store.h: remembers the PCs this 3DS has paired with, in a small JSON file
// on the SD card: {"pcs": {"DESKTOP-ABC": {"token": "..."}}}
#pragma once
#include <stdbool.h>

#define STORE_DIR  "sdmc:/3ds/clamshell"
#define STORE_PATH STORE_DIR "/pairs.json"

// The saved token for this PC, or NULL if we never paired with it.
// The pointer stays valid until the next store_ call.
const char *store_token_for(const char *pc_name);

// Save (or replace) the token for this PC. Returns false if the SD card write failed.
bool store_save_token(const char *pc_name, const char *token);

// Forget this PC, e.g. when the relay no longer knows our token.
void store_forget(const char *pc_name);