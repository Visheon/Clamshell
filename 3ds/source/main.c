// main.c: Clamshell milestone 1, "Hello from Clamshell" on both screens.
#include <3ds.h>       // libctru: system services (graphics setup, input, apt)
#include <citro2d.h>   // citro2d: 2D drawing on top of the 3DS GPU
#include "theme.h"

#define TOP_W    400.0f
#define BOTTOM_W 320.0f
#define SCREEN_H 240.0f

int main(void)
{
    // 1. Start the graphics stack. Order matters: gfx, then citro3d, then citro2d.
    gfxInitDefault();
    C3D_Init(C3D_DEFAULT_CMDBUF_SIZE);
    C2D_Init(C2D_DEFAULT_MAX_OBJECTS);
    C2D_Prepare();

    // 2. One render target per screen (GFX_LEFT = the normal, non-3D image).
    C3D_RenderTarget *top    = C2D_CreateScreenTarget(GFX_TOP, GFX_LEFT);
    C3D_RenderTarget *bottom = C2D_CreateScreenTarget(GFX_BOTTOM, GFX_LEFT);

    Theme theme = theme_default();

    // 3. Text is "parsed" once into a buffer of glyphs, then drawn every frame.
    //    The buffer holds up to 256 glyphs, plenty for three short strings.
    C2D_TextBuf textBuf = C2D_TextBufNew(256);
    C2D_Text title, subtitle, hint;
    C2D_TextParse(&title,    textBuf, "Hello from Clamshell");
    C2D_TextParse(&subtitle, textBuf, "Milestone 1: toolchain works");
    C2D_TextParse(&hint,     textBuf, "Press START to exit");
    C2D_TextOptimize(&title);
    C2D_TextOptimize(&subtitle);
    C2D_TextOptimize(&hint);

    // 4. Main loop. aptMainLoop() returns false when the system wants us to quit
    //    (HOME menu close, power off), so the app always exits cleanly.
    while (aptMainLoop())
    {
        hidScanInput();                     // read buttons once per frame
        if (hidKeysDown() & KEY_START)      // KeysDown = pressed this frame only
            break;

        C3D_FrameBegin(C3D_FRAME_SYNCDRAW); // wait for vsync, start a frame

        // Top screen: background, a card with an accent stripe, two lines of text.
        C2D_TargetClear(top, theme.bg);
        C2D_SceneBegin(top);
        C2D_DrawRectSolid(40, 80, 0, TOP_W - 80, 80, theme.card);
        C2D_DrawRectSolid(40, 80, 0, 4, 80, theme.accent);
        // C2D_AlignCenter centres on x; C2D_WithColor uses the last argument as colour.
        C2D_DrawText(&title, C2D_AlignCenter | C2D_WithColor,
                     TOP_W / 2, 98, 0, 0.9f, 0.9f, theme.text);
        C2D_DrawText(&subtitle, C2D_AlignCenter | C2D_WithColor,
                     TOP_W / 2, 132, 0, 0.5f, 0.5f, theme.muted);

        // Bottom screen: same theme, just the exit hint and an accent line.
        C2D_TargetClear(bottom, theme.bg);
        C2D_SceneBegin(bottom);
        C2D_DrawRectSolid(0, SCREEN_H - 2, 0, BOTTOM_W, 2, theme.accent);
        C2D_DrawText(&hint, C2D_AlignCenter | C2D_WithColor,
                     BOTTOM_W / 2, 110, 0, 0.6f, 0.6f, theme.muted);

        C3D_FrameEnd(0);                    // hand the frame to the GPU
    }

    // 5. Clean up in reverse order of setup.
    C2D_TextBufDelete(textBuf);
    C2D_Fini();
    C3D_Fini();
    gfxExit();
    return 0;
}
