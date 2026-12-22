#include "confirm.h"
#include "net.h"
#include "ui.h"

#include <stdio.h>
#include <string.h>

#define MAX_ITEMS   6       // the relay never asks about more than 6 buttons at once
#define ITEM_BYTES  100     // a 24 character label can be up to 96 bytes of UTF-8
#define ID_BYTES    16
#define HEADER_H    26.0f
#define DEFAULT_SECONDS 20

static const Rect BTN_RUN    = { 12, 164, 142, 42 };
static const Rect BTN_CANCEL = { 166, 164, 142, 42 };

static bool active;
static char card_id[ID_BYTES];              // the relay's id for this card, e.g. "c3"
static char items[MAX_ITEMS][ITEM_BYTES];   // labels of the buttons waiting
static int  item_count;
static u64  started_at;                     // when the card appeared (ms)
static u64  lasts_ms;                       // how long until it cancels itself
static bool from_web;                       // Claude searched the web before asking

// ---- Helpers ----

// Send {"t":"confirm","id":...,"ok":...} and close the card. timed_out adds
// "timeout": true, so the relay can tell Claude "no answer" instead of "no".
static void send_answer(bool yes, bool timed_out)
{
    json_t *msg = json_pack("{s:s, s:s, s:b}", "t", "confirm", "id", card_id, "ok", yes);
    if (timed_out)
        json_object_set_new(msg, "timeout", json_true());
    net_send(msg);
    active = false;
}

static u64 time_left(void)
{
    u64 gone = osGetTime() - started_at;
    return gone >= lasts_ms ? 0 : lasts_ms - gone;
}

// Fill the card from a confirm_request message.
static void open_card(json_t *msg)
{
    const char *id = json_string_value(json_object_get(msg, "id"));
    if (!id)
        return;   // no id means we could never answer it
    snprintf(card_id, sizeof card_id, "%s", id);

    item_count = 0;
    json_t *list = json_object_get(msg, "items");
    size_t i;
    json_t *item;
    json_array_foreach(list, i, item) {
        const char *label = json_string_value(item);
        if (item_count == MAX_ITEMS)
            break;
        if (label)
            snprintf(items[item_count++], ITEM_BYTES, "%s", label);
    }

    int seconds = json_integer_value(json_object_get(msg, "seconds"));
    lasts_ms = 1000ULL * (seconds > 0 && seconds <= 60 ? seconds : DEFAULT_SECONDS);
    from_web = json_is_true(json_object_get(msg, "web"));
    started_at = osGetTime();
    active = true;
}

// ---- Public functions ----

void confirm_init(void)
{
    active = false;
    item_count = 0;
}

bool confirm_handle(const char *type, json_t *msg)
{
    if (strcmp(type, "confirm_request") == 0) {
        open_card(msg);
        return true;
    }
    if (strcmp(type, "confirm_close") == 0) {
        // The relay gave up waiting. Only close the card it means.
        const char *id = json_string_value(json_object_get(msg, "id"));
        if (id && strcmp(id, card_id) == 0)
            active = false;
        return true;
    }
    return false;
}

void confirm_update(bool connected)
{
    if (!active)
        return;
    if (!connected)
        active = false;   // the relay cancels it on its side when the link drops
    else if (time_left() == 0)
        send_answer(false, true);
}

bool confirm_active(void)
{
    return active;
}

void confirm_answer(bool yes)
{
    if (active)
        send_answer(yes, false);
}

void confirm_tap(touchPosition touch)
{
    if (ui_hit(BTN_RUN, touch))
        confirm_answer(true);
    else if (ui_hit(BTN_CANCEL, touch))
        confirm_answer(false);
}

// ---- Drawing ----

void confirm_draw(const Theme *th)
{
    C2D_DrawRectSolid(0, 0, 0, BOTTOM_W, HEADER_H, th->card);
    C2D_DrawRectSolid(0, HEADER_H, 0, BOTTOM_W, 1, th->accent);
    ui_text("Claude wants to press", 10, 5, 0.5f, 0, th->text);
    if (from_web)   // a warning: a web page might be behind this
        ui_text("after a web search", BOTTOM_W - 10, 7, 0.45f, C2D_AlignRight, th->bad);

    // One line per button, with a small accent mark in front.
    for (int i = 0; i < item_count; i++) {
        float y = HEADER_H + 10 + i * 20;
        C2D_DrawRectSolid(14, y + 6, 0, 6, 6, th->accent);
        ui_text(items[i], 28, y, 0.55f, 0, th->text);
    }

    // Countdown: a bar that shrinks from full width to nothing.
    u64 left = time_left();
    float full = BOTTOM_W - 24;
    C2D_DrawRectSolid(12, 154, 0, full, 4, th->border);
    C2D_DrawRectSolid(12, 154, 0, full * left / lasts_ms, 4, th->accent);

    ui_button(BTN_RUN, "A  Run", th->accent, th->on_accent);
    ui_button(BTN_CANCEL, "B  Cancel", th->border, th->text);

    char note[48];
    snprintf(note, sizeof note, "Cancels by itself in %d s", (int)((left + 999) / 1000));
    ui_text(note, BOTTOM_W / 2, 216, 0.4f, C2D_AlignCenter, th->muted);
}
