#include "status.h"
#include "icons.h"
#include "net.h"
#include "ui.h"

#include <stdio.h>    // snprintf
#include <string.h>   // strcmp
#include <time.h>     // the 3DS's own clock for the time tile

#define MAX_DISKS 3
#define STALE_MS  5000    // no reading for this long: say we're waiting instead of showing old numbers

// Tile layout ("Cards"): 3 columns x 2 rows under the 26 px header bar.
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

// Each reading has its own colour and icon, the same in every style.
#define BLUE   THEME_RGB(0x4C, 0x9A, 0xFF)
#define PURPLE THEME_RGB(0xA7, 0x8B, 0xFA)
#define TEAL   THEME_RGB(0x2E, 0xC4, 0xB6)
#define GREEN  THEME_RGB(0x5B, 0xD1, 0x7A)
#define AMBER  THEME_RGB(0xF5, 0xB8, 0x3D)

// A thin rounded progress bar in color. frac is 0 to 1; over 90% it turns red.
static void draw_bar(const Theme *th, float x, float y, float w, float h, float frac, u32 color)
{
    if (frac < 0) frac = 0;
    if (frac > 1) frac = 1;
    Rect track = { x, y, w, h }, done = { x, y, w * frac, h };
    ui_round_rect(track, h / 2, th->border);
    if (done.w >= h)
        ui_round_rect(done, h / 2, frac > 0.9f ? th->bad : color);
}

// The card behind a tile, with an icon and a small label. Returns the tile's rectangle.
static Rect draw_card(const Theme *th, Rect r, int icon, u32 color, const char *label)
{
    ui_round_rect(r, 6, th->card);   // th->card is see-through over a wallpaper
    if (th->liquid)
        ui_shine(r, 6, th->shine);
    icon_draw(icon, r.x + 8, r.y + 7, 11, color);
    ui_text(label, r.x + 23, r.y + 6, 0.4f, 0, th->muted);
    return r;
}

static Rect tile_rect(int col, int row)
{
    Rect r = { LEFT + col * (TILE_W + GAP), TOP_Y + row * (TILE_H + GAP), TILE_W, TILE_H };
    return r;
}

// ---- The readings as text, shared by the three styles ----

typedef struct {
    const char *label;
    int   icon;
    u32   color;
    char  big[24];   // "23%"
    char  sub[32];   // "52 C"
    float frac;      // for the bar or ring, -1 for none
} Reading;

static void read_cpu(Reading *r)
{
    *r = (Reading){ "CPU", ICON_CPU, BLUE, "", "", st.cpu_use / 100 };
    snprintf(r->big, sizeof r->big, "%.0f%%", st.cpu_use);   // %% prints one %
    if (st.cpu_temp >= 0)
        format_temp(r->sub, sizeof r->sub, st.cpu_temp);
    else
        snprintf(r->sub, sizeof r->sub, "%s", st.sensors ? "No temp sensor" : "Temp needs LHM");
}

static void read_gpu(Reading *r)
{
    *r = (Reading){ "GPU", ICON_MONITOR, PURPLE, "--", "Needs LHM", -1 };
    if (st.has_gpu) {
        r->frac = st.gpu_use >= 0 ? st.gpu_use / 100 : 0;
        if (st.gpu_use >= 0)
            snprintf(r->big, sizeof r->big, "%.0f%%", st.gpu_use);
        if (st.gpu_temp >= 0)
            format_temp(r->sub, sizeof r->sub, st.gpu_temp);
        else
            snprintf(r->sub, sizeof r->sub, "No temp sensor");
    }
}

static void read_memory(Reading *r)
{
    float frac = st.ram_total > 0 ? st.ram_used / st.ram_total : 0;
    *r = (Reading){ "MEMORY", ICON_BOLT, TEAL, "", "", frac };
    snprintf(r->big, sizeof r->big, "%.0f%%", frac * 100);
    snprintf(r->sub, sizeof r->sub, "%.1f / %.1f GB", st.ram_used, st.ram_total);
}

static void clock_text(char *clock, size_t clock_size, char *date, size_t date_size, char *up, size_t up_size)
{
    // The 3DS clock is set to local time, so localtime() gives what the Home Menu shows.
    time_t now = time(NULL);
    struct tm *t = localtime(&now);
    strftime(clock, clock_size, "%H:%M", t);
    strftime(date, date_size, "%a %d %b", t);   // "Fri 18 Dec"
    long hours = st.uptime / 3600, minutes = st.uptime / 60 % 60;
    if (hours >= 24)
        snprintf(up, up_size, "PC up %ldd %ldh", hours / 24, hours % 24);
    else
        snprintf(up, up_size, "PC up %ldh %ldm", hours, minutes);
}

// ---- Cards: six tiles ----

static void draw_number_card(const Theme *th, int col, int row, const Reading *rd)
{
    Rect r = draw_card(th, tile_rect(col, row), rd->icon, rd->color, rd->label);
    ui_text(rd->big, r.x + 8, r.y + 22, 0.85f, 0, th->text);
    ui_text(rd->sub, r.x + 8, r.y + 56, 0.45f, 0, th->muted);
    if (rd->frac >= 0)
        draw_bar(th, r.x + 8, r.y + r.h - 14, r.w - 16, 6, rd->frac, rd->color);
}

static void draw_network(const Theme *th, Rect r)
{
    char down[24], up[24];
    format_speed(down, sizeof down, st.net_down);
    format_speed(up, sizeof up, st.net_up);
    draw_card(th, r, ICON_GLOBE, GREEN, "NETWORK");
    ui_text("Down", r.x + 8, r.y + 24, 0.45f, 0, th->muted);
    ui_text(down, r.x + r.w - 8, r.y + 24, 0.45f, C2D_AlignRight, th->text);
    ui_text("Up", r.x + 8, r.y + 44, 0.45f, 0, th->muted);
    ui_text(up, r.x + r.w - 8, r.y + 44, 0.45f, C2D_AlignRight, th->text);
    if (r.h > 80)
        draw_bar(th, r.x + 8, r.y + r.h - 14, r.w - 16, 6, st.net_down / net_peak, GREEN);
}

static void draw_disks(const Theme *th, Rect r)
{
    draw_card(th, r, ICON_FOLDER, AMBER, "DISKS");
    if (st.disk_count == 0)
        ui_text("No drives", r.x + 8, r.y + 26, 0.45f, 0, th->muted);
    int shown = r.h > 80 ? st.disk_count : (st.disk_count > 2 ? 2 : st.disk_count);
    for (int i = 0; i < shown; i++) {
        const Disk *d = &st.disks[i];
        float y = r.y + 22 + i * 22;
        char space[32];
        format_space(space, sizeof space, d->used, d->total);
        ui_text(d->name, r.x + 8, y, 0.42f, 0, th->text);
        ui_text(space, r.x + r.w - 8, y, 0.42f, C2D_AlignRight, th->muted);
        draw_bar(th, r.x + 8, y + 15, r.w - 16, 4, d->total > 0 ? d->used / d->total : 0, AMBER);
    }
}

static void draw_time(const Theme *th, Rect r)
{
    char clock[8], date[24], up[32];
    clock_text(clock, sizeof clock, date, sizeof date, up, sizeof up);
    draw_card(th, r, ICON_STAR, th->accent, "TIME");
    if (r.h > 80) {
        ui_text(clock, r.x + 8, r.y + 22, 0.85f, 0, th->text);
        ui_text(date, r.x + 8, r.y + 56, 0.45f, 0, th->muted);
        ui_text(up, r.x + 8, r.y + 74, 0.42f, 0, th->muted);
    } else {
        ui_text(clock, r.x + 8, r.y + 20, 0.65f, 0, th->text);
        ui_text(up, r.x + 8, r.y + 44, 0.4f, 0, th->muted);
    }
}

static void draw_cards(const Theme *th)
{
    Reading rd;
    read_cpu(&rd);
    draw_number_card(th, 0, 0, &rd);
    read_gpu(&rd);
    draw_number_card(th, 1, 0, &rd);
    read_memory(&rd);
    draw_number_card(th, 2, 0, &rd);
    draw_network(th, tile_rect(0, 1));
    draw_disks(th, tile_rect(1, 1));
    draw_time(th, tile_rect(2, 1));
}

#define ALPHA_OF(c) (((c) >> 24) & 0xFF)

// ---- Rings: round gauges for CPU, GPU and memory, small cards under them ----

static void draw_ring(const Theme *th, float cx, const Reading *rd)
{
    const float cy = 82, outer = 44, inner = 36;
    if (ALPHA_OF(th->ring_centre))                                      // the disc inside
        C2D_DrawCircleSolid(cx, cy, 0, inner, th->ring_centre);
    if ((th->liquid || th->ring_glass) && ALPHA_OF(th->ring_centre))
        ui_ring(cx, cy, inner, inner - 1, 1, theme_alpha(th->shine, 0x50));   // its glass edge
    ui_ring(cx, cy, outer, inner, 1, th->ring_track);                   // the empty track
    if (th->ring_glass) {                                               // glass: light rims on the track
        ui_ring(cx, cy, outer, outer - 1, 1, theme_alpha(th->shine, 0x66));
        ui_ring(cx, cy, inner + 1, inner, 1, theme_alpha(th->shine, 0x33));
    }
    if (rd->frac > 0) {
        u32 fill = th->ring_fill_set ? th->ring_fill : rd->color;
        if (rd->frac > 0.9f)
            fill = th->bad;
        if (th->ring_glass) {                                           // see-through fill with a shine
            ui_ring(cx, cy, outer, inner, rd->frac, theme_alpha(fill, 0xC0));
            ui_ring(cx, cy, outer - 1.5f, outer - 3.5f, rd->frac, theme_alpha(theme_mix(fill, th->shine, 0.55f), 0xB0));
        } else {
            ui_ring(cx, cy, outer, inner, rd->frac, fill);
        }
    }
    ui_text(rd->big, cx, cy - 16, 0.75f, C2D_AlignCenter, th->text);
    ui_text(rd->label, cx, cy + 8, 0.38f, C2D_AlignCenter, th->muted);
    ui_text(rd->sub, cx, cy + outer + 4, 0.4f, C2D_AlignCenter, th->muted);
}

static void draw_rings(const Theme *th)
{
    Reading rd;
    read_cpu(&rd);
    draw_ring(th, 70, &rd);
    read_gpu(&rd);
    draw_ring(th, 200, &rd);
    read_memory(&rd);
    draw_ring(th, 330, &rd);
    const float y = 156, h = 76;
    Rect net = { LEFT, y, TILE_W, h }, disks = { LEFT + TILE_W + GAP, y, TILE_W, h };
    Rect clock = { LEFT + 2 * (TILE_W + GAP), y, TILE_W, h };
    draw_network(th, net);
    draw_disks(th, disks);
    draw_time(th, clock);
}

// ---- Minimal: plain lines on the left, a big clock on the right ----

static void draw_minimal(const Theme *th)
{
    Reading rows[3];
    read_cpu(&rows[0]);
    read_gpu(&rows[1]);
    read_memory(&rows[2]);
    float y = 42;
    for (int i = 0; i < 3; i++, y += 36) {
        icon_draw(rows[i].icon, 16, y + 1, 12, rows[i].color);
        ui_text(rows[i].label, 32, y, 0.42f, 0, th->muted);
        ui_text(rows[i].big, 100, y - 2, 0.55f, 0, th->text);
        ui_text(rows[i].sub, 150, y, 0.4f, 0, th->muted);
        if (rows[i].frac >= 0)
            draw_bar(th, 16, y + 20, 210, 3, rows[i].frac, rows[i].color);
    }
    char down[24], line[80];
    format_speed(down, sizeof down, st.net_down);
    icon_draw(ICON_GLOBE, 16, y + 1, 12, GREEN);
    snprintf(line, sizeof line, "%s down", down);
    ui_text(line, 32, y, 0.42f, 0, th->text);
    y += 24;
    if (st.disk_count > 0) {
        char space[32];
        format_space(space, sizeof space, st.disks[0].used, st.disks[0].total);
        icon_draw(ICON_FOLDER, 16, y + 1, 12, AMBER);
        snprintf(line, sizeof line, "%s  %s", st.disks[0].name, space);
        ui_text(line, 32, y, 0.42f, 0, th->text);
    }

    char clock[8], date[24], up[32];
    clock_text(clock, sizeof clock, date, sizeof date, up, sizeof up);
    ui_text(clock, TOP_W - 16, 70, 1.6f, C2D_AlignRight, th->text);
    ui_text(date, TOP_W - 16, 124, 0.55f, C2D_AlignRight, th->muted);
    ui_text(up, TOP_W - 16, 146, 0.42f, C2D_AlignRight, th->muted);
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
    if (th->status == STATUS_RINGS)
        draw_rings(th);
    else if (th->status == STATUS_MINIMAL)
        draw_minimal(th);
    else
        draw_cards(th);
}
