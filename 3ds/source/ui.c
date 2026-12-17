#include "ui.h"

static C2D_TextBuf draw_buf;     // text drawn this frame, cleared every frame
static C2D_TextBuf measure_buf;  // scratch space for ui_text_width()

void ui_init(void)
{
    draw_buf = C2D_TextBufNew(4096);   // room for 4096 glyphs per frame
    measure_buf = C2D_TextBufNew(256);
}

void ui_exit(void)
{
    C2D_TextBufDelete(draw_buf);
    C2D_TextBufDelete(measure_buf);
}

void ui_begin_frame(void)
{
    C2D_TextBufClear(draw_buf);
}