#include "status.h"
#include "net.h"
#include "ui.h"

#include <stdio.h>    // snprintf
#include <string.h>   // strcmp
#include <time.h>     // the 3DS's own clock for the time tile

#define MAX_DISKS 3
#define STALE_MS  5000    // no reading for this long: say we're waiting instead of showing old numbers

// Tile layout: 3 columns x 2 rows under the 26 px header bar.
#define TILE_W 124.0f
#define TILE_H 96.0f
#define GAP    6.0f
#define LEFT   8.0f
#define TOP_Y  34.0f

typedef struct {
    char  name[16];       // "C:"
    float used, total;    // GB
} Disk;

// The latest reading from the relay. -1 means "the PC didn't say".
static struct {
    bool   have;          // at least one reading has arrived
    u64    when;          // osGetTime() when it arrived, in milliseconds
    float  cpu_use, cpu_temp;
    bool   has_gpu;
    float  gpu_use, gpu_temp;
    float  ram_used, ram_total;
    double net_up, net_down;   // bytes per second
    Disk   disks[MAX_DISKS];
    int    disk_count;
    long   uptime;        // seconds since the PC started
    bool   sensors;       // LibreHardwareMonitor answered
} st;

static double net_peak;   // biggest recent download speed, so the network bar has a scale
static bool   watching;   // we told the relay to send stats

// A number from a JSON object, or fallback if it's missing or null.
static double num(json_t *obj, const char *key, double fallback)
{
    json_t *value = json_object_get(obj, key);   // safe even when obj is NULL
    return json_is_number(value) ? json_number_value(value) : fallback;
}

void status_init(void)
{
    memset(&st, 0, sizeof st);
    net_peak = 0;
    watching = false;
}

void status_update(bool connected, bool showing)
{
    bool want = connected && showing;
    if (!connected) {
        watching = false;   // a new connection starts with the relay sending nothing
    } else if (want != watching) {
        // "b" packs a C bool as JSON true or false.
        if (net_send(json_pack("{s:s, s:b}", "t", "stats_watch", "on", want)))
            watching = want;
    }
}

bool status_handle(const char *type, json_t *msg)
{
    if (strcmp(type, "stats") != 0)
        return false;

    json_t *cpu = json_object_get(msg, "cpu");
    json_t *gpu = json_object_get(msg, "gpu");   // JSON null when there's no GPU data
    json_t *ram = json_object_get(msg, "ram");
    json_t *net = json_object_get(msg, "net");

    st.cpu_use   = num(cpu, "use", -1);
    st.cpu_temp  = num(cpu, "temp", -1);
    st.has_gpu   = json_is_object(gpu);
    st.gpu_use   = num(gpu, "use", -1);
    st.gpu_temp  = num(gpu, "temp", -1);
    st.ram_used  = num(ram, "used", 0);
    st.ram_total = num(ram, "total", 0);
    st.net_up    = num(net, "up", 0);
    st.net_down  = num(net, "down", 0);
    st.uptime    = (long)num(msg, "uptime", 0);
    st.sensors   = json_is_true(json_object_get(msg, "sensors"));

    st.disk_count = 0;
    size_t i;
    json_t *disk;
    json_array_foreach(json_object_get(msg, "disks"), i, disk) {
        if (st.disk_count == MAX_DISKS)
            break;
        const char *name = json_string_value(json_object_get(disk, "name"));
        Disk *d = &st.disks[st.disk_count++];
        snprintf(d->name, sizeof d->name, "%s", name ? name : "?");
        d->used  = num(disk, "used", 0);
        d->total = num(disk, "total", 0);
    }

    // The bar's scale shrinks slowly after a big download, but never below 1 Mbps.
    net_peak *= 0.98;
    if (net_peak < st.net_down)
        net_peak = st.net_down;
    if (net_peak < 125000)
        net_peak = 125000;

    st.have = true;
    st.when = osGetTime();
    return true;
}

// ---- Formatting ----

// Network speed in bits per second, the way Task Manager shows it.
static void format_speed(char *buf, size_t size, double bytes_per_second)
{
    double bits = bytes_per_second * 8;
    if (bits < 1e6)
        snprintf(buf, size, "%.0f Kbps", bits / 1e3);
    else if (bits < 1e9)
        snprintf(buf, size, "%.1f Mbps", bits / 1e6);
    else
        snprintf(buf, size, "%.2f Gbps", bits / 1e9);
}

// "412 / 931 GB", or "1.7 / 2.0 TB" for big drives.
static void format_space(char *buf, size_t size, float used, float total)
{
    if (total >= 1000)
        snprintf(buf, size, "%.1f / %.1f TB", used / 1024, total / 1024);
    else
        snprintf(buf, size, "%.0f / %.0f GB", used, total);
}

// "52" followed by the degree sign and C. The sign is two bytes in UTF-8 (C2 B0).
// The strings are split because "\xB0C" would read as one hex number, B0C.
static void format_temp(char *buf, size_t size, float temp)
{
    snprintf(buf, size, "%.0f\xC2\xB0" "C", temp);
}

// ---- Drawing ----

// A thin progress bar. frac is 0 to 1; over 90% it turns red.
static void draw_bar(const Theme *th, float x, float y, float w, float h, float frac)
{
    if (frac < 0) frac = 0;
    if (frac > 1) frac = 1;
    C2D_DrawRectSolid(x, y, 0, w, h, th->border);
    C2D_DrawRectSolid(x, y, 0, w * frac, h, frac > 0.9f ? th->bad : th->accent);
}

// The card behind a tile and its small label. Returns the tile's rectangle.
static Rect draw_tile(const Theme *th, int col, int row, const char *label)
{
    Rect r = { LEFT + col * (TILE_W + GAP), TOP_Y + row * (TILE_H + GAP), TILE_W, TILE_H };
    C2D_DrawRectSolid(r.x, r.y, 0, r.w, r.h, th->card);
    ui_text(label, r.x + 8, r.y + 6, 0.42f, 0, th->muted);
    return r;
}

// The usual tile: a big number, a line under it, and a bar along the bottom.
static void draw_number_tile(const Theme *th, int col, int row, const char *label,
                             const char *big, const char *sub, float bar)
{
    Rect r = draw_tile(th, col, row, label);
    ui_text(big, r.x + 8, r.y + 22, 0.85f, 0, th->text);
    ui_text(sub, r.x + 8, r.y + 56, 0.45f, 0, th->muted);
    if (bar >= 0)
        draw_bar(th, r.x + 8, r.y + r.h - 14, r.w - 16, 6, bar);
}

static void draw_cpu(const Theme *th)
{
    char big[16], sub[24];
    snprintf(big, sizeof big, "%.0f%%", st.cpu_use);   // %% prints one %
    if (st.cpu_temp >= 0)
        format_temp(sub, sizeof sub, st.cpu_temp);
    else
        snprintf(sub, sizeof sub, "%s", st.sensors ? "No temp sensor" : "Temp needs LHM");
    draw_number_tile(th, 0, 0, "CPU", big, sub, st.cpu_use / 100);
}

static void draw_gpu(const Theme *th)
{
    char big[16] = "--", sub[24] = "Needs LHM";
    if (st.has_gpu) {
        if (st.gpu_use >= 0)
            snprintf(big, sizeof big, "%.0f%%", st.gpu_use);
        if (st.gpu_temp >= 0)
            format_temp(sub, sizeof sub, st.gpu_temp);
        else
            snprintf(sub, sizeof sub, "No temp sensor");
    }
    draw_number_tile(th, 1, 0, "GPU", big, sub, st.has_gpu ? st.gpu_use / 100 : -1);
}

static void draw_memory(const Theme *th)
{
    char big[16], sub[24];
    float frac = st.ram_total > 0 ? st.ram_used / st.ram_total : 0;
    snprintf(big, sizeof big, "%.0f%%", frac * 100);
    snprintf(sub, sizeof sub, "%.1f / %.1f GB", st.ram_used, st.ram_total);
    draw_number_tile(th, 2, 0, "MEMORY", big, sub, frac);
}

static void draw_network(const Theme *th)
{
    char down[24], up[24];
    format_speed(down, sizeof down, st.net_down);
    format_speed(up, sizeof up, st.net_up);
    Rect r = draw_tile(th, 0, 1, "NETWORK");
    ui_text("Down", r.x + 8, r.y + 26, 0.45f, 0, th->muted);
    ui_text(down, r.x + r.w - 8, r.y + 26, 0.45f, C2D_AlignRight, th->text);
    ui_text("Up", r.x + 8, r.y + 48, 0.45f, 0, th->muted);
    ui_text(up, r.x + r.w - 8, r.y + 48, 0.45f, C2D_AlignRight, th->text);
    draw_bar(th, r.x + 8, r.y + r.h - 14, r.w - 16, 6, st.net_down / net_peak);
}

static void draw_disks(const Theme *th)
{
    Rect r = draw_tile(th, 1, 1, "DISKS");
    if (st.disk_count == 0)
        ui_text("No drives", r.x + 8, r.y + 26, 0.45f, 0, th->muted);
    for (int i = 0; i < st.disk_count; i++) {
        const Disk *d = &st.disks[i];
        float y = r.y + 22 + i * 24;
        char space[32];
        format_space(space, sizeof space, d->used, d->total);
        ui_text(d->name, r.x + 8, y, 0.42f, 0, th->text);
        ui_text(space, r.x + r.w - 8, y, 0.42f, C2D_AlignRight, th->muted);
        draw_bar(th, r.x + 8, y + 15, r.w - 16, 4, d->total > 0 ? d->used / d->total : 0);
    }
}

static void draw_clock(const Theme *th)
{
    // The 3DS clock is set to local time, so localtime() gives what the Home Menu shows.
    time_t now = time(NULL);
    struct tm *t = localtime(&now);
    char clock[8], date[24], up[32];
    strftime(clock, sizeof clock, "%H:%M", t);
    strftime(date, sizeof date, "%a %d %b", t);   // "Fri 18 Dec"
    long hours = st.uptime / 3600, minutes = st.uptime / 60 % 60;
    if (hours >= 24)
        snprintf(up, sizeof up, "PC up %ldd %ldh", hours / 24, hours % 24);
    else
        snprintf(up, sizeof up, "PC up %ldh %ldm", hours, minutes);

    Rect r = draw_tile(th, 2, 1, "TIME");
    ui_text(clock, r.x + 8, r.y + 22, 0.85f, 0, th->text);
    ui_text(date, r.x + 8, r.y + 56, 0.45f, 0, th->muted);
    ui_text(up, r.x + 8, r.y + 74, 0.42f, 0, th->muted);
}

void status_draw(const Theme *th)
{
    if (!st.have || osGetTime() - st.when > STALE_MS) {
        // Nothing yet, or the readings stopped: better than showing old numbers as if they were live.
        ui_text("Waiting for stats from the PC...", TOP_W / 2, 100, 0.55f, C2D_AlignCenter, th->text);
        ui_text("Older relays don't send them: update the relay.",
                TOP_W / 2, 126, 0.42f, C2D_AlignCenter, th->muted);
        return;
    }
    draw_cpu(th);
    draw_gpu(th);
    draw_memory(th);
    draw_network(th);
    draw_disks(th);
    draw_clock(th);
}
