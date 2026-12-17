#include "keyboard.h"
#include <3ds.h>

#define MAX_CHARS 300   // characters the user may type in one message

bool keyboard_text(char *out, size_t size, const char *hint)
{
    SwkbdState kb;
    swkbdInit(&kb, SWKBD_TYPE_NORMAL, 2, MAX_CHARS);      // 2 buttons: Cancel and OK
    swkbdSetHintText(&kb, hint);                          // grey text shown while empty
    swkbdSetValidation(&kb, SWKBD_NOTEMPTY_NOTBLANK, 0, 0);
    swkbdSetFeatures(&kb, SWKBD_PREDICTIVE_INPUT);        // word suggestions
    out[0] = '\0';
    return swkbdInputText(&kb, out, size) == SWKBD_BUTTON_CONFIRM;
}

bool keyboard_code(char *out, size_t size)
{
    SwkbdState kb;
    swkbdInit(&kb, SWKBD_TYPE_NUMPAD, 2, 6);
    swkbdSetHintText(&kb, "6-digit code from your PC");
    swkbdSetValidation(&kb, SWKBD_FIXEDLEN, 0, 0);        // exactly 6 digits
    swkbdSetNumpadKeys(&kb, 0, 0);                        // no extra keys beside 0-9
    out[0] = '\0';
    return swkbdInputText(&kb, out, size) == SWKBD_BUTTON_CONFIRM;
}