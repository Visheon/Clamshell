#include "net.h"
#include "discovery.h"
#include "store.h"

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
#define RX_SIZE 16384 // big enough for a long Claude reply on one line
#define TX_SIZE 131072 // bytes waiting to go out: about 4 seconds of voice
#define MAX_PAYLOAD 262144 // most raw bytes the relay may send after one line (the wallpaper is 188 KB)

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
static char tx[TX_SIZE];         // bytes queued to send but not sent yet
static int tx_len;
static char status[96];
static NetHandler handler;       // where chat messages go (set by main.c)
static bool sent_token;          // did our last hello include a saved token?

// Raw bytes that follow a line, like the pixels after "media_art". While
// payload_msg is set, incoming bytes fill payload instead of making lines.
static json_t *payload_msg;      // the line the bytes belong to, kept until they're all here
static unsigned char *payload;
static size_t payload_got, payload_want;
static const unsigned char *delivered;   // what net_payload() returns while the handler runs
static size_t delivered_len;

static void set_state(NetState s, const char *text)
{
    state = s;
    state_since = osGetTime();
    snprintf(status, sizeof status, "%s", text);
}

// Throw away a half-received payload (the link dropped in the middle of it).
static void drop_payload(void)
{
    json_decref(payload_msg);   // safe on NULL
    free(payload);
    payload_msg = NULL;
    payload = NULL;
    payload_got = payload_want = 0;
}

static void close_socket(void)
{
    if (sock >= 0) {
        close(sock);
        sock = -1;
    }
    rx_len = 0;
    tx_len = 0;
    drop_payload();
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

// Send as much of the queue as the socket takes right now. The socket is
// non-blocking, so send() may take only part of it (or nothing, with EAGAIN
// when the system's own buffer is full); the rest waits for the next frame.
// Returns false if the connection is broken.
static bool flush_tx(void)
{
    while (tx_len > 0) {
        int n = send(sock, tx, tx_len, 0);
        if (n < 0)
            return errno == EAGAIN || errno == EWOULDBLOCK;  // full for now: try later
        if (n == 0)
            return true;                   // nothing taken this time: try next frame
        tx_len -= n;
        memmove(tx, tx + n, tx_len);   // slide what's left to the front
    }
    return true;
}

// Add bytes to the end of the queue and try to send them straight away.
// Returns false if the queue is full (the PC stopped reading) or the link broke.
static bool queue_bytes(const void *data, size_t len)
{
    if (len > (size_t)(TX_SIZE - tx_len))
        return false;
    memcpy(tx + tx_len, data, len);
    tx_len += len;
    return flush_tx();
}

// Turn a jansson object into one line and queue it. Returns false on error.
static bool send_json(json_t *msg)
{
    if (!msg)
        return false;   // json_pack returns NULL on bad input (e.g. broken UTF-8)
    char *text = json_dumps(msg, JSON_COMPACT);
    json_decref(msg);
    if (!text)
        return false;
    size_t len = strlen(text);
    text[len] = '\n';   // json_dumps leaves room for '\0'; swap it for the newline
    bool ok = queue_bytes(text, len + 1);
    free(text);
    return ok;
}

// Handle one complete line from the relay.
static void handle_line(const char *line)
{
    json_t *msg = json_loads(line, 0, NULL);
    if (!msg)
        return;
    const char *t = json_string_value(json_object_get(msg, "t"));

    // A line with "bytes" from the relay says raw bytes follow it. Keep the line
    // and collect them first; the handler sees both once they're all here.
    json_t *bytes = json_object_get(msg, "bytes");
    if (t && json_is_integer(bytes)) {
        json_int_t want = json_integer_value(bytes);
        unsigned char *buffer = want > 0 && want <= MAX_PAYLOAD ? malloc(want) : NULL;
        if (!buffer) {
            // Too big, or no memory: we can't skip them safely, so start the link again.
            json_decref(msg);
            fail("The PC sent too much at once");
            return;
        }
        payload_msg = msg;   // freed by finish_payload() or drop_payload()
        payload = buffer;
        payload_want = want;
        payload_got = 0;
        return;
    }

    if (!t) {
        // not a message we can understand: ignore it
    } else if (strcmp(t, "welcome") == 0) {
        const char *name = json_string_value(json_object_get(msg, "name"));
        if (name) {
            strncpy(relay.name, name, sizeof relay.name - 1);
            relay.name[sizeof relay.name - 1] = '\0';
        }
                failures = 0;
        set_state(NET_CONNECTED, "Connected");
    } else if (strcmp(t, "pair_needed") == 0) {
        // If we sent a token and still got this, the PC forgot us: drop the old token.
        if (sent_token)
            store_forget(relay.name);
        failures = 0;
        set_state(NET_NEED_PAIR, "Enter the pairing code shown on your PC");
    } else if (strcmp(t, "paired") == 0) {
        const char *token = json_string_value(json_object_get(msg, "token"));
        if (token && !store_save_token(relay.name, token))
            set_state(NET_NEED_PAIR, "Paired, but could not save to the SD card");
        // A "welcome" follows straight after, which moves us to NET_CONNECTED.
    } else if (strcmp(t, "pair_failed") == 0) {
        const char *reason = json_string_value(json_object_get(msg, "reason"));
        set_state(NET_NEED_PAIR, reason ? reason : "Wrong code");
    } else if (strcmp(t, "pong") != 0 && handler) {
        handler(t, msg);   // chat messages and anything else: main.c decides
    }
    // "pong" needs no action: receiving anything already updated last_rx.
    json_decref(msg);
}

// All the bytes after a line have arrived: hand the line to main.c, which can
// read the bytes with net_payload() while it runs.
static void finish_payload(void)
{
    // Take them out of the "collecting" variables first: if the handler sends
    // something and the link fails, close_socket() must not free them under it.
    json_t *msg = payload_msg;
    unsigned char *data = payload;
    delivered = data;
    delivered_len = payload_got;
    payload_msg = NULL;
    payload = NULL;
    payload_got = payload_want = 0;

    if (handler)
        handler(json_string_value(json_object_get(msg, "t")), msg);
    delivered = NULL;
    delivered_len = 0;
    free(data);
    json_decref(msg);
}

// Go through what's in rx: payload bytes first if we're collecting some, then
// whole lines. Uses memchr, not strchr, because payload bytes can be zero.
static void split_lines(void)
{
    int start = 0;
    while (start < rx_len && sock >= 0) {   // handle_line() may have closed the link
        if (payload_msg) {
            size_t take = rx_len - start;
            if (take > payload_want - payload_got)
                take = payload_want - payload_got;
            memcpy(payload + payload_got, rx + start, take);
            payload_got += take;
            start += take;
            if (payload_got == payload_want)
                finish_payload();
            continue;
        }
        char *nl = memchr(rx + start, '\n', rx_len - start);
        if (!nl)
            break;   // only half a line so far
        *nl = '\0';
        handle_line(rx + start);
        start = nl - rx + 1;
    }
    if (sock < 0)
        return;   // the link was closed (and rx emptied) while handling a line
    // Move any half line to the front of the buffer for next time.
    rx_len -= start;
    memmove(rx, rx + start, rx_len);
}

// Read whatever has arrived and handle it. Returns false if the connection is gone.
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
        split_lines();
        if (sock < 0)
            return true;   // a line made us drop the link; fail() already set the state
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
            const char *token = store_token_for(relay.name);
            sent_token = token != NULL;
            if (token)
                json_object_set_new(hello, "token", json_string(token));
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
    case NET_NEED_PAIR:
    case NET_CONNECTED:
        if (!flush_tx() || !receive_lines()) {
            fail("Connection lost");
            break;
        }
        now = osGetTime();   // receive_lines() set last_rx to a newer time than "now"
        if (state == NET_HANDSHAKE && osGetTime() - state_since > HANDSHAKE_TIMEOUT) {
            fail("No welcome from the PC");
            break;
        }
        if (state == NET_CONNECTED || state == NET_NEED_PAIR) {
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

bool net_send(json_t *msg)
{
    if (state != NET_HANDSHAKE && state != NET_NEED_PAIR && state != NET_CONNECTED) {
        json_decref(msg);
        return false;
    }
    if (send_json(msg))
        return true;
    fail("Connection lost");
    return false;
}

bool net_send_bytes(const void *data, size_t len)
{
    if (state != NET_CONNECTED)
        return false;
    if (queue_bytes(data, len))
        return true;
    fail("Connection lost");
    return false;
}

void net_set_handler(NetHandler h)
{
    handler = h;
}

void net_resume(void)
{
    // Pretend we just heard from the PC, and ping on the next update to check
    // the link is still alive. If it isn't, the silence check catches it.
    last_rx = osGetTime();
    last_ping = 0;
}

const void *net_payload(size_t *len)
{
    *len = delivered_len;
    return delivered;
}

NetState    net_state(void)       { return state; }
const char *net_status_text(void) { return status; }
const char *net_pc_name(void)     { return have_relay ? relay.name : ""; }
const char *net_pc_ip(void)       { return have_relay ? relay.ip : ""; }
