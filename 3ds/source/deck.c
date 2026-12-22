#include "deck.h"
#include "icons.h"
#include "net.h"
#include "tile.h"
#include "ui.h"

#include <stdio.h>
#include <string.h>

// Limits. The relay never sends more than this (8 pages, 4 x 3 grid at most).
#define MAX_PAGES   8
#define MAX_SLOTS   12
#define ID_BYTES    32
#define LABEL_BYTES 100   // 24 characters can be up to 96 bytes of UTF-8

// Layout of the bottom screen (320 x 240): the page name and dots, the grid,
// then the bar of page icons with the gear at its right end. The config app's
// preview uses the same numbers (app.js).
#define HEADER_H    24.0f
#define GRID_TOP    26.0f
#define GRID_BOTTOM 206.0f
#define MARGIN      6.0f
#define GAP         6.0f
#define BAR_Y       210.0f
#define BAR_H       26.0f
#define BAR_ITEM    24.0f   // width of a page icon (and of the gear) in the bar
#define ROW_H       38.0f   // a row on the Settings page

// Timings (milliseconds).
#define PRESS_TIMEOUT 5000   // no action_result in this time = give up
#define TOAST_TIME    3000   // how long a result stays on screen

typedef struct {
    bool used;
    char label[LABEL_BYTES];
    int  icon;               // place in the icon texture (icons.c)
    u32  color;              // its own colour
    bool has_color;          // false: it follows the theme's accent
} DeckButton;

typedef struct {
    char id[ID_BYTES];
    char name[LABEL_BYTES];
    int cols, rows;
    int  icon;
    u32  color;
    bool has_color;
    DeckButton slots[MAX_SLOTS];
} DeckPage;

// The rows of the Settings page (the gear), top to bottom.
typedef enum { ROW_OPEN_CONFIG, ROW_THEME, ROW_TILES, ROW_STATUS, ROW_COUNT } SettingsRow;

// The keys the config app can give a job, with the names the relay and the hint use.
typedef struct {
    u32 bit;              // KEY_X and so on, from libctru
    const char *name;     // in the "keys" list of the deck message
    const char *hint;     // under the grid
} JobKey;

static const JobKey JOB_KEYS[] = {
    { KEY_X, "x", "X" }, { KEY_Y, "y", "Y" }, { KEY_SELECT, "select", "SELECT" },
    { KEY_DUP, "up", "Up" }, { KEY_DDOWN, "down", "Down" },
};
#define JOB_KEY_COUNT (int)(sizeof JOB_KEYS / sizeof JOB_KEYS[0])

static DeckPage pages[MAX_PAGES];
static int page_count;
static int current;                // index of the page on screen
static int pressed = -1;           // slot waiting for its result, or -1
static int pressed_page;           // the page that slot is on
static u64 pressed_at;
static char toast[128];            // last result, shown under the grid
static bool toast_ok;
static u64 toast_at;
static KeyJob key_jobs[JOB_KEY_COUNT];   // the job of each key in JOB_KEYS
static char hint[256];             // the key reminder on the Settings page
static bool settings_open;         // the gear page is showing instead of the grid

// ---- Helpers ----

// Copy a string that might be NULL into a fixed-size buffer, always ending in '\0'.
static void copy_text(char *dst, size_t size, const char *src)
{
    snprintf(dst, size, "%s", src ? src : "");
}

static void show_toast(const char *text, bool ok)
{
    copy_text(toast, sizeof toast, text);
    toast_ok = ok;
    toast_at = osGetTime();
}

static int find_page(const char *id)
{
    for (int i = 0; i < page_count; i++)
        if (strcmp(pages[i].id, id) == 0)
            return i;
    return -1;
}

// "#5BD17A" -> *color and *has; "" or nothing leaves the item following the theme.
static void read_color(json_t *item, u32 *color, bool *has)
{
    *has = theme_parse_color(json_string_value(json_object_get(item, "color")), color);
}

// The colour a page or button is drawn in: its own, or the theme's accent.
static u32 color_of(bool has, u32 color, const Theme *th)
{
    return has ? color : th->accent;
}

// Where a slot sits on screen. Slots count left to right, then top to bottom.
static Rect slot_rect(const DeckPage *page, int slot)
{
    float w = (BOTTOM_W - 2 * MARGIN - (page->cols - 1) * GAP) / page->cols;
    float h = (GRID_BOTTOM - GRID_TOP - (page->rows - 1) * GAP) / page->rows;
    int col = slot % page->cols, row = slot / page->cols;
    Rect r = { MARGIN + col * (w + GAP), GRID_TOP + row * (h + GAP), w, h };
    return r;
}

// Which entry of JOB_KEYS a key is, by its bit or by its name. -1 if it isn't one.
static int job_key_index(u32 bit, const char *name)
{
    for (int i = 0; i < JOB_KEY_COUNT; i++)
        if (JOB_KEYS[i].bit == bit || (name && strcmp(JOB_KEYS[i].name, name) == 0))
            return i;
    return -1;
}

// Add "X Play / Pause" to the hint, with a gap after the last one.
static void add_hint(const char *key, const char *what)
{
    size_t used = strlen(hint);
    snprintf(hint + used, sizeof hint - used, "%s%s %s", used ? "   " : "", key, what);
}

// Read the "keys" list: [{"key":"x","do":"press","label":"Mute"}, {"key":"y","do":"type"}].
// A relay from before milestone 9 sends no list: then Y types, as it always did.
static void load_keys(json_t *msg)
{
    memset(key_jobs, 0, sizeof key_jobs);   // every key back to KEYJOB_NONE
    hint[0] = '\0';
    json_t *list = json_object_get(msg, "keys");
    if (!json_is_array(list)) {
        key_jobs[job_key_index(KEY_Y, NULL)] = KEYJOB_TYPE;
        add_hint("Y", "ask Claude");
    }
    size_t i;
    json_t *k;
    json_array_foreach(list, i, k) {
        int index = job_key_index(0, json_string_value(json_object_get(k, "key")));
        const char *job = json_string_value(json_object_get(k, "do"));
        if (index < 0 || !job)
            continue;   // a key or job this version doesn't know
        const char *label = json_string_value(json_object_get(k, "label"));
        if (strcmp(job, "press") == 0) {
            key_jobs[index] = KEYJOB_PRESS;
            add_hint(JOB_KEYS[index].hint, label ? label : "button");
        } else if (strcmp(job, "type") == 0) {
            key_jobs[index] = KEYJOB_TYPE;
            add_hint(JOB_KEYS[index].hint, "ask");
        } else if (strcmp(job, "new_chat") == 0) {
            key_jobs[index] = KEYJOB_NEW_CHAT;
            add_hint(JOB_KEYS[index].hint, "new chat");
        }
    }
    add_hint("< >", "pages");
}

// ---- Messages from the relay ----

// Replace all pages with the ones in a "deck" message. Bad entries are skipped.
static void load_deck(json_t *msg)
{
    char was_on[ID_BYTES];
    copy_text(was_on, sizeof was_on, page_count ? pages[current].id : "");

    page_count = 0;
    json_t *list = json_object_get(msg, "pages");
    size_t i;
    json_t *p;
    json_array_foreach(list, i, p) {
        if (page_count == MAX_PAGES)
            break;
        int cols = json_integer_value(json_object_get(p, "cols"));
        int rows = json_integer_value(json_object_get(p, "rows"));
        if (cols < 1 || rows < 1 || cols * rows > MAX_SLOTS)
            continue;   // a grid we can't draw
        DeckPage *page = &pages[page_count++];
        memset(page, 0, sizeof *page);
        copy_text(page->id, sizeof page->id, json_string_value(json_object_get(p, "id")));
        copy_text(page->name, sizeof page->name, json_string_value(json_object_get(p, "name")));
        page->cols = cols;
        page->rows = rows;
        page->icon = icon_find(json_string_value(json_object_get(p, "icon")), ICON_STAR);
        read_color(p, &page->color, &page->has_color);

        json_t *buttons = json_object_get(p, "buttons");
        size_t j;
        json_t *b;
        json_array_foreach(buttons, j, b) {
            int slot = json_integer_value(json_object_get(b, "slot"));
            if (slot < 0 || slot >= cols * rows)
                continue;
            DeckButton *button = &page->slots[slot];
            button->used = true;
            copy_text(button->label, sizeof button->label, json_string_value(json_object_get(b, "label")));
            button->icon = icon_find(json_string_value(json_object_get(b, "icon")), ICON_BOLT);
            read_color(b, &button->color, &button->has_color);
        }
    }

    load_keys(msg);

    // Stay on the same page if it still exists, else go back to the first one.
    int again = find_page(was_on);
    current = again >= 0 ? again : 0;
    pressed = -1;
}

static void handle_result(json_t *msg)
{
    pressed = -1;
    bool ok = json_is_true(json_object_get(msg, "ok"));
    const char *text = json_string_value(json_object_get(msg, "text"));
    if (text && text[0])
        show_toast(text, ok);

    // A "go to page" button: the relay tells us which page to show.
    const char *show = json_string_value(json_object_get(msg, "show"));
    if (show) {
        int i = find_page(show);
        if (i >= 0)
            current = i;
    }
}

// ---- Public functions ----

void deck_init(void)
{
    page_count = 0;
    current = 0;
    pressed = -1;
    toast[0] = '\0';
    load_keys(NULL);   // Y types until the PC says otherwise
}

bool deck_handle(const char *type, json_t *msg)
{
    if (strcmp(type, "deck") == 0) {
        load_deck(msg);
        return true;
    }
    if (strcmp(type, "action_result") == 0) {
        handle_result(msg);
        return true;
    }
    if (strcmp(type, "setting_result") == 0) {
        // The Settings page's "Open config app" (a theme change just arrives as a new theme).
        const char *text = json_string_value(json_object_get(msg, "text"));
        show_toast(text ? text : "", json_is_true(json_object_get(msg, "ok")));
        return true;
    }
    return false;
}

void deck_update(bool connected)
{
    if (pressed < 0)
        return;
    if (!connected) {
        pressed = -1;   // the link dropped; the status screen says so already
    } else if (osGetTime() - pressed_at > PRESS_TIMEOUT) {
        pressed = -1;
        show_toast("The PC did not answer that press.", false);
    }
}

void deck_turn_page(int delta)
{
    if (page_count == 0)
        return;
    settings_open = false;
    current = (current + delta + page_count) % page_count;   // wraps round both ways
}

bool deck_settings_open(void)
{
    return settings_open;
}

void deck_close_settings(void)
{
    settings_open = false;
}

KeyJob deck_key_job(u32 key)
{
    int index = job_key_index(key, NULL);
    return index < 0 ? KEYJOB_NONE : key_jobs[index];
}

void deck_press_key(u32 key)
{
    int index = job_key_index(key, NULL);
    if (index < 0 || key_jobs[index] != KEYJOB_PRESS)
        return;
    // Like a tap, but the relay looks the button up by key instead of page and slot.
    json_t *msg = json_pack("{s:s, s:s}", "t", "key", "key", JOB_KEYS[index].name);
    if (!net_send(msg))
        show_toast("Not sent: lost the connection to the PC.", false);
}

// ---- The bar of page icons ----

// Width of a page's place in the bar: the current page is a pill with its name.
static float bar_item_width(int i)
{
    if (i != current || settings_open)
        return BAR_ITEM;
    float w = 26 + ui_text_width(pages[i].name, 0.42f);
    return w > 130 ? 130 : w;
}

// Where page i (or the gear, for i = -1) sits in the bar.
static Rect bar_item(int i)
{
    if (i < 0) {
        Rect gear = { BOTTOM_W - MARGIN - 3 - BAR_ITEM, BAR_Y + 3, BAR_ITEM, BAR_H - 6 };
        return gear;
    }
    float x = MARGIN + 3;
    for (int k = 0; k < i; k++)
        x += bar_item_width(k) + 3;
    Rect r = { x, BAR_Y + 3, bar_item_width(i), BAR_H - 6 };
    return r;
}

// ---- Taps ----

static void send_setting(const char *name)
{
    json_t *msg = name ? json_pack("{s:s, s:s}", "t", "setting_next", "name", name)
                       : json_pack("{s:s}", "t", "open_config");
    if (!net_send(msg))
        show_toast("Not sent: lost the connection to the PC.", false);
}

static Rect settings_row(int row)
{
    Rect r = { MARGIN, GRID_TOP + row * (ROW_H + 6), BOTTOM_W - 2 * MARGIN, ROW_H };
    return r;
}

static void settings_tap(touchPosition touch)
{
    static const char *const SETTING[ROW_COUNT] = { NULL, "theme", "tiles", "status" };
    for (int row = 0; row < ROW_COUNT; row++)
        if (ui_hit(settings_row(row), touch))
            send_setting(SETTING[row]);
}

void deck_tap(touchPosition touch)
{
    if (page_count == 0)
        return;
    // The bar: a page icon shows that page, the gear opens (or closes) Settings.
    if (touch.py >= BAR_Y) {
        if (ui_hit(bar_item(-1), touch)) {
            settings_open = !settings_open;
            return;
        }
        for (int i = 0; i < page_count; i++) {
            if (ui_hit(bar_item(i), touch)) {
                settings_open = false;
                current = i;
                return;
            }
        }
        return;
    }
    if (settings_open) {
        settings_tap(touch);
        return;
    }
    if (pressed >= 0)
        return;   // still waiting for the last press
    if (touch.py < HEADER_H && touch.px < BOTTOM_W / 2) {
        deck_turn_page(1);   // tapping the page name goes to the next page
        return;
    }
    const DeckPage *page = &pages[current];
    for (int slot = 0; slot < page->cols * page->rows; slot++) {
        if (!page->slots[slot].used || !ui_hit(slot_rect(page, slot), touch))
            continue;
        json_t *msg = json_pack("{s:s, s:s, s:i}", "t", "press", "page", page->id, "slot", slot);
        if (net_send(msg)) {
            pressed = slot;
            pressed_page = current;
            pressed_at = osGetTime();
        } else {
            show_toast("Not sent: lost the connection to the PC.", false);
        }
        return;
    }
}

// ---- Drawing ----

// The page name on the left, and a dot per page on the right ending at dots_right:
// the current page's dot is a longer pill in its colour.
static void draw_header(const Theme *th, float dots_right)
{
    const DeckPage *page = &pages[current];
    ui_text(settings_open ? "Settings" : page->name, 8, 3, 0.58f, 0, th->text);
    if (settings_open)
        return;
    float x = dots_right - ((page_count - 1) * 7 + 12);
    for (int i = 0; i < page_count; i++) {
        float w = i == current ? 12 : 4;
        Rect dot = { x, 10, w, 4 };
        ui_round_rect(dot, 2, i == current ? color_of(page->has_color, page->color, th) : th->border);
        x += w + 3;
    }
}

// The bar along the bottom: the result of the last press for a few seconds,
// else every page's icon (the current one as a pill with its name) and the gear.
static void draw_bar(const Theme *th)
{
    Rect bar = { MARGIN, BAR_Y, BOTTOM_W - 2 * MARGIN, BAR_H };
    ui_round_rect(bar, 8, th->bar);
    if (th->liquid)
        ui_shine(bar, 8, th->shine);
    if (toast[0] && osGetTime() - toast_at < TOAST_TIME) {
        float size = 0.42f, w = ui_text_width(toast, size);
        if (w > bar.w - 16)
            size *= (bar.w - 16) / w;
        ui_text(toast, BOTTOM_W / 2, BAR_Y + 6, size, C2D_AlignCenter, toast_ok ? th->good : th->bad);
        return;
    }
    for (int i = 0; i < page_count; i++) {
        Rect r = bar_item(i);
        if (r.x + r.w > BOTTOM_W - MARGIN - BAR_ITEM - 6)
            break;   // no room left before the gear (8 pages with long names)
        const DeckPage *page = &pages[i];
        u32 color = color_of(page->has_color, page->color, th);
        if (i == current && !settings_open) {
            ui_round_rect(r, 6, theme_mix(th->bar, color, 0.2f));
            icon_draw(page->icon, r.x + 6, r.y + 3, 14, color);
            ui_text(page->name, r.x + 23, r.y + 3, 0.42f, 0, th->bar_text);   // the theme's bar text colour
        } else {
            icon_draw(page->icon, r.x + (r.w - 15) / 2, r.y + 2.5f, 15, th->bar_text);
        }
    }
    Rect gear = bar_item(-1);
    if (settings_open)
        ui_round_rect(gear, 6, theme_mix(th->bar, th->accent, 0.2f));
    icon_draw(ICON_GEAR, gear.x + (gear.w - 15) / 2, gear.y + 2.5f, 15, settings_open ? th->accent : th->bar_text);
}

// One row of the Settings page: a title, and its value on the right with a ">".
static void draw_row(const Theme *th, int row, const char *title, const char *value)
{
    Rect r = settings_row(row);
    ui_round_box(r, TILE_RADIUS, th->card, th->border);
    ui_text(title, r.x + 12, r.y + 10, 0.5f, 0, th->text);
    if (value) {
        char shown[48];
        snprintf(shown, sizeof shown, "%s  >", value);
        ui_text(shown, r.x + r.w - 12, r.y + 11, 0.45f, C2D_AlignRight, th->muted);
    }
}

static void draw_settings(const Theme *th)
{
    // The top row stands out: it's the way to everything else.
    Rect top = settings_row(ROW_OPEN_CONFIG);
    ui_round_box(top, TILE_RADIUS, theme_mix(th->card, th->accent, 0.14f), theme_mix(th->card, th->accent, 0.44f));
    icon_draw(ICON_MONITOR, top.x + 10, top.y + 9, 20, th->accent);
    ui_text("Open config app on PC", top.x + 38, top.y + 4, 0.5f, 0, th->text);
    char sub[64];
    snprintf(sub, sizeof sub, "Opens the relay's settings on %s", net_pc_name());
    ui_text(sub, top.x + 38, top.y + 21, 0.38f, 0, th->muted);

    static const char *const TILES[] = { "Badge", "Tinted", "Solid", "Outline" };
    static const char *const STATUS[] = { "Cards", "Rings", "Minimal" };
    draw_row(th, ROW_THEME, "Theme", th->name);
    draw_row(th, ROW_TILES, "Tile style", TILES[th->tiles]);
    draw_row(th, ROW_STATUS, "Status style", STATUS[th->status]);

    // What the keys do, since the deck has no room for it.
    float size = 0.4f, w = ui_text_width(hint, size);
    if (w > BOTTOM_W - 16)
        size *= (BOTTOM_W - 16) / w;
    ui_text(hint, BOTTOM_W / 2, GRID_BOTTOM - 14, size, C2D_AlignCenter, th->muted);
}

void deck_draw(const Theme *th, float header_right)
{
    if (page_count == 0) {
        ui_text("Waiting for your deck from the PC...", BOTTOM_W / 2, 100, 0.5f, C2D_AlignCenter, th->muted);
        return;
    }
    draw_header(th, header_right);
    if (settings_open) {
        draw_settings(th);
    } else {
        const DeckPage *page = &pages[current];
        for (int slot = 0; slot < page->cols * page->rows; slot++) {
            Rect r = slot_rect(page, slot);
            const DeckButton *b = &page->slots[slot];
            if (!b->used)
                continue;   // an empty slot: nothing, so the wallpaper or background shows
            bool is_pressed = slot == pressed && current == pressed_page;
            tile_draw(th, r, b->icon, color_of(b->has_color, b->color, th), b->label, is_pressed);
        }
    }
    draw_bar(th);
}
