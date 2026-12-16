// discovery.h: finds the Clamshell relay on the local network.
// We broadcast "CLAMSHELL_DISCOVER 1" over UDP; the relay answers with
// {"t":"here","name":"DESKTOP-ABC","port":47800}, and we learn its IP from
// where the answer came from.
#pragma once
#include <3ds.h>
#include <stdbool.h>

#define DISCOVERY_PORT 47801

typedef struct {
    char ip[16];      // dotted IPv4, e.g. "192.168.1.20"
    u16  port;        // TCP port the relay listens on
    char name[64];    // PC name, shown on screen
} RelayInfo;

// Opens a UDP socket and sends one broadcast. Returns false on error.
bool discovery_start(void);

// Checks (without waiting) whether a relay has answered.
// Returns 1 and fills *out when found, 0 if nothing yet, -1 on error.
int discovery_poll(RelayInfo *out);

// Closes the UDP socket. Safe to call more than once.
void discovery_stop(void);
