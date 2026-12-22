#include "media.h"
#include "icons.h"
#include "net.h"
#include "tile.h"
#include "ui.h"

#include <stdio.h>    // snprintf
#include <string.h>   // strcmp, strlen

#define STALE_MS      5000   // no update for this long: say we're waiting instead of showing old news
#define PRESS_TIMEOUT 5000   // no media_result in this time = give up on the press
#define TOAST_TIME    3000   // how long a result stays under the buttons

// Album art: the relay always sends 128 x 128 pixels, 2 bytes each (RGB565).
#define ART_PIXELS 128
#define ART_BYTES  (ART_PIXELS * ART_PIXELS * 2)

// Top screen layout (400 x 240, under the 26 px header bar).
#define ART_X     16.0f
#define ART_Y     40.0f
#define ART_SHOWN 150.0f                    // drawn a little bigger than it is
#define TEXT_X    180.0f                    // the column right of the art
#define TEXT_W    (TOP_W - TEXT_X - 16)     // 204 px wide

// Bottom screen layout: the same 3 x 2 grid and bar as a deck page (deck.c).
#define GRID_TOP    26.0f
#define GRID_BOTTOM 206.0f
#define MARGIN      6.0f
#define GAP         6.0f
#define BAR_Y       210.0f
#define BAR_H       26.0f

#define GREEN  THEME_RGB(0x5B, 0xD1, 0x7A)
#define PURPLE THEME_RGB(0xA7, 0x8B, 0xFA)

// The Media page's buttons, in slot order. key is what the relay gets in media_key.
typedef struct {
    const char *key;
    const char *label;
    int icon;
    u32 color;
} MediaButton;

static MediaButton BUTTONS[] = {   // not const: the colours come from the deck message
    { "previous", "Previous", ICON_PREV, GREEN }, { "play_pause", "Play", ICON_PLAY, GREEN },
    { "next", "Next", ICON_NEXT, GREEN }, { "volume_down", "Volume -", ICON_VOL_DOWN, PURPLE },
    { "volume_up", "Volume +", ICON_VOL_UP, PURPLE }, { "output", "Output", ICON_HEADPHONES, PURPLE },
};
#define BUTTON_COUNT 6

// The latest "media" message, cut to fit the screen when it arrived.
static struct {
    bool  have;              // at least one update has arrived
    u64   when;              // osGetTime() when it arrived
    bool  playing;
    bool  something;         // false: nothing is playing on the PC
    float position, duration;   // seconds
    char  label[64];         // "Spotify - playing"
    char  title1[128], title2[128];   // the title, over two lines if it needs them
    char  artist[128], album[128];
    char  art[16];           // id of the art this song has, "" for none
    char  output[64];        // "Headphones"
    int   volume;            // percent, or -1 when the PC didn't say
    bool  muted;
} now;

// The album art as a GPU texture. citro2d draws it like any picture.
static C3D_Tex art_tex;
static bool art_made;        // art_tex has been set up (it's kept and reused)
static char art_id[16];      // id of the pixels in art_tex, "" for none
static const Tex3DS_SubTexture ART_SUB = { ART_PIXELS, ART_PIXELS, 0.0f, 1.0f, 1.0f, 0.0f };

static bool watching;        // we told the relay to send media updates
static int  pressed = -1;    // button waiting for its result, or -1
static u64  pressed_at;
static char toast[96];
static bool toast_ok;
static u64  toast_at;

// ---- Helpers ----

static const char *text_of(json_t *msg, const char *key)
{
    const char *value = json_string_value(json_object_get(msg, key));
    return value ? value : "";
}

static void show_toast(const char *text, bool ok)
{
    snprintf(toast, sizeof toast, "%s", text);
    toast_ok = ok;
    toast_at = osGetTime();
}

// Copy src into dst, cut short with "..." if it's wider than max_w at this text size.
static void fit(char *dst, size_t size, const char *src, float scale, float max_w)
{
    snprintf(dst, size, "%s", src);
    if (ui_text_width(dst, scale) <= max_w)
        return;
    size_t len = strlen(dst);
    if (len > size - 4)
        len = size - 4;   // leave room for "..." and the '\0'
    while (len > 0) {
        // Step back one whole character: UTF-8 bytes that continue one start with 10xxxxxx.
        do
            len--;
        while (len > 0 && (dst[len] & 0xC0) == 0x80);
        strcpy(dst + len, "...");
        if (ui_text_width(dst, scale) <= max_w)
            return;
    }
}

// Split a title over two lines at the last space that fits; the second line is cut short.
static void fit_title(const char *title, float scale)
{
    fit(now.title1, sizeof now.title1, title, scale, TEXT_W);
    now.title2[0] = '\0';
    if (strcmp(now.title1, title) == 0)
        return;   // it fits on one line
    char first[128];
    for (int i = strlen(title) - 1; i > 0; i--) {
        if (title[i] != ' ' || i >= (int)sizeof first)
            continue;
        memcpy(first, title, i);
        first[i] = '\0';
        if (ui_text_width(first, scale) <= TEXT_W) {
            strcpy(now.title1, first);
            fit(now.title2, sizeof now.title2, title + i + 1, scale, TEXT_W);
            return;
        }
    }
    // No space to split at: the one line cut short, as fit() left it.
}

// "1:05", or "1:02:05" for something over an hour.
static void format_time(char *buf, size_t size, float seconds)
{
    int s = (int)seconds;
    if (s >= 3600)
        snprintf(buf, size, "%d:%02d:%02d", s / 3600, s / 60 % 60, s % 60);
    else
        snprintf(buf, size, "%d:%02d", s / 60, s % 60);
}

// Where a button sits on the bottom screen, like a deck slot.
static Rect button_rect(int i)
{
    float w = (BOTTOM_W - 2 * MARGIN - 2 * GAP) / 3;
    float h = (GRID_BOTTOM - GRID_TOP - GAP) / 2;
    Rect r = { MARGIN + (i % 3) * (w + GAP), GRID_TOP + (i / 3) * (h + GAP), w, h };
    return r;
}

// ---- Messages from the relay ----

static void load_media(json_t *msg)
{
    const char *title = text_of(msg, "title");
    now.something = title[0] != '\0';
    now.playing = json_is_true(json_object_get(msg, "playing"));
    now.position = json_number_value(json_object_get(msg, "position"));   // 0 if missing
    now.duration = json_number_value(json_object_get(msg, "duration"));
    snprintf(now.art, sizeof now.art, "%s", text_of(msg, "art"));
    snprintf(now.output, sizeof now.output, "%s", text_of(msg, "output"));
    json_t *volume = json_object_get(msg, "volume");
    now.volume = json_is_integer(volume) ? (int)json_integer_value(volume) : -1;
    now.muted = json_is_true(json_object_get(msg, "muted"));

    // Cut everything to fit now, once, instead of measuring text 60 times a second.
    char label[64];
    const char *app = text_of(msg, "app"), *state = now.playing ? "playing" : "paused";
    if (app[0])
        snprintf(label, sizeof label, "%s - %s", app, state);   // "Spotify - playing"
    else
        snprintf(label, sizeof label, "%s", state);
    fit(now.label, sizeof now.label, label, 0.42f, TEXT_W);
    fit_title(title, 0.62f);
    fit(now.artist, sizeof now.artist, text_of(msg, "artist"), 0.5f, TEXT_W);
    fit(now.album, sizeof now.album, text_of(msg, "album"), 0.42f, TEXT_W);

    now.have = true;
    now.when = osGetTime();
}

// New album art: copy the pixels into the texture in the order the GPU wants.
static void load_art(json_t *msg)
{
    size_t len;
    const u16 *pixels = net_payload(&len);
    if (!pixels || len != ART_BYTES || json_integer_value(json_object_get(msg, "w")) != ART_PIXELS
            || json_integer_value(json_object_get(msg, "h")) != ART_PIXELS)
        return;   // not a size we can use
    if (!art_made) {
        if (!C3D_TexInit(&art_tex, ART_PIXELS, ART_PIXELS, GPU_RGB565))
            return;   // no memory for it: the panel shows no art
        C3D_TexSetFilter(&art_tex, GPU_LINEAR, GPU_LINEAR);   // smooth when drawn bigger
        art_made = true;
    }
    // The GPU doesn't store a picture row by row. It cuts it into 8 x 8 tiles,
    // and inside a tile the pixels go in a "Z" pattern: 2 x 2 blocks, then 4 x 4,
    // then 8 x 8. The bit shuffling below works out where pixel (x, y) goes.
    u16 *dst = art_tex.data;
    for (int y = 0; y < ART_PIXELS; y++) {
        for (int x = 0; x < ART_PIXELS; x++) {
            int tile = (y / 8) * (ART_PIXELS / 8) + x / 8;
            int in_tile = (x & 1) | ((y & 1) << 1) | ((x & 2) << 1) | ((y & 2) << 2)
                        | ((x & 4) << 2) | ((y & 4) << 3);
            dst[tile * 64 + in_tile] = pixels[y * ART_PIXELS + x];
        }
    }
    C3D_TexFlush(&art_tex);   // make sure the GPU sees the new pixels, not old cached ones
    snprintf(art_id, sizeof art_id, "%s", text_of(msg, "id"));
}

static void handle_result(json_t *msg)
{
    pressed = -1;
    const char *text = text_of(msg, "text");
    if (text[0])
        show_toast(text, json_is_true(json_object_get(msg, "ok")));
}

// ---- Public functions ----

void media_init(void)
{
    memset(&now, 0, sizeof now);
    art_id[0] = '\0';
    watching = false;
    pressed = -1;
    toast[0] = '\0';
}

void media_exit(void)
{
    if (art_made)
        C3D_TexDelete(&art_tex);
    art_made = false;
}

void media_update(bool connected, bool showing)
{
    bool want = connected && showing;
    if (!connected) {
        watching = false;   // a new connection starts with the relay sending nothing
        pressed = -1;
    } else if (want != watching) {
        if (net_send(json_pack("{s:s, s:b}", "t", "media_watch", "on", want)))
            watching = want;
    }
    if (pressed >= 0 && osGetTime() - pressed_at > PRESS_TIMEOUT) {
        pressed = -1;
        show_toast("The PC did not answer that press.", false);
    }
}

bool media_handle(const char *type, json_t *msg)
{
    if (strcmp(type, "media") == 0)
        load_media(msg);
    else if (strcmp(type, "media_art") == 0)
        load_art(msg);
    else if (strcmp(type, "media_result") == 0)
        handle_result(msg);
    else
        return false;
    return true;
}

void media_key(const char *key)
{
    if (pressed >= 0)
        return;   // still waiting for the last press
    for (int i = 0; i < BUTTON_COUNT; i++) {
        if (strcmp(BUTTONS[i].key, key) != 0)
            continue;
        if (net_send(json_pack("{s:s, s:s}", "t", "media_key", "key", key))) {
            pressed = i;
            pressed_at = osGetTime();
        } else {
            show_toast("Not sent: lost the connection to the PC.", false);
        }
        return;
    }
}

void media_tap(touchPosition touch)
{
    for (int i = 0; i < BUTTON_COUNT; i++)
        if (ui_hit(button_rect(i), touch))
            media_key(BUTTONS[i].key);
}

// ---- Drawing ----

void media_draw_top(const Theme *th)
{
    // A card under everything, so the words and the bar read over any wallpaper
    // (th->card is see-through there by the theme's "glass" amount).
    Rect card = { 6, 28, TOP_W - 12, SCREEN_H - 34 };
    ui_round_rect(card, 6, th->card);
    if (th->liquid)
        ui_shine(card, 6, th->shine);

    if (!now.have || osGetTime() - now.when > STALE_MS) {
        ui_text("Waiting for the PC...", TOP_W / 2, 100, 0.55f, C2D_AlignCenter, th->text);
        ui_text("Older relays don't send it: update the relay.",
                TOP_W / 2, 126, 0.42f, C2D_AlignCenter, th->muted);
        return;
    }

    // The album art, or an empty card when there is none (yet).
    if (now.something && art_made && art_id[0] && strcmp(art_id, now.art) == 0) {
        C2D_Image image = { &art_tex, &ART_SUB };
        float scale = ART_SHOWN / ART_PIXELS;
        C2D_DrawImageAt(image, ART_X, ART_Y, 0, NULL, scale, scale);
    } else {
        C2D_DrawRectSolid(ART_X, ART_Y, 0, ART_SHOWN, ART_SHOWN, th->border);
        ui_text(now.something ? "No album art" : "Nothing playing", ART_X + ART_SHOWN / 2,
                ART_Y + ART_SHOWN / 2 - 8, 0.45f, C2D_AlignCenter, th->muted);
    }

    // Where the sound goes, along the bottom.
    char out[96], vol[24] = "";
    snprintf(out, sizeof out, "Output: %s", now.output[0] ? now.output : "?");
    if (now.muted)
        snprintf(vol, sizeof vol, "Muted");
    else if (now.volume >= 0)
        snprintf(vol, sizeof vol, "Volume %d%%", now.volume);
    ui_text(out, ART_X, 208, 0.45f, 0, th->muted);
    ui_text(vol, TOP_W - 16, 208, 0.45f, C2D_AlignRight, now.muted ? th->bad : th->muted);

    if (!now.something) {
        ui_text("Nothing playing", TEXT_X, 70, 0.7f, 0, th->text);
        ui_text("Play something on the PC.", TEXT_X, 100, 0.45f, 0, th->muted);
        return;
    }

    ui_text(now.label, TEXT_X, 44, 0.42f, 0, th->accent);
    ui_text(now.title1, TEXT_X, 60, 0.62f, 0, th->text);
    float y = 82;
    if (now.title2[0]) {
        ui_text(now.title2, TEXT_X, y, 0.62f, 0, th->text);
        y += 22;
    }
    ui_text(now.artist, TEXT_X, y + 4, 0.5f, 0, th->text);
    ui_text(now.album, TEXT_X, y + 24, 0.42f, 0, th->muted);

    // The progress bar. While playing, move it on by the time since the last update,
    // so it creeps along smoothly instead of jumping once a second.
    float position = now.position;
    if (now.playing)
        position += (osGetTime() - now.when) / 1000.0f;
    if (now.duration > 0 && position > now.duration)
        position = now.duration;
    if (now.duration > 0) {
        float frac = position / now.duration;
        C2D_DrawRectSolid(TEXT_X, 164, 0, TEXT_W, 5, th->border);
        C2D_DrawRectSolid(TEXT_X, 164, 0, TEXT_W * frac, 5, th->accent);
    }
    char at[16], length[16];
    format_time(at, sizeof at, position);
    ui_text(at, TEXT_X, 172, 0.42f, 0, th->muted);
    if (now.duration > 0) {
        format_time(length, sizeof length, now.duration);
        ui_text(length, TEXT_X + TEXT_W, 172, 0.42f, C2D_AlignRight, th->muted);
    }
}

void media_load_colors(json_t *deck_msg)
{
    json_t *colors = json_object_get(deck_msg, "media_colors");
    for (int i = 0; i < BUTTON_COUNT; i++)
        theme_parse_color(json_string_value(json_object_get(colors, BUTTONS[i].key)), &BUTTONS[i].color);
}

void media_draw_bottom(const Theme *th)
{
    ui_text("Media", 8, 3, 0.58f, 0, th->text);
    if (now.output[0])
        ui_text(now.output, BOTTOM_W - 8, 5, 0.42f, C2D_AlignRight, th->muted);

    for (int i = 0; i < BUTTON_COUNT; i++) {
        const MediaButton *b = &BUTTONS[i];
        const char *label = b->label;
        int icon = b->icon;
        if (i == 1 && now.playing) {
            label = "Pause";   // the middle button says what a tap will do
            icon = ICON_PAUSE;
        }
        tile_draw(th, button_rect(i), icon, b->color, label, i == pressed);
    }

    // The bar: the last result for a few seconds, else a reminder of the keys.
    Rect bar = { MARGIN, BAR_Y, BOTTOM_W - 2 * MARGIN, BAR_H };
    ui_round_rect(bar, 8, th->bar);
    if (th->liquid)
        ui_shine(bar, 8, th->shine);
    if (toast[0] && osGetTime() - toast_at < TOAST_TIME)
        ui_text(toast, BOTTOM_W / 2, BAR_Y + 6, 0.42f, C2D_AlignCenter, toast_ok ? th->good : th->bad);
    else
        ui_text("< > skip tracks   L R other panels", BOTTOM_W / 2, BAR_Y + 6, 0.42f,
                C2D_AlignCenter, th->bar_text);
}
