#include "chat.h"
#include "net.h"
#include "ui.h"

#include <stdio.h>    // snprintf
#include <string.h>

#define TEXT_SIZE  0.5f     // about 15 px tall
#define LINE_H     16.0f
#define AREA_X     14.0f
#define AREA_Y     34.0f    // below the header bar
#define WRAP_W     (TOP_W - 2 * AREA_X - 8)   // leave room for the scroll bar
#define VISIBLE    ((int)((SCREEN_H - AREA_Y - 4) / LINE_H))

#define MAX_LINES  300
#define LINE_BYTES 160

// How each line is drawn.
typedef enum { STYLE_TEXT, STYLE_YOU, STYLE_CLAUDE, STYLE_ERROR, STYLE_ACTION, STYLE_SOURCE } LineStyle;

typedef struct {
    char text[LINE_BYTES];
    LineStyle style;
} Line;

static Line lines[MAX_LINES];
static int  line_count;
static int  scroll_top;    // index of the first visible line
static bool waiting;       // a question is out and no answer yet
static unsigned changes;   // counts added lines, for chat_changes()
static const char *wait_label = "Claude is thinking";   // shown with dots while waiting
static char status_text[96];   // the relay's own wait label, e.g. "Searching: leeds score"

// ---- Building the transcript ----

static void push_line(const char *text, int len, LineStyle style)
{
    if (line_count == MAX_LINES) {
        // Full: drop the oldest 50 lines to make room.
        memmove(lines, lines + 50, sizeof(Line) * (MAX_LINES - 50));
        line_count -= 50;
    }
    if (len >= LINE_BYTES)
        len = LINE_BYTES - 1;
    memcpy(lines[line_count].text, text, len);
    lines[line_count].text[len] = '\0';
    lines[line_count].style = style;
    line_count++;
    changes++;
}

// Width of the first len bytes of s.
static float width_of(const char *s, int len)
{
    char buf[LINE_BYTES];
    memcpy(buf, s, len);
    buf[len] = '\0';
    return ui_text_width(buf, TEXT_SIZE);
}

// For a word too long for one line: how many bytes of it fit.
// Steps over whole UTF-8 characters (continuation bytes look like 10xxxxxx).
static int fit_chars(const char *p, const char *end)
{
    int n = 0, fits = 0;
    while (p + n < end && n < LINE_BYTES - 5) {
        n++;
        while (p + n < end && ((unsigned char)p[n] & 0xC0) == 0x80)
            n++;
        if (width_of(p, n) > WRAP_W)
            break;
        fits = n;
    }
    return fits > 0 ? fits : n;   // always make progress, even by one character
}

// Split text into lines that fit WRAP_W, breaking at spaces where possible.
static void add_wrapped(const char *text, LineStyle style)
{
    const char *p = text;
    while (*p) {
        // One paragraph at a time: up to the next '\n'.
        const char *end = strchr(p, '\n');
        if (!end)
            end = p + strlen(p);
        if (end == p)
            push_line("", 0, style);   // an empty line in the text

        while (p < end) {
            // Grow the line one word at a time until the next word won't fit.
            int fits = 0, i = 0;
            while (p + i < end) {
                int j = i;
                while (p + j < end && p[j] != ' ')
                    j++;                       // j = end of the next word
                if (j >= LINE_BYTES - 1 || width_of(p, j) > WRAP_W)
                    break;
                fits = j;
                i = j + 1;                     // step over the space
            }
            if (fits == 0)
                fits = fit_chars(p, end);      // one huge word: cut it
            push_line(p, fits, style);
            p += fits;
            while (p < end && *p == ' ')
                p++;                           // no spaces at the start of a line
        }
        p = (*end == '\n') ? end + 1 : end;
    }
}

static void scroll_to_bottom(void)
{
    // +1 leaves room for the "thinking" line under the last message.
    scroll_top = line_count + 1 - VISIBLE;
    if (scroll_top < 0)
        scroll_top = 0;
}

static void add_message(LineStyle label_style, const char *label, const char *text, LineStyle text_style)
{
    if (line_count > 0)
        push_line("", 0, STYLE_TEXT);          // gap between messages
    push_line(label, strlen(label), label_style);
    add_wrapped(text, text_style);
    scroll_to_bottom();
}

// Under a web answer: "Sources: bbc.co.uk, skysports.com" in a quiet colour.
static void add_sources(json_t *list)
{
    char line[LINE_BYTES] = "Sources: ";
    size_t i;
    json_t *item;
    json_array_foreach(list, i, item) {
        const char *name = json_string_value(item);
        if (!name)
            continue;
        if (i > 0)
            strncat(line, ", ", sizeof line - strlen(line) - 1);
        strncat(line, name, sizeof line - strlen(line) - 1);
    }
    if (json_array_size(list) > 0) {
        add_wrapped(line, STYLE_SOURCE);
        scroll_to_bottom();
    }
}

// ---- Public functions ----

void chat_init(void)
{
    line_count = 0;
    scroll_top = 0;
    waiting = false;
}

void chat_send(const char *text)
{
    add_message(STYLE_YOU, "You", text, STYLE_TEXT);
    wait_label = "Claude is thinking";
    if (net_send(json_pack("{s:s, s:s}", "t", "chat", "text", text)))
        waiting = true;
    else
        add_message(STYLE_ERROR, "Not sent", "Lost the connection to the PC. Try again.", STYLE_ERROR);
}

void chat_handle(const char *type, json_t *msg)
{
    const char *text = json_string_value(json_object_get(msg, "text"));
    if (strcmp(type, "chat_status") == 0) {
        waiting = true;
        if (text) {
            // The relay says what Claude is doing, e.g. "Searching: ..." or
            // "Checking the weather". Copied, because msg is freed after this.
            snprintf(status_text, sizeof status_text, "%s", text);
            wait_label = status_text;
        } else {
            wait_label = "Claude is thinking";
        }
    } else if (strcmp(type, "voice_status") == 0) {
        // The PC got the recording and is turning it into text.
        waiting = true;
        wait_label = "Transcribing";
    } else if (strcmp(type, "voice_text") == 0 && text) {
        // What the PC heard. Shown as your message, so a mishearing is obvious.
        add_message(STYLE_YOU, "You (said)", text, STYLE_TEXT);
    } else if (strcmp(type, "voice_error") == 0 && text) {
        waiting = false;
        add_message(STYLE_ERROR, "Problem", text, STYLE_ERROR);
    } else if (strcmp(type, "chat_reply") == 0 && text) {
        waiting = false;
        add_message(STYLE_CLAUDE, "Claude", text, STYLE_TEXT);
        add_sources(json_object_get(msg, "sources"));   // only after a web search
    } else if (strcmp(type, "chat_action") == 0 && text) {
        // One of Claude's button presses: "> Spotify: opened", or "x ..." if it didn't run.
        bool ok = json_is_true(json_object_get(msg, "ok"));
        char line[LINE_BYTES];
        snprintf(line, sizeof line, "%s %s", ok ? ">" : "x", text);
        add_wrapped(line, ok ? STYLE_ACTION : STYLE_ERROR);
        scroll_to_bottom();
    } else if (strcmp(type, "chat_error") == 0 && text) {
        waiting = false;
        add_message(STYLE_ERROR, "Problem", text, STYLE_ERROR);
    }
}

void chat_update(bool connected)
{
    if (waiting && !connected) {
        waiting = false;
        add_message(STYLE_ERROR, "Problem", "The connection dropped before Claude answered.", STYLE_ERROR);
    }
}

bool chat_busy(void)
{
    return waiting;
}

void chat_clear(void)
{
    chat_init();
    net_send(json_pack("{s:s}", "t", "chat_reset"));   // the PC forgets the history too
}

void chat_problem(const char *text)
{
    add_message(STYLE_ERROR, "Problem", text, STYLE_ERROR);
}

unsigned chat_changes(void)
{
    return changes;
}

void chat_scroll(int delta)
{
    int max_top = line_count + 1 - VISIBLE;
    scroll_top += delta;
    if (scroll_top > max_top)
        scroll_top = max_top;
    if (scroll_top < 0)
        scroll_top = 0;
}

// ---- Drawing ----

void chat_draw(const Theme *theme)
{
    // A card under the chat, so it reads over any wallpaper (theme->card is see-through
    // there by the theme's "glass" amount).
    Rect card = { 6, 28, TOP_W - 12, SCREEN_H - 34 };
    ui_round_rect(card, 6, theme->card);
    if (theme->liquid)
        ui_shine(card, 6, theme->shine);

    if (line_count == 0 && !waiting) {
        ui_text("Ask Claude anything.", TOP_W / 2, 100, 0.6f, C2D_AlignCenter, theme->text);
        ui_text("Hold A and talk, or press Y to type.", TOP_W / 2, 126, 0.5f, C2D_AlignCenter, theme->muted);
        return;
    }

    for (int row = 0; row < VISIBLE; row++) {
        int i = scroll_top + row;
        float y = AREA_Y + row * LINE_H;
        if (i < line_count) {
            const Line *line = &lines[i];
            u32 color = line->style == STYLE_YOU    ? theme->accent
                      : line->style == STYLE_CLAUDE ? theme->good
                      : line->style == STYLE_ACTION ? theme->good
                      : line->style == STYLE_ERROR  ? theme->bad
                      : line->style == STYLE_SOURCE ? theme->muted
                      : theme->text;
            if (line->text[0])
                ui_text(line->text, AREA_X, y, TEXT_SIZE, 0, color);
        } else if (i == line_count && waiting) {
            // Animated dots: 0 to 3 of them, changing every 400 ms.
            // "%.*s" prints only the first n characters of "...".
            char label[104];
            int n = (osGetTime() / 400) % 4;
            snprintf(label, sizeof label, "%s%.*s", wait_label, n, "...");
            ui_text(label, AREA_X, y, TEXT_SIZE, 0, theme->muted);
        }
    }

    // Scroll bar on the right, only when there's more than one screen of text.
    int total = line_count + 1;
    if (total > VISIBLE) {
        float track_h = SCREEN_H - AREA_Y - 8;
        float bar_h = track_h * VISIBLE / total;
        float bar_y = AREA_Y + (track_h - bar_h) * scroll_top / (total - VISIBLE);
        C2D_DrawRectSolid(TOP_W - 12, AREA_Y, 0, 3, track_h, theme->border);
        C2D_DrawRectSolid(TOP_W - 12, bar_y, 0, 3, bar_h, theme->muted);
    }
}
