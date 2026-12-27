// net.h: the 3DS side of the link to the relay.
// Everything here is non-blocking: call net_update() once per frame and it
// moves a small state machine along (find PC, connect, say hello, keep alive).
#pragma once
#include <stdbool.h>
#include <stddef.h>
#include <jansson.h>

// APP_VERSION comes from the Makefile (VERSION), so the .cia and the app always agree.

typedef enum {
    NET_NO_WIFI,     // waiting for the console's Wi-Fi to come up
    NET_SEARCHING,   // broadcasting, waiting for a relay to answer
    NET_CONNECTING,  // TCP connect in progress
    NET_HANDSHAKE,   // connected, sent hello, waiting for welcome
    NET_NEED_PAIR,   // connected, but the PC wants the pairing code first
    NET_CONNECTED,   // welcome received, pinging every few seconds
    NET_RETRY_WAIT,  // something failed, short pause before trying again
} NetState;

bool net_init(void);          // start the socket service; false if it failed
void net_exit(void);          // close everything and stop the socket service
void net_update(void);        // call once per frame
void net_on_sleep(void);      // call when the console goes to sleep (lid closed)

NetState    net_state(void);
const char *net_status_text(void);  // one line for the screen, e.g. "Connected"
const char *net_pc_name(void);      // PC name once known, else ""
const char *net_pc_ip(void);        // PC address once known, else ""

// Send one message to the relay. Takes ownership of msg (frees it).
// Returns false if we're not connected or the send failed.
bool net_send(json_t *msg);

// Send raw bytes straight after a message (the audio after a voice_data line).
// Only while connected. Returns false if the link is down or too far behind.
bool net_send_bytes(const void *data, size_t len);

// Messages the link itself doesn't use (chat_reply and so on) go to this function.
typedef void (*NetHandler)(const char *type, json_t *msg);
void net_set_handler(NetHandler handler);

// The raw bytes that came after the message being handled (the pixels after
// "media_art"), and how many. Only valid inside the handler; NULL for other messages.
const void *net_payload(size_t *len);

// Call after the app was frozen for a while (the keyboard was open), so the
// silence doesn't count as a dead link.
void net_resume(void);
