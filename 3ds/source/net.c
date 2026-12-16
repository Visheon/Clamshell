#include "net.h"
#include "discovery.h"

#include <3ds.h>
#include <errno.h>
#include <fcntl.h>
#include <jansson.h>
#include <malloc.h>
#include <netinet/in.h>
#include <arpa/inet.h>
#include <poll.h>
#include <stdio.h>
#include <string.h>
#include <sys/socket.h>
#include <unistd.h>

// ---- Timings (milliseconds) ----
#define SEARCH_TIMEOUT    2000   // re-broadcast if nobody answers in this time
#define CONNECT_TIMEOUT   3000
#define HANDSHAKE_TIMEOUT 3000
#define PING_EVERY        5000
#define SILENCE_LIMIT    12000   // no message from the relay for this long = dead link
#define RETRY_DELAY       2000

#define SOC_BUFFER_SIZE 0x100000 // 1 MB handed to the socket service (must be 4 KB aligned)
#define RX_SIZE 4096

// ---- State, all private to this file ("static") ----
static u32 *soc_buffer;
static NetState state = NET_NO_WIFI;
static u64 state_since;          // when we entered the current state
static u64 last_rx, last_ping;   // when we last heard from / pinged the relay
static int sock = -1;
static bool have_relay;          // true once discovery found a PC this session
static int failures;             // connection failures in a row
static RelayInfo relay;
static char rx[RX_SIZE];         // bytes received but not yet split into lines
static int rx_len;
static char status[96];

static void set_state(NetState s, const char *text)
{
    state = s;
    state_since = osGetTime();
    snprintf(status, sizeof status, "%s", text);
}

static void close_socket(void)
{
    if (sock >= 0) {
        close(sock);
        sock = -1;
    }
    rx_len = 0;
}

// Drop the connection and wait a moment. After two failures in a row the
// PC may have a new address, so we forget it and search again.
static void fail(const char *why)
{
    close_socket();
    discovery_stop();
    if (++failures >= 2)
        have_relay = false;
    set_state(NET_RETRY_WAIT, why);
}

// Turn a jansson object into one line and send it. Returns false on error.
static bool send_json(json_t *msg)
{
    char *text = json_dumps(msg, JSON_COMPACT);
    json_decref(msg);
    if (!text)
        return false;
    size_t len = strlen(text);
    text[len] = '\n';   // json_dumps leaves room for '\0'; swap it for the newline
    int sent = send(sock, text, len + 1, 0);
    free(text);
    return sent == (int)(len + 1);   // messages are tiny, so a short send counts as failure
}

// Handle one complete line from the relay.
static void handle_line(const char *line)
{
    json_t *msg = json_loads(line, 0, NULL);
    if (!msg)
        return;
    const char *t = json_string_value(json_object_get(msg, "t"));

    if (t && strcmp(t, "welcome") == 0) {
        const char *name = json_string_value(json_object_get(msg, "name"));
        if (name) {
            strncpy(relay.name, name, sizeof relay.name - 1);
            relay.name[sizeof relay.name - 1] = '\0';
        }
        failures = 0;
        set_state(NET_CONNECTED, "Connected");
    }
    // "pong" needs no action: receiving anything already updated last_rx.
    json_decref(msg);
}

// Read whatever has arrived, split it on '\n', handle each line.
// Returns false if the connection is gone.
static bool receive_lines(void)
{
    for (;;) {
        int n = recv(sock, rx + rx_len, RX_SIZE - 1 - rx_len, 0);
        if (n == 0)
            return false;  // relay closed the connection
        if (n < 0)
            return errno == EAGAIN || errno == EWOULDBLOCK;  // nothing more for now
        rx_len += n;
        last_rx = osGetTime();

        char *start = rx, *nl;
        rx[rx_len] = '\0';
        while ((nl = strchr(start, '\n')) != NULL) {
            *nl = '\0';
            handle_line(start);
            start = nl + 1;
        }
        // Move any half line to the front of the buffer for next time.
        rx_len -= (int)(start - rx);
        memmove(rx, start, rx_len);
        if (rx_len >= RX_SIZE - 1)
            return false;  // a line longer than our buffer: treat as broken
    }
}

static void start_connect(void)
{
    close_socket();
    sock = socket(AF_INET, SOCK_STREAM, 0);
    if (sock < 0) {
        fail("Could not open a socket");
        return;
    }
    fcntl(sock, F_SETFL, fcntl(sock, F_GETFL, 0) | O_NONBLOCK);

    struct sockaddr_in addr = {0};
    addr.sin_family = AF_INET;
    addr.sin_port = htons(relay.port);
    inet_pton(AF_INET, relay.ip, &addr.sin_addr);

    // Non-blocking connect returns at once with EINPROGRESS; poll() tells us later.
    if (connect(sock, (struct sockaddr *)&addr, sizeof addr) < 0 && errno != EINPROGRESS) {
        fail("Connect failed");
        return;
    }
    char text[64];
    snprintf(text, sizeof text, "Connecting to %s...", relay.ip);
    set_state(NET_CONNECTING, text);
}

bool net_init(void)
{
    soc_buffer = memalign(0x1000, SOC_BUFFER_SIZE);
    if (!soc_buffer || R_FAILED(socInit(soc_buffer, SOC_BUFFER_SIZE)))
        return false;
    acInit();   // lets us ask whether Wi-Fi is connected
    set_state(NET_NO_WIFI, "Waiting for Wi-Fi...");
    return true;
}

void net_exit(void)
{
    close_socket();
    discovery_stop();
    acExit();
    socExit();
    free(soc_buffer);
}

void net_on_sleep(void)
{
    // Sockets do not survive sleep. Close them now and start over on wake.
    close_socket();
    discovery_stop();
    set_state(NET_NO_WIFI, "Waiting for Wi-Fi...");
}

void net_update(void)
{
    u64 now = osGetTime();
    u64 elapsed = now - state_since;

    switch (state) {
    case NET_NO_WIFI: {
        u32 wifi = 0;
        if (R_SUCCEEDED(ACU_GetWifiStatus(&wifi)) && wifi != 0) {
            if (have_relay)
                start_connect();   // we already know the PC, go straight there
            else if (discovery_start())
                set_state(NET_SEARCHING, "Looking for your PC...");
            else
                fail("Could not search the network");
        }
        break;
    }
    case NET_SEARCHING: {
        int r = discovery_poll(&relay);
        if (r == 1) {
            discovery_stop();
            have_relay = true;
            start_connect();
        } else if (r < 0) {
            fail("Search failed");
        } else if (elapsed > SEARCH_TIMEOUT) {
            discovery_start();     // nobody answered: shout again
            state_since = now;
        }
        break;
    }
    case NET_CONNECTING: {
        struct pollfd p = { .fd = sock, .events = POLLOUT };
        int r = poll(&p, 1, 0);  // timeout 0 = just check, don't wait
        if (r > 0 && (p.revents & (POLLERR | POLLHUP))) {
            fail("PC refused the connection");
        } else if (r > 0 && (p.revents & POLLOUT)) {
            json_t *hello = json_pack("{s:s, s:s}", "t", "hello", "app", APP_VERSION);
            if (!send_json(hello)) {
                fail("Could not say hello");
                break;
            }
            last_rx = last_ping = now;
            set_state(NET_HANDSHAKE, "Saying hello...");
        } else if (elapsed > CONNECT_TIMEOUT) {
            fail("PC did not answer");
        }
        break;
    }
    case NET_HANDSHAKE:
    case NET_CONNECTED:
        if (!receive_lines()) {
            fail("Connection lost");
            break;
        }
        if (state == NET_HANDSHAKE && osGetTime() - state_since > HANDSHAKE_TIMEOUT) {
            fail("No welcome from the PC");
            break;
        }
        if (state == NET_CONNECTED) {
            if (now - last_rx > SILENCE_LIMIT) {
                fail("PC stopped answering");
            } else if (now - last_ping > PING_EVERY) {
                last_ping = now;
                if (!send_json(json_pack("{s:s}", "t", "ping")))
                    fail("Connection lost");
            }
        }
        break;
    case NET_RETRY_WAIT:
        if (elapsed > RETRY_DELAY)
            set_state(NET_NO_WIFI, "Waiting for Wi-Fi...");
        break;
    }
}

NetState    net_state(void)       { return state; }
const char *net_status_text(void) { return status; }
const char *net_pc_name(void)     { return have_relay ? relay.name : ""; }
const char *net_pc_ip(void)       { return have_relay ? relay.ip : ""; }
