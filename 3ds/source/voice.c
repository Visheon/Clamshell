#include "voice.h"
#include "net.h"
#include "ui.h"

#include <3ds.h>
#include <malloc.h>   // memalign
#include <math.h>     // sqrtf
#include <stdio.h>
#include <stdlib.h>

#define MIC_BUF_SIZE 0x30000   // 192 KB handed to the mic service (about 6 s of audio)
#define MIC_RATE     16364     // MICU_SAMPLE_RATE_16360 really runs at 16364.479 Hz
#define CHUNK_BYTES  3272      // a tenth of a second: 16364 samples x 2 bytes / 10
#define MAX_MS       15000     // stop by itself after 15 seconds
#define HEADER_H     26.0f

static u8  *mic_buf;           // the mic service writes samples here, round and round
static u32  mic_data_size;     // how much of mic_buf holds samples (a little less than its size)
static u32  read_pos;          // where in mic_buf we have read up to
static bool mic_ok;            // micInit worked
static bool recording;
static u64  started_at;        // when A was pressed (ms)
static u8   chunk[CHUNK_BYTES];// audio collected but not sent yet
static int  chunk_len;
static float level;            // loudness for the meter, 0 to 1

// ---- Helpers ----

// Send what's in chunk: first a line saying how many bytes follow, then the bytes.
static void send_chunk(void)
{
    if (chunk_len == 0)
        return;
    if (net_send(json_pack("{s:s, s:i}", "t", "voice_data", "bytes", chunk_len)))
        net_send_bytes(chunk, chunk_len);
    chunk_len = 0;
}

// Copy every sample the mic has written since last time into chunk, sending
// each full chunk as it fills. mic_buf is a ring: after its last byte the mic
// starts again at 0, so read_pos wraps round with % too.
static void pull_audio(void)
{
    u32 end = micGetLastSampleOffset();   // where the mic will write next
    while (read_pos != end) {
        chunk[chunk_len++] = mic_buf[read_pos];
        read_pos = (read_pos + 1) % mic_data_size;

        // After every second byte we have a whole 16-bit sample: track the loudest.
        if (chunk_len % 2 == 0) {
            s16 sample = (s16)(chunk[chunk_len - 2] | (chunk[chunk_len - 1] << 8));
            float v = (sample < 0 ? -(float)sample : (float)sample) / 32768.0f;
            if (v > level)
                level = v;
        }
        if (chunk_len == CHUNK_BYTES)
            send_chunk();
    }
}

static void mic_off(void)
{
    MICU_StopSampling();
    recording = false;
}

// ---- Public functions ----

bool voice_init(void)
{
    // The mic service needs a 4 KB aligned buffer, like the socket service in net.c.
    mic_buf = memalign(0x1000, MIC_BUF_SIZE);
    mic_ok = mic_buf && R_SUCCEEDED(micInit(mic_buf, MIC_BUF_SIZE));
    if (mic_ok)
        mic_data_size = micGetSampleDataSize();
    recording = false;
    return mic_ok;
}

void voice_exit(void)
{
    if (recording)
        mic_off();
    if (mic_ok)
        micExit();
    free(mic_buf);
}

bool voice_start(void)
{
    if (!mic_ok || recording)
        return false;
    if (!net_send(json_pack("{s:s, s:i}", "t", "voice_start", "rate", MIC_RATE)))
        return false;

    // Sampling always starts at offset 0 of the buffer, so we read from 0 too.
    // "true" = loop: when the buffer is full the mic wraps round to the start.
    read_pos = 0;
    chunk_len = 0;
    level = 0;
    if (R_FAILED(MICU_StartSampling(MICU_ENCODING_PCM16_SIGNED, MICU_SAMPLE_RATE_16360,
                                    0, mic_data_size, true))) {
        net_send(json_pack("{s:s}", "t", "voice_cancel"));
        return false;
    }
    recording = true;
    started_at = osGetTime();
    return true;
}

void voice_update(bool connected)
{
    if (!recording)
        return;
    if (!connected) {
        mic_off();   // nobody to send to; the relay forgets the recording when the link drops
        return;
    }
    pull_audio();
    level *= 0.9f;   // the meter falls back slowly between loud moments
    if (osGetTime() - started_at >= MAX_MS)
        voice_stop(true);
}

void voice_stop(bool send)
{
    if (!recording)
        return;
    if (send) {
        pull_audio();    // the last few samples since this frame's update
        send_chunk();    // plus whatever didn't fill a whole chunk
        net_send(json_pack("{s:s}", "t", "voice_end"));
    } else {
        net_send(json_pack("{s:s}", "t", "voice_cancel"));
    }
    mic_off();
}

bool voice_recording(void)
{
    return recording;
}

// ---- Drawing ----

void voice_draw(const Theme *th)
{
    u64 gone = osGetTime() - started_at;

    // Header with a dot that pulses twice a second.
    C2D_DrawRectSolid(0, 0, 0, BOTTOM_W, HEADER_H, th->card);
    C2D_DrawRectSolid(0, HEADER_H, 0, BOTTOM_W, 1, th->accent);
    C2D_DrawCircleSolid(16, 13, 0, (gone / 250) % 2 ? 5 : 4, th->bad);
    ui_text("Listening", 28, 5, 0.5f, 0, th->text);

    ui_text("Release A to send", BOTTOM_W / 2, 56, 0.75f, C2D_AlignCenter, th->text);
    ui_text("B cancels", BOTTOM_W / 2, 86, 0.5f, C2D_AlignCenter, th->muted);

    // Level meter. sqrtf makes quiet speech show up instead of hugging the left.
    float full = BOTTOM_W - 48;
    float loud = sqrtf(level);
    C2D_DrawRectSolid(24, 124, 0, full, 14, th->border);
    C2D_DrawRectSolid(24, 124, 0, full * (loud > 1 ? 1 : loud), 14, th->accent);

    // Time used out of the 15 seconds.
    char note[32];
    snprintf(note, sizeof note, "%.1f s of %d s", gone / 1000.0, MAX_MS / 1000);
    C2D_DrawRectSolid(24, 160, 0, full, 4, th->border);
    C2D_DrawRectSolid(24, 160, 0, full * (gone > MAX_MS ? MAX_MS : gone) / MAX_MS, 4, th->muted);
    ui_text(note, BOTTOM_W / 2, 172, 0.45f, C2D_AlignCenter, th->muted);
}
