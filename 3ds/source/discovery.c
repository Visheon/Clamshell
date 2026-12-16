#include "discovery.h"

#include <arpa/inet.h>
#include <errno.h>
#include <fcntl.h>
#include <jansson.h>
#include <netinet/in.h>
#include <string.h>
#include <sys/socket.h>
#include <unistd.h>

static const char REQUEST[] = "CLAMSHELL_DISCOVER 1";
static int udp = -1;   // -1 means "no socket open"

bool discovery_start(void)
{
    discovery_stop();
    udp = socket(AF_INET, SOCK_DGRAM, 0);
    if (udp < 0)
        return false;

    // Non-blocking: recvfrom() returns straight away instead of freezing the app.
    fcntl(udp, F_SETFL, fcntl(udp, F_GETFL, 0) | O_NONBLOCK);
    int yes = 1;
    setsockopt(udp, SOL_SOCKET, SO_BROADCAST, &yes, sizeof yes);

    // Ask the system for this network's broadcast address (e.g. 192.168.1.255).
    struct in_addr ip, mask, bcast;
    if (SOCU_GetIPInfo(&ip, &mask, &bcast) != 0)
        bcast.s_addr = ip.s_addr | ~mask.s_addr;

    struct sockaddr_in to = {0};
    to.sin_family = AF_INET;
    to.sin_port = htons(DISCOVERY_PORT);
    to.sin_addr = bcast;

    if (sendto(udp, REQUEST, sizeof REQUEST - 1, 0, (struct sockaddr *)&to, sizeof to) < 0) {
        discovery_stop();
        return false;
    }
    return true;
}

int discovery_poll(RelayInfo *out)
{
    if (udp < 0)
        return -1;

    char buf[512];
    struct sockaddr_in from;
    socklen_t fromlen = sizeof from;
    int n = recvfrom(udp, buf, sizeof buf - 1, 0, (struct sockaddr *)&from, &fromlen);
    if (n < 0)
        return (errno == EAGAIN || errno == EWOULDBLOCK) ? 0 : -1;
    buf[n] = '\0';

    // Expect {"t":"here","name":"...","port":47800}. Anything else is ignored.
    json_t *msg = json_loads(buf, 0, NULL);
    if (!msg)
        return 0;
    const char *t    = json_string_value(json_object_get(msg, "t"));
    const char *name = json_string_value(json_object_get(msg, "name"));
    json_int_t port  = json_integer_value(json_object_get(msg, "port"));

    int found = 0;
    if (t && strcmp(t, "here") == 0 && port > 0 && port < 65536) {
        inet_ntop(AF_INET, &from.sin_addr, out->ip, sizeof out->ip);
        out->port = (u16)port;
        strncpy(out->name, name ? name : "PC", sizeof out->name - 1);
        out->name[sizeof out->name - 1] = '\0';
        found = 1;
    }
    json_decref(msg);   // jansson objects are reference counted: free when done
    return found;
}

void discovery_stop(void)
{
    if (udp >= 0) {
        close(udp);
        udp = -1;
    }
}
