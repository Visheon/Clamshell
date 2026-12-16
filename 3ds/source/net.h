// net.h: the 3DS side of the link to the relay.
// Everything here is non-blocking: call net_update() once per frame and it
// moves a small state machine along (find PC, connect, say hello, keep alive).
#pragma once
#include <stdbool.h>

#define APP_VERSION "0.1.0"

typedef enum {
    NET_NO_WIFI,     // waiting for the console's Wi-Fi to come up
    NET_SEARCHING,   // broadcasting, waiting for a relay to answer
    NET_CONNECTING,  // TCP connect in progress
    NET_HANDSHAKE,   // connected, sent hello, waiting for welcome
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
