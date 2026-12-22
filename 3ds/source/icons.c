#include "icons.h"
#include <citro2d.h>
#include <string.h>

#include "iconset_t3x.h"   // made at build time from gfx/iconset.t3s: iconset_t3x, iconset_t3x_size

// The same names, in the same order, as the list in gfx/iconset.t3s and ICONS in
// the relay's config.py (a relay test checks the .t3s). Change one and change the others.
static const char *const NAMES[] = {
    "music", "play", "pause", "prev", "next", "volume", "vol-down", "vol-up", "mic", "mic-off",
    "headphones", "radio", "stop", "shuffle", "repeat", "mute", "speaker", "disc", "playlist",
    "waveform", "forward", "rewind", "vocal", "headset", "video", "camera", "video-off",
    "camera-off", "record", "live", "clapper", "film", "tv", "cast", "screen-share", "webcam",
    "image", "scissors", "satellite", "pip", "sparkles", "chat", "globe", "window", "terminal",
    "code", "mail", "message", "chats", "send", "phone", "calendar", "clock", "notes", "file",
    "book", "search", "cart", "bookmark", "link", "rss", "news", "map", "compass", "calculator",
    "palette", "pen", "brush", "todo", "bot", "brain", "users", "user", "gamepad", "controller",
    "dpad", "joystick", "trophy", "swords", "sword", "dice", "puzzle", "ghost", "crown", "target",
    "heart", "shield", "skull", "rocket", "flag", "gem", "party", "smile", "monitor", "cpu",
    "folder", "power", "lock", "gauge", "cloud", "bolt", "gear", "laptop", "keyboard", "mouse",
    "drive", "ram", "server", "database", "wifi", "wifi-off", "bluetooth", "battery", "plug",
    "printer", "usb", "refresh", "undo", "download", "upload", "trash", "copy", "clipboard",
    "sliders", "unlock", "key", "log-out", "moon", "eye", "eye-off", "bell", "bell-off", "maximize",
    "minimize", "grid", "app", "scan", "home", "star", "bulb", "lamp", "coffee", "pizza", "food",
    "fan", "thermometer", "sun", "rain", "umbrella", "car", "plane", "dog", "cat", "leaf", "flame",
    "droplet", "timer", "alarm", "gift", "shirt", "dumbbell", "plus", "minus", "check", "cross",
    "up", "down", "left", "right", "circle", "triangle", "hash", "info", "help", "warning", "wand",
};
#define ICON_COUNT (int)(sizeof NAMES / sizeof NAMES[0])
#define ICON_PIXELS 48.0f   // each picture in the texture is 48 x 48

static C2D_SpriteSheet sheet;

bool icons_init(void)
{
    sheet = C2D_SpriteSheetLoadFromMem(iconset_t3x, iconset_t3x_size);
    if (!sheet)
        return false;
    // Smooth when drawn smaller than 48 px (they always are).
    C2D_Image first = C2D_SpriteSheetGetImage(sheet, 0);
    C3D_TexSetFilter(first.tex, GPU_LINEAR, GPU_LINEAR);
    return true;
}

void icons_exit(void)
{
    if (sheet)
        C2D_SpriteSheetFree(sheet);
    sheet = NULL;
}

int icon_find(const char *name, int fallback)
{
    for (int i = 0; name && i < ICON_COUNT; i++)
        if (strcmp(NAMES[i], name) == 0)
            return i;
    return fallback;
}

void icon_draw(int id, float x, float y, float size, u32 color)
{
    if (!sheet || id < 0 || id >= ICON_COUNT)
        return;
    // A "plain tint" swaps the white of the lines for our colour, keeping their soft edges.
    C2D_ImageTint tint;
    C2D_PlainImageTint(&tint, color, 1.0f);
    float scale = size / ICON_PIXELS;
    C2D_DrawImageAt(C2D_SpriteSheetGetImage(sheet, id), x, y, 0, &tint, scale, scale);
}
