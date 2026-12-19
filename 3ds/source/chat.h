// chat.h: the Claude chat on the top screen. Keeps the conversation as
// ready-wrapped lines, sends questions through net.c, and draws it all.
#pragma once
#include <jansson.h>
#include <stdbool.h>
#include "theme.h"

void chat_init(void);

// Show the question, send it to the relay, and wait for the answer.
void chat_send(const char *text);

// Called by net.c for the chat_* and voice_* messages from the relay
// (voice_status, voice_text and voice_error come before Claude's answer).
// chat_status may carry a text such as "Searching: ...", and chat_reply a
// list of "sources" (website names) when Claude used the web.
void chat_handle(const char *type, json_t *msg);

// Call every frame with whether we are connected. If the link drops while
// Claude is thinking, the wait is cancelled with an error line.
void chat_update(bool connected);

bool chat_busy(void);          // true while waiting for Claude
void chat_clear(void);         // wipe the transcript and start a new chat
void chat_scroll(int lines);   // negative = up, positive = down
void chat_problem(const char *text);  // add a red "Problem" message, e.g. the mic failed

// Goes up by one every time a line is added. Compare two values to tell whether
// anything new arrived, e.g. while another top panel was showing.
unsigned chat_changes(void);

void chat_draw(const Theme *theme);  // draws the transcript on the top screen