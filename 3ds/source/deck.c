#include "deck.h"
#include "net.h"
#include "ui.h"

#include <stdio.h>
#include <stdlib.h>   // abs()
#include <string.h>

// Limits. The relay never sends more than this (8 pages, 4 x 3 grid at most).
#define MAX_PAGES   8
#define MAX_SLOTS   12
#define ID_BYTES    32
#define LABEL_BYTES 100   // 24 characters can be up to 96 bytes of UTF-8

// Layout of the bottom screen (320 x 240).
#define HEADER_H    26.0f
#define GRID_TOP    32.0f
#define GRID_BOTTOM 210.0f
#define MARGIN      8.0f
#define GAP         6.0f
#define FOOTER_Y    216.0f
#define LABEL_SIZE  0.55f

// Timings (milliseconds).
#define PRESS_TIMEOUT 5000   // no action_result in this time = give up
#define TOAST_TIME    3000   // how long a result stays on screen

typedef struct {
    bool used;
    char label[LABEL_BYTES];
    char kind[16];           // "launch", "audio_output", ... only used for the small tag
} DeckButton;

typedef struct {
    char id[ID_BYTES];
    char name[LABEL_BYTES];
    int cols, rows;
    DeckButton slots[MAX_SLOTS];
} DeckPage;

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
static char hint[256];             // the key reminder under the grid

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
            copy_text(button->kind, sizeof button->kind, json_string_value(json_object_get(b, "kind")));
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
    current = (current + delta + page_count) % page_count;   // wraps round both ways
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

void deck_tap(touchPosition touch)
{
    if (page_count == 0 || pressed >= 0)
        return;   // nothing to press, or still waiting for the last press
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

static void outline(Rect r, u32 color)
{
    C2D_DrawRectSolid(r.x, r.y, 0, r.w, 1, color);
    C2D_DrawRectSolid(r.x, r.y + r.h - 1, 0, r.w, 1, color);
    C2D_DrawRectSolid(r.x, r.y, 0, 1, r.h, color);
    C2D_DrawRectSolid(r.x + r.w - 1, r.y, 0, 1, r.h, color);
}

// A short tag for the corner of a button, so you can tell the kinds apart
// until real icons arrive in milestone 10.
static const char *kind_tag(const char *kind)
{
    if (strcmp(kind, "launch") == 0)  return "app";
    if (strcmp(kind, "website") == 0) return "web";
    if (strcmp(kind, "hotkey") == 0)  return "keys";
    if (strcmp(kind, "media") == 0)   return "media";
    if (strcmp(kind, "volume") == 0)  return "vol";
    if (strcmp(kind, "audio_output") == 0) return "audio";
    if (strcmp(kind, "page") == 0)    return "page";
    return "";
}

// The label, centred in the button. Too wide for one line: split it at the
// space nearest the middle. Still too wide: shrink the text until it fits.
static void draw_label(const char *label, Rect r, u32 color)
{
    float max_w = r.w - 8;
    float size = LABEL_SIZE;
    float cx = r.x + r.w / 2, cy = r.y + r.h / 2 + 4;   // +4 leaves room for the tag
    float w = ui_text_width(label, size);

    // Find the space closest to the middle of the label.
    const char *split = NULL;
    int len = strlen(label);
    for (int i = 0; i < len; i++)
        if (label[i] == ' ' && (!split || abs(i - len / 2) < abs((int)(split - label) - len / 2)))
            split = label + i;

    if (w <= max_w || !split) {
        if (w > max_w)
            size *= max_w / w;
        ui_text(label, cx, cy - size * 16, size, C2D_AlignCenter, color);  // glyphs are ~32 px * size
        return;
    }

    char first[LABEL_BYTES];
    int n = split - label;
    memcpy(first, label, n);
    first[n] = '\0';
    const char *second = split + 1;
    float widest = ui_text_width(first, size);
    if (ui_text_width(second, size) > widest)
        widest = ui_text_width(second, size);
    if (widest > max_w)
        size *= max_w / widest;
    float line_h = size * 30;
    ui_text(first, cx, cy - line_h, size, C2D_AlignCenter, color);
    ui_text(second, cx, cy, size, C2D_AlignCenter, color);
}

static void draw_header(const Theme *th)
{
    C2D_DrawRectSolid(0, 0, 0, BOTTOM_W, HEADER_H, th->card);
    C2D_DrawRectSolid(0, HEADER_H, 0, BOTTOM_W, 1, th->border);
    const char *name = pages[current].name;
    ui_text(name, 10, 5, 0.5f, 0, th->text);

    // One dot per page, the current one in the accent colour.
    float x = 10 + ui_text_width(name, 0.5f) + 12;
    for (int i = 0; i < page_count; i++)
        C2D_DrawCircleSolid(x + i * 10, 13, 0, 3, i == current ? th->accent : th->border);
}

void deck_draw(const Theme *th)
{
    if (page_count == 0) {
        ui_text("Waiting for your deck from the PC...", BOTTOM_W / 2, 100, 0.5f, C2D_AlignCenter, th->muted);
        return;
    }
    draw_header(th);

    const DeckPage *page = &pages[current];
    for (int slot = 0; slot < page->cols * page->rows; slot++) {
        Rect r = slot_rect(page, slot);
        const DeckButton *b = &page->slots[slot];
        if (!b->used) {
            outline(r, th->border);   // an empty slot: just a faint frame
            continue;
        }
        bool is_pressed = slot == pressed && current == pressed_page;
        C2D_DrawRectSolid(r.x, r.y, 0, r.w, r.h, is_pressed ? th->accent : th->card);
        outline(r, is_pressed ? th->accent : th->border);
        ui_text(kind_tag(b->kind), r.x + 5, r.y + 3, 0.35f, 0, is_pressed ? th->bg : th->muted);
        draw_label(b->label, r, is_pressed ? th->bg : th->text);
    }

    // Under the grid: the last result for a few seconds, else a reminder of the keys,
    // shrunk if it's too wide for the screen.
    if (toast[0] && osGetTime() - toast_at < TOAST_TIME) {
        ui_text(toast, BOTTOM_W / 2, FOOTER_Y, 0.45f, C2D_AlignCenter, toast_ok ? th->good : th->bad);
    } else {
        float size = 0.4f, w = ui_text_width(hint, size);
        if (w > BOTTOM_W - 16)
            size *= (BOTTOM_W - 16) / w;
        ui_text(hint, BOTTOM_W / 2, FOOTER_Y, size, C2D_AlignCenter, th->muted);
    }
}
