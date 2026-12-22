// main.c: Clamshell, pair with the PC, talk or type to Claude, press deck buttons,
// watch the PC's stats and control its music. L and R switch the top screen between
// panels. X, Y, SELECT and D-pad up / down do what the config app on the PC says.
#include <3ds.h>       // libctru: system services (graphics setup, input, apt)
#include <citro2d.h>   // citro2d: 2D drawing on top of the 3DS GPU
#include <string.h>    // strcmp
#include "chat.h"
#include "confirm.h"
#include "deck.h"
#include "keyboard.h"
#include "media.h"
#include "net.h"
#include "status.h"
#include "theme.h"
#include "ui.h"
#include "voice.h"

// Bottom screen buttons.
static const Rect BTN_MAIN     = { 20, 60, 280, 70 };  // "Enter code" while pairing
static const Rect BTN_NEW_CHAT = { 242, 3, 72, 20 };   // small chip in the deck's header

// Top screen panels, in L / R order. Wallpaper joins them in a later milestone.
typedef enum { PANEL_STATUS, PANEL_MEDIA, PANEL_CLAUDE, PANEL_COUNT } Panel;
static const char *PANEL_TITLES[PANEL_COUNT] = { "PC status", "Media", "Claude" };
static const char *PANEL_TABS[PANEL_COUNT]   = { "Status", "Media", "Claude" };

static Panel panel = PANEL_STATUS;   // the panel on the top screen now
static unsigned chat_seen;   // chat_changes() when the Claude panel was last on screen

// L and R: step through the panels, wrapping round at either end.
static void turn_panel(int step)
{
    panel = (Panel)((panel + step + PANEL_COUNT) % PANEL_COUNT);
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
    if (!confirm_handle(type, msg) && !deck_handle(type, msg) && !status_handle(type, msg)
            && !media_handle(type, msg))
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

// Header bar above every panel: its title on the left, a tab per panel in the
// middle (the current one lit, L and R either side), PC name and a dot on the right.
static void draw_header(const Theme *th)
{
    const float tab_w = 56, tab_gap = 4;
    C2D_DrawRectSolid(0, 0, 0, TOP_W, 26, th->card);
    C2D_DrawRectSolid(0, 26, 0, TOP_W, 1, th->border);
    ui_text(PANEL_TITLES[panel], 12, 5, 0.6f, 0, th->text);

    float x = TOP_W / 2 - (PANEL_COUNT * tab_w + (PANEL_COUNT - 1) * tab_gap) / 2;
    ui_text("L", x - 10, 7, 0.45f, C2D_AlignCenter, th->muted);
    for (int i = 0; i < PANEL_COUNT; i++) {
        bool current = i == (int)panel;
        C2D_DrawRectSolid(x, 4, 0, tab_w, 18, current ? th->accent : th->border);
        ui_text(PANEL_TABS[i], x + tab_w / 2, 6, 0.45f, C2D_AlignCenter, current ? th->bg : th->text);
        // A dot on the Claude tab when something new arrived while you were on another panel.
        if (i == PANEL_CLAUDE && !current && chat_changes() != chat_seen)
            C2D_DrawCircleSolid(x + tab_w - 4, 6, 0, 3, th->accent);
        x += tab_w + tab_gap;
    }
    ui_text("R", x + 6, 7, 0.45f, C2D_AlignCenter, th->muted);

    // Windows PC names are up to 15 characters; skip it if it would run into the tabs.
    if (ui_text_width(net_pc_name(), 0.4f) < 90)
        ui_text(net_pc_name(), TOP_W - 22, 8, 0.4f, C2D_AlignRight, th->muted);
    C2D_DrawCircleSolid(TOP_W - 12, 13, 0, 4, th->good);
}

int main(void)
{
    // 1. Graphics first (same as milestone 1), then the network.
    gfxInitDefault();
    C3D_Init(C3D_DEFAULT_CMDBUF_SIZE);
    C2D_Init(C2D_DEFAULT_MAX_OBJECTS);
    C2D_Prepare();
    ui_init();

    C3D_RenderTarget *top    = C2D_CreateScreenTarget(GFX_TOP, GFX_LEFT);
    C3D_RenderTarget *bottom = C2D_CreateScreenTarget(GFX_BOTTOM, GFX_LEFT);
    Theme theme = theme_default();

    bool net_ok = net_init();
    net_set_handler(on_net_message);
    chat_init();
    deck_init();
    confirm_init();
    status_init();
    media_init();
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
            else if (tapped && ui_hit(BTN_NEW_CHAT, touch))
                chat_clear();
            else if (tapped)
                deck_tap(touch);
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
            draw_header(&theme);
            if (panel == PANEL_STATUS)
                status_draw(&theme);
            else if (panel == PANEL_MEDIA)
                media_draw_top(&theme);
            else
                chat_draw(&theme);
        } else if (state == NET_NEED_PAIR) {
            draw_pairing(&theme);
        } else {
            draw_connecting(&theme, net_ok);
        }

        // Bottom screen: buttons for whatever the top screen shows.
        C2D_TargetClear(bottom, theme.bg);
        C2D_SceneBegin(bottom);
        if (state == NET_CONNECTED && voice_recording()) {
            voice_draw(&theme);
        } else if (state == NET_CONNECTED && confirm_active()) {
            confirm_draw(&theme);
        } else if (state == NET_CONNECTED && panel == PANEL_MEDIA) {
            media_draw_bottom(&theme);   // the Media page goes with the Media panel
        } else if (state == NET_CONNECTED) {
            deck_draw(&theme);
            C2D_DrawRectSolid(BTN_NEW_CHAT.x, BTN_NEW_CHAT.y, 0, BTN_NEW_CHAT.w, BTN_NEW_CHAT.h, theme.border);
            ui_text("New chat", BTN_NEW_CHAT.x + BTN_NEW_CHAT.w / 2, BTN_NEW_CHAT.y + 4, 0.42f,
                    C2D_AlignCenter, theme.text);
        } else if (state == NET_NEED_PAIR) {
            ui_button(BTN_MAIN, "Enter code (A)", theme.accent, theme.text);
        } else {
            ui_text("Press START to exit", BOTTOM_W / 2, 110, 0.6f, C2D_AlignCenter, theme.muted);
        }
        C2D_DrawRectSolid(0, SCREEN_H - 2, 0, BOTTOM_W, 2, theme.accent);

        C3D_FrameEnd(0);
    }

    // 3. Clean up in reverse order of setup.
    aptUnhook(&cookie);
    voice_exit();
    media_exit();
    if (net_ok)
        net_exit();
    ui_exit();
    C2D_Fini();
    C3D_Fini();
    gfxExit();
    return 0;
}
