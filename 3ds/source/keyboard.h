// keyboard.h: the 3DS system keyboard (the "swkbd" applet).
// Both functions take over the screens until the user closes the keyboard,
// so call them between frames, never while drawing.
#pragma once
#include <stdbool.h>
#include <stddef.h>

// Free text. Returns true if the user pressed OK with something typed.
bool keyboard_text(char *out, size_t size, const char *hint);

// Exactly 6 digits, on the number pad. out must hold at least 7 bytes.
bool keyboard_code(char *out, size_t size);