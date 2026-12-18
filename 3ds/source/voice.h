// voice.h: push-to-talk. While A is held, the 3DS microphone records and the
// audio streams to the relay a tenth of a second at a time. The relay turns it
// into text (speech to text runs on the PC) and asks Claude, just like typing.
#pragma once
#include <stdbool.h>
#include "theme.h"

bool voice_init(void);   // set up the microphone; false if it isn't available
void voice_exit(void);

// A was pressed: tell the relay and start the mic. False if it couldn't start.
bool voice_start(void);

// Call every frame with whether we are connected. Sends new audio, and stops
// by itself after 15 seconds or when the link drops.
void voice_update(bool connected);

// A was released (send = true: transcribe it) or B pressed (send = false: throw it away).
void voice_stop(bool send);

bool voice_recording(void);          // true while A is held and the mic is on
void voice_draw(const Theme *theme); // the "Listening" card on the bottom screen
