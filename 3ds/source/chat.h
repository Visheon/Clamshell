// chat.h: the Claude chat on the top screen. Keeps the conversation as
// ready-wrapped lines, sends questions through net.c, and draws it all.
#pragma once
#include <jansson.h>
#include <stdbool.h>
#include "theme.h"

void chat_init(void);

// Show the question, send it to the relay, and wait for the answer.
void chat_send(const char *text);

// Called by net.c for chat_status / chat_reply / chat_error / chat_action from the relay.
void chat_handle(const char *type, json_t *msg);

// Call every frame with whether we are connected. If the link drops while
// Claude is thinking, the wait is cancelled with an error line.
void chat_update(bool connected);

bool chat_busy(void);          // true while waiting for Claude
void chat_clear(void);         // wipe the transcript and start a new chat
void chat_scroll(int lines);   // negative = up, positive = down

void chat_draw(const Theme *theme);  // draws the transcript on the top screen