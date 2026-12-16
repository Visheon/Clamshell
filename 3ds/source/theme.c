#include "theme.h"

// C2D_Color32(r, g, b, a) packs four 0-255 values into one u32.
// The hex values match "Default dark" in the plan's theme.json.
Theme theme_default(void)
{
    Theme t = {
        .bg     = C2D_Color32(0x12, 0x15, 0x1C, 0xFF), // #12151C
        .card   = C2D_Color32(0x1B, 0x1F, 0x29, 0xFF), // #1B1F29
        .border = C2D_Color32(0x2A, 0x2F, 0x3B, 0xFF), // #2A2F3B
        .text   = C2D_Color32(0xE8, 0xEA, 0xF0, 0xFF), // #E8EAF0
        .muted  = C2D_Color32(0x9A, 0xA3, 0xB5, 0xFF), // #9AA3B5
        .accent = C2D_Color32(0xFF, 0x8A, 0x3D, 0xFF), // #FF8A3D
        .good   = C2D_Color32(0x4A, 0xDE, 0x80, 0xFF), // #4ADE80
        .bad    = C2D_Color32(0xF8, 0x71, 0x71, 0xFF), // #F87171
        .radius = 12.0f,
    };
    return t;
}
