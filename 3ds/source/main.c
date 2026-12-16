// main.c: Clamshell milestone 2, connect to the relay on the PC and show the link status.
#include <3ds.h>       // libctru: system services (graphics setup, input, apt)
#include <citro2d.h>   // citro2d: 2D drawing on top of the 3DS GPU
#include "net.h"
#include "theme.h"

#define TOP_W    400.0f
#define BOTTOM_W 320.0f
#define SCREEN_H 240.0f

// Called by the system on events like sleep and wake (registered with aptHook below).
static void on_apt_event(APT_HookType hook, void *param)
{
    (void)param;
    if (hook == APTHOOK_ONSLEEP)
        net_on_sleep();
}

// Draw one line of text that changes from frame to frame.
static void draw_line(C2D_TextBuf buf, const char *str, float x, float y,
                      float size, u32 flags, u32 color)
{
    C2D_Text text;
    C2D_TextParse(&text, buf, str);
    C2D_TextOptimize(&text);
    C2D_DrawText(&text, flags | C2D_WithColor, x, y, 0, size, size, color);
}

int main(void)
{
    // 1. Graphics first (same as milestone 1), then the network.
    gfxInitDefault();
    C3D_Init(C3D_DEFAULT_CMDBUF_SIZE);
    C2D_Init(C2D_DEFAULT_MAX_OBJECTS);
    C2D_Prepare();

    C3D_RenderTarget *top    = C2D_CreateScreenTarget(GFX_TOP, GFX_LEFT);
    C3D_RenderTarget *bottom = C2D_CreateScreenTarget(GFX_BOTTOM, GFX_LEFT);
    Theme theme = theme_default();

    bool net_ok = net_init();
    aptHookCookie cookie;
    aptHook(&cookie, on_apt_event, NULL);

    // Text changes every frame now, so we clear and refill this buffer each frame.
    C2D_TextBuf textBuf = C2D_TextBufNew(512);

    // 2. Main loop.
    while (aptMainLoop())
    {
        hidScanInput();
        if (hidKeysDown() & KEY_START)
            break;

        if (net_ok)
            net_update();

        bool connected = net_ok && net_state() == NET_CONNECTED;
        u32 dot = connected ? theme.good
                : (net_ok && net_state() == NET_RETRY_WAIT) ? theme.bad
                : theme.accent;

        C2D_TextBufClear(textBuf);
        C3D_FrameBegin(C3D_FRAME_SYNCDRAW);

        // Top screen: a status card with a coloured dot, the PC name and the state.
        C2D_TargetClear(top, theme.bg);
        C2D_SceneBegin(top);
        C2D_DrawRectSolid(40, 70, 0, TOP_W - 80, 100, theme.card);
        C2D_DrawRectSolid(40, 70, 0, 4, 100, theme.accent);
        C2D_DrawCircleSolid(66, 98, 0, 7, dot);
        draw_line(textBuf, connected ? net_pc_name() : "Clamshell",
                  82, 86, 0.8f, 0, theme.text);
        draw_line(textBuf, net_ok ? net_status_text() : "Network service failed to start",
                  60, 122, 0.55f, 0, theme.muted);
        if (net_pc_ip()[0])
            draw_line(textBuf, net_pc_ip(), 60, 144, 0.45f, 0, theme.muted);

        // Bottom screen: exit hint and accent line, as before.
        C2D_TargetClear(bottom, theme.bg);
        C2D_SceneBegin(bottom);
        C2D_DrawRectSolid(0, SCREEN_H - 2, 0, BOTTOM_W, 2, theme.accent);
        draw_line(textBuf, "Press START to exit", BOTTOM_W / 2, 110, 0.6f,
                  C2D_AlignCenter, theme.muted);

        C3D_FrameEnd(0);
    }

    // 3. Clean up in reverse order of setup.
    aptUnhook(&cookie);
    if (net_ok)
        net_exit();
    C2D_TextBufDelete(textBuf);
    C2D_Fini();
    C3D_Fini();
    gfxExit();
    return 0;
}
