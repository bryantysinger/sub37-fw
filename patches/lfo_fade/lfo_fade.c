/*
 * LFO delay and fade-in for the Subsequent 37 (main C28x image, firmware
 * 1.2.0): delayed vibrato, per MOD bus.
 *
 * When a bus's FADE IN is on, its LFO's contribution to the bus is held at
 * zero for DELAY after a note, then ramps linearly to full over FADE TIME.
 * Only the LFO is scaled, when it is the bus's source (SOURCE not on
 * F.EG/PGM): PGM sources, CTRL4 SRC = LFO and the other bus's view of this
 * LFO are untouched, and the bus's rate LED shows the faded signal.
 *
 * The fade restarts exactly when stock KB RESET would reset the LFO: on a
 * note that starts from no keys held, on every note when amp EG MULTI-TRIG
 * is on, and with the arpeggiator running and STEP 1 RESET on, only on the
 * pattern's first note. It does not depend on KB RESET being on.
 *
 * Settings, saved with presets (spare parameters, see notes.md):
 *   FADE IN on/off   73 (MOD 1), 74 (MOD 2)   (NRPN 473 / 474)
 *   DELAY            59, 78                   (NRPN 459 / 478)
 *   FADE TIME        75, 123                  (NRPN 475 / 523)
 * DELAY and FADE TIME are indexes 0-29 into TIMES_CS (0 to 10 s); larger
 * values (MIDI) are scaled onto the same 30 steps. Turning FADE IN on with
 * both times at 0 sets 0.50 s and 1.00 s, so it is not silently inert.
 *
 * Panel: KB RESET short press is stock (on release); held 0.5 s it toggles
 * FADE IN. While FADE IN is on, the KB RESET LED keeps showing KB RESET and
 * inverts for 0.1 s every 0.7 s.
 *
 * Entry points:
 *   fade_src1/2   replace MOVL XAR0,#LFO+0x6C ; MOV32 R0H,*+XAR2[AR0] in the
 *                 control tick fn_3da3fc (0x3DA416 MOD 1, 0x3DA42B MOD 2):
 *                 return the LFO output times the fade gain in R0H.
 *   fade_note     (lfo_fade_stubs.asm) replaces the VARIANCE call at
 *                 0x3D9DF8 in the note-on handler; restarts the fades.
 *   fade_press1/2 replace the new-press test in the KB RESET handlers
 *                 (codes 0x58 at 0x3DC045, 0x5B at 0x3DC00B).
 *   fade_poll     replaces the main loop's call to fn_3ec6d7 (0x3EB24A):
 *                 reads the settings, fires holds, drives the LED.
 */

#define TICKS_PER_CS    133             /* control tick 75 us: 133.33 per 10 ms */
#define HOLD_US         500000UL        /* as HI RANGE's hold */
#define STEADY_US       600000UL
#define FLASH_US        100000UL
#define N_TIMES         30u
#define DEF_DELAY       9u              /* 0.50 s */
#define DEF_FADE        14u             /* 1.00 s */
#define MAGIC           0x46414445UL    /* "FADE" */

#ifndef U16
#define U16 unsigned int
#define U32 unsigned long
#endif

#ifndef STATE_ADDR
#define STATE_ADDR      0x13F00UL       /* free L8 RAM, 0x13F00-0x13F3F */
#endif
#ifndef PARAM_TABLE
#define PARAM_TABLE     0x11440UL       /* 10 words per parameter */
#endif
#ifndef LFO_OUT_ADDR
#define LFO_OUT_ADDR(n) ((n) ? 0xCD84UL : 0xCD16UL)   /* engine 0xC4C0 + 0x856 / 0x8C4 */
#endif
#ifndef KBR_ADDR
#define KBR_ADDR(n)     ((n) ? 0xCA74UL : 0xCA72UL)   /* KB RESET flags, engine + 0x5B2 / 0x5B4 */
#endif
#ifndef UI_OBJ
#define UI_OBJ          ((void *)0xD080UL)
#endif

#ifndef HOST
typedef U16 (*press_fn)(void *);
typedef void (*orig_fn)(void *);
typedef void (*setter_fn)(U16, U16, void *);
typedef void (*led_fn)(void *, U16, U16);
typedef U32 (*now_fn)(void *);
#define PRESSED(b)      ((press_fn)0x3ED721UL)(b)
#define RELEASED(b)     ((press_fn)0x3ED71EUL)(b)
#define ORIG(o)         ((orig_fn)0x3EC6D7UL)(o)
#define SETTER(i, v, o) ((setter_fn)0x3DAF8FUL)((i), (v), (o))
#define LED(o, id, on)  ((led_fn)0x3DAD10UL)((o), (id), (on))
#define NOW()           ((now_fn)0x3EAA37UL)((void *)0xA040UL)
#define RECIP(d)        recip(d)
static float recip(float d)
{
    float r = __einvf32(d);             /* 8-bit estimate, two Newton steps */
    r = r * (2.0f - d * r);
    return r * (2.0f - d * r);
}
#endif

#ifndef PARAM_VALUE
#define PARAM_VALUE(idx) param_value(idx)
static U16 param_value(U16 idx)
{
    volatile U16 *e = (volatile U16 *)(PARAM_TABLE + 10UL * idx);
    return *(volatile U16 *)(*(volatile U32 *)(e + 4));
}
#endif

/* 0 to 10 s in centiseconds; the panel's option list has the same 30. */
static const U16 TIMES_CS[N_TIMES] = {
    0, 5, 10, 15, 20, 25, 30, 35, 40, 50, 60, 70, 80, 90, 100,
    120, 140, 160, 180, 200, 250, 300, 350, 400, 500, 600, 700, 800, 900, 1000,
};
static const U16 IDX_ON[2] = { 73u, 74u };
static const U16 IDX_DELAY[2] = { 59u, 78u };
static const U16 IDX_FADE[2] = { 75u, 123u };
static const U16 LED_ID[2] = { 0x14u, 0x1Fu };

struct fade_state {
    U32 magic;
    U32 count[2];                       /* control ticks since the restart */
    U32 delay[2];                       /* in ticks */
    U32 fade[2];                        /* in ticks */
    float inv[2];                       /* 1 / fade */
    U32 t0[2];                          /* KB RESET press time */
    U32 led_t;                          /* start of the current LED phase */
    U16 on[2];                          /* read by the tick */
    U16 was_on[2];
    U16 armed[2], fired[2];
    U16 flash;
};
#define ST (*(struct fade_state *)STATE_ADDR)    /* single 32-bit accesses: the tick sees whole values */
#define LFO_OUT(n) (*(volatile float *)LFO_OUT_ADDR(n))
#define KBR(n) (*(volatile U16 *)KBR_ADDR(n))

static void init(void)
{
    volatile U16 *w = (volatile U16 *)STATE_ADDR;
    U16 k;

    if (ST.magic == MAGIC)
        return;
    for (k = 0; k < sizeof(struct fade_state); k++)
        w[k] = 0;
    ST.count[0] = ST.count[1] = 0x7FFFFFFFUL;    /* finished: full depth */
    ST.magic = MAGIC;
}

/* ---- control tick (interrupt, 13.33 kHz) ---- */

static float gain(U16 n)
{
    U32 t;

    if (ST.magic != MAGIC || !ST.on[n])
        return 1.0f;
    t = ST.count[n];
    if (t < ST.delay[n]) {
        ST.count[n] = t + 1;
        return 0.0f;
    }
    t -= ST.delay[n];
    if (t >= ST.fade[n])
        return 1.0f;                    /* done; stop counting */
    ST.count[n] = ST.count[n] + 1;
    return (float)t * ST.inv[n];
}

float fade_src1(void) { return LFO_OUT(0) * gain(0); }
float fade_src2(void) { return LFO_OUT(1) * gain(1); }

/* From the note-on handler, when stock KB RESET would reset. */
void fade_restart(void)
{
    if (ST.magic != MAGIC)
        return;
    ST.count[0] = 0;
    ST.count[1] = 0;
}

/* ---- buttons and settings (main loop) ---- */

static U16 index_of(U16 v)
{
    if (v < N_TIMES)
        return v;
    if (v > 16383u)
        v = 16383u;
    return (U16)(((U32)v * N_TIMES) >> 14);
}

static U32 ticks(U16 i)
{
    U32 cs = TIMES_CS[i];
    return cs * TICKS_PER_CS + ((cs * 85UL) >> 8);   /* x 133.33 */
}

static U16 press(U16 n, void *btn)
{
    init();
    if (PRESSED(btn)) {
        ST.armed[n] = 1;
        ST.fired[n] = 0;
        ST.t0[n] = NOW();
        return 0;                       /* wait: short or long */
    }
    if (RELEASED(btn) && ST.armed[n]) {
        ST.armed[n] = 0;
        return ST.fired[n] ? 0 : 1;     /* short: the stock KB RESET toggle */
    }
    return 0;
}

U16 fade_press1(void *btn) { return press(0, btn); }
U16 fade_press2(void *btn) { return press(1, btn); }

static void hold(U16 n)
{
    if (ST.armed[n] && !ST.fired[n] && NOW() - ST.t0[n] >= HOLD_US) {
        ST.fired[n] = 1;
        SETTER(IDX_ON[n], PARAM_VALUE(IDX_ON[n]) ? 0u : 1u, UI_OBJ);
    }
}

static void settings(U16 n)
{
    U32 f;
    U16 on, d, i;

    on = PARAM_VALUE(IDX_ON[n]) ? 1u : 0u;
    d = index_of(PARAM_VALUE(IDX_DELAY[n]));
    i = index_of(PARAM_VALUE(IDX_FADE[n]));
    if (on && !ST.was_on[n] && d == 0u && i == 0u) {
        SETTER(IDX_DELAY[n], DEF_DELAY, UI_OBJ);
        SETTER(IDX_FADE[n], DEF_FADE, UI_OBJ);
        d = DEF_DELAY;
        i = DEF_FADE;
    }
    f = ticks(i);
    ST.delay[n] = ticks(d);
    ST.fade[n] = f;
    ST.inv[n] = f ? RECIP((float)f) : 0.0f;
    ST.on[n] = on;                      /* last: the tick reads it first */
    ST.was_on[n] = on;
}

/* The KB RESET LED: KB RESET's own state, inverted for FLASH_US every 0.7 s
 * while FADE IN is on. A bit in the LED bitmap; when FADE IN is off this
 * writes what the stock code shows. */
static void led(U16 n)
{
    LED(UI_OBJ, LED_ID[n], (KBR(n) ? 1u : 0u) ^ (ST.on[n] & ST.flash));
}

void fade_poll(void *obj)
{
    U32 now;

    ORIG(obj);
    init();
    hold(0);
    hold(1);
    settings(0);
    settings(1);
    now = NOW();
    if (now - ST.led_t >= (ST.flash ? FLASH_US : STEADY_US)) {
        ST.flash ^= 1u;
        ST.led_t = now;
    }
    led(0);
    led(1);
}
