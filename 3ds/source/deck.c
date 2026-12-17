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
    char kind[12];           // "launch", "hotkey", ... only used for the small tag
} DeckButton;

typedef struct {
    char id[ID_BYTES];
    char name[LABEL_BYTES];
    int cols, rows;
    DeckButton slots[MAX_SLOTS];
} DeckPage;

static DeckPage pages[MAX_PAGES];
static int page_count;
static int current;                // index of the page on screen
static int pressed = -1;           // slot waiting for its result, or -1
static int pressed_page;           // the page that slot is on
static u64 pressed_at;
static char toast[128];            // last result, shown under the grid
static bool toast_ok;
static u64 toast_at;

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

