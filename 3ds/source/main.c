// main.c: Clamshell, pair with the PC, talk or type to Claude, press deck buttons,
// watch the PC's stats and control its music. L and R switch the top screen between
// panels. X, Y, SELECT and D-pad up / down do what the config app on the PC says.
// The look (colours, tile style, wallpaper) comes from the relay's theme.json.
#include <3ds.h>       // libctru: system services (graphics setup, input, apt)
#include <citro2d.h>   // citro2d: 2D drawing on top of the 3DS GPU
#include <stdio.h>     // snprintf
#include <string.h>    // strcmp
#include <time.h>      // the clock in the header
#include "chat.h"
#include "confirm.h"
#include "deck.h"
#include "icons.h"
#include "keyboard.h"
#include "media.h"
#include "net.h"
#include "status.h"
#include "theme.h"
#include "ui.h"
#include "voice.h"
#include "wallpaper.h"

// Bottom screen buttons.
static const Rect BTN_MAIN     = { 20, 60, 280, 70 };  // "Enter code" while pairing
static const Rect BTN_NEW_CHAT = { 246, 3, 68, 18 };   // chip in the deck's header, on the Claude panel

// Top screen panels. "panels" in the deck message says which ones show, in L / R order.
typedef enum { PANEL_STATUS, PANEL_MEDIA, PANEL_CLAUDE, PANEL_WALLPAPER, PANEL_COUNT } Panel;
static const char *PANEL_NAMES[PANEL_COUNT] = { "status", "media", "claude", "wallpaper" };   // as in config.py
static const char *PANEL_TABS[PANEL_COUNT]  = { "Status", "Media", "Claude", "Wallpaper" };
static const int   PANEL_ICONS[PANEL_COUNT] = { ICON_GAUGE, ICON_MUSIC, ICON_CHAT, ICON_CAMERA };

static Panel order[PANEL_COUNT] = { PANEL_STATUS, PANEL_MEDIA, PANEL_CLAUDE, PANEL_WALLPAPER };
static int order_count = PANEL_COUNT;
static Panel panel = PANEL_STATUS;   // the panel on the top screen now
static unsigned chat_seen;   // chat_changes() when the Claude panel was last on screen
static Theme theme;          // the look, from the relay's "theme" message

// Where the current panel is in the L / R order, or -1 if it isn't in it.
static int order_index(void)
{
    for (int i = 0; i < order_count; i++)
        if (order[i] == panel)
            return i;
    return -1;
}

// L and R: step through the panels, wrapping round at either end.
static void turn_panel(int step)
{
    int i = order_index();
    panel = order[((i < 0 ? 0 : i) + step + order_count) % order_count];
}

// Read "panels": ["status", "media", "claude", "wallpaper"] from a deck message.
// A relay from before milestone 11 sends none: then the first three, as before.
static void load_panels(json_t *msg)
{
    json_t *list = json_object_get(msg, "panels");
    order_count = 0;
    size_t i;
    json_t *name;
    json_array_foreach(list, i, name) {
        for (int p = 0; p < PANEL_COUNT && order_count < PANEL_COUNT; p++)
            if (json_is_string(name) && strcmp(json_string_value(name), PANEL_NAMES[p]) == 0)
                order[order_count++] = (Panel)p;
    }
    if (order_count == 0) {
        Panel old[] = { PANEL_STATUS, PANEL_MEDIA, PANEL_CLAUDE };
        memcpy(order, old, sizeof old);
        order_count = 3;
    }
    if (order_index() < 0)
        panel = order[0];   // the panel on show was taken out
}

// Called by the system on events like sleep and wake (registered with aptHook below).
static void on_apt_event(APT_HookType hook, void *param)
{
    (void)param;
    if (hook == APTHOOK_ONSLEEP)
        net_on_sleep();
}

// net.c passes every message it doesn't handle itself to this function.
// A voice error also stops the mic. Then confirm cards, deck, stats and media messages,
// and the rest to the chat.
static void on_net_message(const char *type, json_t *msg)
{
    if (strcmp(type, "voice_error") == 0)
        voice_stop(false);   // the PC can't take the recording: stop listening
    if (strcmp(type, "deck") == 0) {
        load_panels(msg);    // then deck.c reads the pages
        media_load_colors(msg);
    }
    if (!wallpaper_handle(type, msg) && !theme_handle(type, msg, &theme) && !confirm_handle(type, msg)
            && !deck_handle(type, msg) && !status_handle(type, msg) && !media_handle(type, msg))
        chat_handle(type, msg);
}

// Open the keyboard, then send the question. The app is frozen while the
// keyboard is up, so we warn the relay first and resync the link afterwards.
static void ask_claude(void)
{
    static char text[1024];   // 300 characters can be up to 900 bytes of UTF-8
    net_send(json_pack("{s:s}", "t", "typing"));
    bool ok = keyboard_text(text, sizeof text, "Ask Claude something");
    net_resume();
    if (ok)
        chat_send(text);
}

// The keys the config app can give a job (deck.c knows what each one does now).
static const u32 JOB_KEYS = KEY_X | KEY_Y | KEY_SELECT | KEY_DUP | KEY_DDOWN;

// Do the job of every job key pressed this frame.
static void run_key_jobs(u32 down)
{
    for (u32 key = 1; key; key <<= 1) {   // each bit of the key mask in turn
        if (!(down & key & JOB_KEYS))
            continue;
        KeyJob job = deck_key_job(key);
        if (job == KEYJOB_PRESS) {
            deck_press_key(key);
        } else if (job == KEYJOB_TYPE && !chat_busy()) {
            panel = PANEL_CLAUDE;   // typing to Claude shows the Claude panel first
            ask_claude();
        } else if (job == KEYJOB_NEW_CHAT) {
            chat_clear();
        }
    }
}

static void ask_pairing_code(void)
{
    char code[8];
    net_send(json_pack("{s:s}", "t", "typing"));
    bool ok = keyboard_code(code, sizeof code);
    net_resume();
    if (ok)
        net_send(json_pack("{s:s, s:s}", "t", "pair", "code", code));
}

// Top screen before we're connected: the connection card from milestone 2.
static void draw_connecting(const Theme *th, bool net_ok)
{
    bool failed = net_ok && net_state() == NET_RETRY_WAIT;
    C2D_DrawRectSolid(40, 70, 0, TOP_W - 80, 100, th->card);
    C2D_DrawRectSolid(40, 70, 0, 4, 100, th->accent);
    C2D_DrawCircleSolid(66, 98, 0, 7, failed ? th->bad : th->accent);
    ui_text("Clamshell", 82, 86, 0.8f, 0, th->text);
    ui_text(net_ok ? net_status_text() : "Network service failed to start",
            60, 122, 0.55f, 0, th->muted);
    if (net_pc_ip()[0])
        ui_text(net_pc_ip(), 60, 144, 0.45f, 0, th->muted);
}

// Top screen while the PC wants the pairing code.
static void draw_pairing(const Theme *th)
{
    C2D_DrawRectSolid(40, 50, 0, TOP_W - 80, 140, th->card);
    C2D_DrawRectSolid(40, 50, 0, 4, 140, th->accent);
    ui_text("Pair with this PC", 60, 64, 0.75f, 0, th->text);
    ui_text(net_pc_name(), 60, 94, 0.55f, 0, th->accent);
    ui_text("Find the 6-digit code in the relay window", 60, 122, 0.5f, 0, th->muted);
    ui_text("on your PC, then press A to type it.", 60, 140, 0.5f, 0, th->muted);
    ui_text(net_status_text(), 60, 164, 0.5f, 0, th->text);
}

// Header above every panel: an icon per panel in L / R order, the current one a pill
// with its name; the date, the time and a "connected" dot on the right.
// Liquid Glass: how solid its cards are (about 55%) when there is no wallpaper.
#define LIQUID_ALPHA 0x8C

// Liquid Glass's top-screen background: the theme's colour fading towards its accent,
// with soft glows. (The bottom screen keeps to its own colour and the bar's.)
static void draw_liquid_bg(const Theme *th, float w)
{
    ui_liquid_bg(w, SCREEN_H, th->bg, theme_mix(th->bg, th->accent, 0.18f), th->accent, th->bar);
}

static void draw_header(const Theme *th)
{
    float x = 6;
    for (int i = 0; i < order_count; i++) {
        Panel p = order[i];
        if (p == panel) {
            Rect pill = { x, 4, 28 + ui_text_width(PANEL_TABS[p], 0.45f), 19 };
            ui_round_rect(pill, 9.5f, th->accent);
            icon_draw(PANEL_ICONS[p], x + 8, 7, 13, th->on_accent);
            ui_text(PANEL_TABS[p], x + 24, 6, 0.45f, 0, th->on_accent);
            x += pill.w + 4;
        } else {
            Rect pill = { x, 4, 26, 19 };
            ui_round_rect(pill, 9.5f, th->card);
            if (th->liquid)
                ui_shine(pill, 9.5f, th->shine);
            icon_draw(PANEL_ICONS[p], x + 6.5f, 7, 13, th->muted);
            // A dot on Claude when something new arrived while you were on another panel.
            if (p == PANEL_CLAUDE && chat_changes() != chat_seen)
                C2D_DrawCircleSolid(x + 23, 6, 0, 3, th->accent);
            x += pill.w + 4;
        }
    }

    time_t now = time(NULL);
    struct tm *t = localtime(&now);
    char clock[8], date[24];
    strftime(clock, sizeof clock, "%H:%M", t);
    strftime(date, sizeof date, "%a %d %b", t);
    C2D_DrawCircleSolid(TOP_W - 10, 13, 0, 3.5f, th->good);
    float clock_x = TOP_W - 18;
    ui_text(clock, clock_x, 3, 0.6f, C2D_AlignRight, th->text);
    ui_text(date, clock_x - ui_text_width(clock, 0.6f) - 6, 7, 0.42f, C2D_AlignRight, th->muted);
}

// The Wallpaper panel: the picture (or the theme's background) and a big clock.
static void draw_wallpaper_panel(const Theme *th)
{
    time_t now = time(NULL);
    struct tm *t = localtime(&now);
    char clock[8], date[32];
    strftime(clock, sizeof clock, "%H:%M", t);
    strftime(date, sizeof date, "%A %d %B", t);   // "Sunday 20 December"
    // A soft shadow under the text, so it reads on a bright picture.
    u32 shadow = C2D_Color32(0, 0, 0, 120);
    ui_text(clock, 18, 152, 1.8f, 0, shadow);
    ui_text(clock, 16, 150, 1.8f, 0, th->text);
    ui_text(date, 19, 207, 0.6f, 0, shadow);
    ui_text(date, 18, 206, 0.6f, 0, th->text);
    if (!wallpaper_on())
        ui_text("Pick a wallpaper in the config app's Wallpaper tab", TOP_W - 16, 40, 0.42f, C2D_AlignRight, th->muted);
}

int main(void)
{
    // 1. Graphics first (same as milestone 1), then the network.
    gfxInitDefault();
    C3D_Init(C3D_DEFAULT_CMDBUF_SIZE);
    C2D_Init(C2D_DEFAULT_MAX_OBJECTS * 2);   // rounded tiles and rings are many small pieces
    C2D_Prepare();
    ui_init();
    icons_init();   // if the icons fail to load, the deck still works without them

    C3D_RenderTarget *top    = C2D_CreateScreenTarget(GFX_TOP, GFX_LEFT);
    C3D_RenderTarget *bottom = C2D_CreateScreenTarget(GFX_BOTTOM, GFX_LEFT);
    theme = theme_default();

    bool net_ok = net_init();
    net_set_handler(on_net_message);
    chat_init();
    deck_init();
    confirm_init();
    status_init();
    media_init();
    wallpaper_init();
    voice_init();   // if the mic fails, pressing A says so in the chat
    aptHookCookie cookie;
    aptHook(&cookie, on_apt_event, NULL);

    // Holding the D-pad repeats: first repeat after 20 frames, then every 4.
    hidSetRepeatParameters(20, 4);

        // 2. Main loop.
    while (aptMainLoop())
    {
        hidScanInput();
        u32 down = hidKeysDown();
        u32 repeat = hidKeysDownRepeat();
        u32 held = hidKeysHeld();
        touchPosition touch;
        hidTouchRead(&touch);
        bool tapped = down & KEY_TOUCH;

        if (down & KEY_START)
            break;

        if (net_ok)
            net_update();
        NetState state = net_ok ? net_state() : NET_NO_WIFI;
        chat_update(state == NET_CONNECTED);
        deck_update(state == NET_CONNECTED);
        confirm_update(state == NET_CONNECTED);
        voice_update(state == NET_CONNECTED);
        status_update(state == NET_CONNECTED, panel == PANEL_STATUS);
        media_update(state == NET_CONNECTED, panel == PANEL_MEDIA);

        // Claude's confirm card needs the conversation beside it, so it brings the Claude panel up.
        if (state == NET_CONNECTED && confirm_active())
            panel = PANEL_CLAUDE;
        if (panel == PANEL_CLAUDE)
            chat_seen = chat_changes();   // on screen, so nothing is unread

        // Input. The keyboard takes over the screens, so this runs before the frame starts.
        if (state == NET_NEED_PAIR) {
            if ((down & KEY_A) || (tapped && ui_hit(BTN_MAIN, touch)))
                ask_pairing_code();
        } else if (state == NET_CONNECTED && voice_recording()) {
            // Listening while A is held: letting go sends it, B throws it away.
            if (down & KEY_B)
                voice_stop(false);
            else if (!(held & KEY_A))
                voice_stop(true);
        } else if (state == NET_CONNECTED && confirm_active()) {
            // Claude is waiting on the confirm card: A runs, B cancels, and the
            // deck can't be tapped until it is gone.
            if (down & KEY_A)
                confirm_answer(true);
            else if (down & KEY_B)
                confirm_answer(false);
            else if (tapped)
                confirm_tap(touch);
            if (repeat & (KEY_DUP | KEY_CPAD_UP))
                chat_scroll(-1);
            if (repeat & (KEY_DDOWN | KEY_CPAD_DOWN))
                chat_scroll(1);
        } else if (state == NET_CONNECTED) {
            // Talking to Claude switches to the Claude panel first, from any panel.
            if ((down & KEY_A) && !chat_busy()) {
                panel = PANEL_CLAUDE;
                if (!voice_start())
                    chat_problem("The microphone didn't start. Try typing instead.");
            } else if (tapped && panel == PANEL_MEDIA)
                media_tap(touch);   // the Media page is on the bottom screen
            else if (tapped && panel == PANEL_CLAUDE && !deck_settings_open() && ui_hit(BTN_NEW_CHAT, touch))
                chat_clear();
            else if (tapped)
                deck_tap(touch);
            if ((down & KEY_B) && deck_settings_open())
                deck_close_settings();   // B goes back from the Settings page
            run_key_jobs(down);
            // D-pad left and right: skip tracks on the Media page, else turn deck pages.
            if (down & KEY_DLEFT) {
                if (panel == PANEL_MEDIA)
                    media_key("previous");
                else
                    deck_turn_page(-1);
            }
            if (down & KEY_DRIGHT) {
                if (panel == PANEL_MEDIA)
                    media_key("next");
                else
                    deck_turn_page(1);
            }
            if (down & KEY_L)
                turn_panel(-1);
            if (down & KEY_R)
                turn_panel(1);
            // The Circle Pad scrolls the chat; so does the D-pad while up / down have no job.
            u32 scroll_up = KEY_CPAD_UP | (deck_key_job(KEY_DUP) == KEYJOB_NONE ? KEY_DUP : 0);
            u32 scroll_down = KEY_CPAD_DOWN | (deck_key_job(KEY_DDOWN) == KEYJOB_NONE ? KEY_DDOWN : 0);
            if (panel == PANEL_CLAUDE && (repeat & scroll_up))
                chat_scroll(-1);
            if (panel == PANEL_CLAUDE && (repeat & scroll_down))
                chat_scroll(1);
        }

            ui_begin_frame();
        C3D_FrameBegin(C3D_FRAME_SYNCDRAW);

        // Top screen: the current panel when connected, pairing card when the PC asks,
        // else the connection card.
        C2D_TargetClear(top, theme.bg);
        C2D_SceneBegin(top);
        if (state == NET_CONNECTED) {
            // Over a wallpaper, cards are see-through by the theme's "glass" amount;
            // Liquid Glass makes them see-through over its glowing background too.
            Theme over = theme;
            if (wallpaper_on())
                over.card = theme_alpha(theme.card, theme.glass);
            else if (theme.liquid) {
                over.card = theme_alpha(theme.card, LIQUID_ALPHA);
                draw_liquid_bg(&theme, TOP_W);
            }
            wallpaper_draw_top(panel == PANEL_WALLPAPER ? 0 : theme.darken);
            draw_header(&over);
            if (panel == PANEL_STATUS)
                status_draw(&over);
            else if (panel == PANEL_MEDIA)
                media_draw_top(&over);
            else if (panel == PANEL_WALLPAPER)
                draw_wallpaper_panel(&over);
            else
                chat_draw(&over);
        } else if (state == NET_NEED_PAIR) {
            draw_pairing(&theme);
        } else {
            draw_connecting(&theme, net_ok);
        }

        // Bottom screen: buttons for whatever the top screen shows.
        // The bottom screen has its own background colour; everything drawn there
        // sees it as bg (Outline tiles, for one, are filled with it).
        Theme under = theme;
        under.bg = theme.bottom;
        C2D_TargetClear(bottom, under.bg);
        C2D_SceneBegin(bottom);
        if (theme.liquid) {   // see-through tiles and bar here too
            under.card = theme_alpha(theme.card, LIQUID_ALPHA);
            under.bar = theme_alpha(theme.bar, LIQUID_ALPHA);
            if (!(state == NET_CONNECTED && theme.wallpaper_bottom && wallpaper_on()))
                ui_liquid_bg(BOTTOM_W, SCREEN_H, under.bg, theme_mix(under.bg, theme.bar, 0.35f),
                             theme.bar, theme.bar);
        }
        if (state == NET_CONNECTED && theme.wallpaper_bottom)
            wallpaper_draw_bottom(theme.darken);
        if (state == NET_CONNECTED && voice_recording()) {
            voice_draw(&under);
        } else if (state == NET_CONNECTED && confirm_active()) {
            confirm_draw(&under);
        } else if (state == NET_CONNECTED && panel == PANEL_MEDIA) {
            media_draw_bottom(&under);   // the Media page goes with the Media panel
        } else if (state == NET_CONNECTED) {
            // On the Claude panel a "New chat" chip sits at the right of the header.
            bool chip = panel == PANEL_CLAUDE && !deck_settings_open();
            deck_draw(&under, chip ? BTN_NEW_CHAT.x - 8 : BOTTOM_W - 8);
            if (chip) {
                ui_round_rect(BTN_NEW_CHAT, 9, under.card);
                if (under.liquid)
                    ui_shine(BTN_NEW_CHAT, 9, under.shine);
                ui_text("New chat", BTN_NEW_CHAT.x + BTN_NEW_CHAT.w / 2, BTN_NEW_CHAT.y + 3, 0.4f,
                        C2D_AlignCenter, theme.text);
            }
        } else if (state == NET_NEED_PAIR) {
            ui_button(BTN_MAIN, "Enter code (A)", theme.accent, theme.text);
        } else {
            ui_text("Press START to exit", BOTTOM_W / 2, 110, 0.6f, C2D_AlignCenter, theme.muted);
        }

        C3D_FrameEnd(0);
    }

    // 3. Clean up in reverse order of setup.
    aptUnhook(&cookie);
    voice_exit();
    media_exit();
    wallpaper_exit();
    icons_exit();
    if (net_ok)
        net_exit();
    ui_exit();
    C2D_Fini();
    C3D_Fini();
    gfxExit();
    return 0;
}
