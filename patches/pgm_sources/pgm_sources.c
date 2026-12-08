/*
 * New programmable mod sources (MOD n EDIT > PGM SRC) for the Subsequent 37,
 * firmware 1.2.0. Stock has 13 (FILT EG ... KB TRACK, values 0-12); this adds
 *
 *   13  SHFTRG     loop of 2-32 random values; each step is replaced by a
 *                  new random value with probability 1/8 as it plays
 *   14  RND.WALK   each step moves a random amount, up to 1/4 of the full
 *                  range, from the last one (reflected at the ends)
 *   15  PING       a vactrol-style strike on every note: a ~1 ms rise by the
 *                  note's velocity toward 1, added to what is left of the
 *                  last strike, then a hyperbolic fall dg/dt = -k g^2 (fast,
 *                  then a long tail; harder strikes ring longer). One cycle
 *                  of the bus's RATE is the time from 1 down to 0.1, so RATE
 *                  sets the decay (and SYNC ties it to tempo). Output 0..1.
 *                  With FILTER AMT and MOD AMT -> VCA LEVEL on the same bus
 *                  it acts as a low-pass gate.
 *
 * SHFTRG is modelled on Music Thing Modular's Turing Machine, a shift-
 * register random looping sequencer. Its length is a per-bus preset
 * parameter in reserved slots 33 (MOD 1) and 58 (MOD 2), set from the
 * SHFT LEN row of the MOD n EDIT menu (panel_edits.json). The menu sends
 * the option index 0-30 (lengths 2-32); MIDI NRPN 433 / 458 send 0-16383,
 * so values above 30 are scaled to the same 31 lengths. Shortening the loop
 * keeps the steps past the end, so lengthening it again brings them back.
 *
 * KB RESET: the note-on code calls the LFO reset fn_3eab81 for a bus whose
 * KB RESET is on (0x3D9DE0 for MOD 1, 0x3D9DF2 for MOD 2, the only calls).
 * pgm_kbr1/pgm_kbr2 take those calls, set reset[bus] and go on to the
 * stock reset; the next tick restarts the bus's step clock and takes a step
 * at once, SHFTRG from the start of its loop.
 *
 * Both step once per cycle of that bus's LFO rate, so the bus's RATE
 * knob sets the step rate and SYNC clocks it. With SOURCE on F.EG/PGM the
 * firmware parks the bus's LFO generator (shape code 0: its phase stops
 * wrapping; fn_3d91b4 / fn_3d8ec0), so these sources keep their own phase,
 * advanced by the generator's increment (+0x14) and wrapped at its period
 * (+0x18), both of which still follow RATE and SYNC. They do not follow KB
 * RESET: the firmware also rewrites the generator's phase when the rate
 * changes, so its phase cannot tell a key reset from a knob turn (an
 * earlier build tried, and every RATE change stepped the sequence).
 *
 * Output is -1..+1, like the stock NOIS.LFO PGM source. If lfo_slew is
 * installed, its slew setting for the bus (KNOB SHIFT + RATE) applies here
 * too, as the same one-pole lag with the time constant a fraction of the
 * step period; it is read from lfo_slew's RAM block, so the two patches
 * share that layout.
 *
 * MOD LED: the bus's "bipolar" flag (synth +0x546 / +0x547), which
 * fn_3d8e81 sets only for SINE and NOISE among the PGM sources, makes the
 * LED show (x+1)/2 instead of x. These sources set it on every call so the
 * LED covers the whole range. The flag affects only the LED (fn_3da3fc);
 * the modulation uses the value as is.
 *
 * Wiring: the source switch fn_3da088 jumps through a 12-entry table for
 * values 1-12. The patch moves the table here with three more entries; each
 * new entry is a stub (pgm_sources_stubs.asm) that loads the bus number and
 * the case and branches to pgm_source(), whose float result returns straight
 * to fn_3da088's caller, as the stock cases do.
 */

#ifndef U16
#define U16 unsigned int
#define U32 unsigned long
#define S32 long
#endif

#define OFS_GEN1        (0x7EAu + 0x24u)            /* LFO generators */
#define OFS_GEN2        (0x858u + 0x24u)
#define OFS_BIPOLAR     0x546u                      /* + bus: LED shows (x+1)/2 when set */
#define GEN_INC         0x14u
#define GEN_PHASE       0x16u
#define GEN_PERIOD      0x18u
#define MAGIC           0x50474D32UL                /* "PGM2" */
#define STEPS           32
#define IDX_LEN1        33u                         /* reserved preset parameters */
#define IDX_LEN2        58u
#define CASE_SHFTRG     13u
#define CASE_WALK       14u
#define CASE_PING       15u
#define OFS_VELOCITY    0xA6Eu                      /* synth: last note's velocity, 0..1 float */
#define PING_ATTACK     0.072f                      /* 1 - exp(-1/(1 ms * 13.33 kHz)) */
#define PING_K          9.0f                        /* 1 -> 0.1 in one period: 1/0.1 - 1 */

/* Current value of parameter idx: word 4-5 of its 10-word entry in the
 * parameter table at 0x11440 points to it. Overridable for host tests. */
#ifndef PARAM_VALUE
#define PARAM_VALUE(idx) \
    (*(volatile U16 *)(*(volatile U32 *)(0x11440UL + 10UL * (idx) + 4UL)))
#endif

#ifndef SLEW_ADDR
#define SLEW_ADDR 0x13FF0UL                         /* lfo_slew's state */
#endif
#define SLEW_MAGIC      0x534C4557UL
struct slew_state {
    U32 magic;
    float s[2];
};
#define SLEW (*(volatile struct slew_state *)SLEW_ADDR)

#ifndef RECIP
#define RECIP(d) recip(d)
static float recip(float d)
{
    float r = __einvf32(d);
    r = r * (2.0f - d * r);
    return r * (2.0f - d * r);
}
#endif

#ifndef STATE_ADDR
#define STATE_ADDR 0x13E00UL                        /* 166 words; free RAM */
#endif

struct bus_state {
    float step[STEPS];
    float out;                                      /* current step value */
    float y;                                        /* after slew */
    U32 phase;
    U16 pos;
    U16 primed;
    float ping_target;                              /* PING: level the rise heads for */
    U16 ping_rise;                                  /* PING: rising */
};
struct pgm_state {
    U32 magic;
    U32 seed;
    U16 reset[2];                                   /* set by pgm_kbr1/2 (stubs.asm) */
    U16 ping[2];                                    /* set by pgm_note (stubs.asm) */
    struct bus_state bus[2];
};
#define ST (*(volatile struct pgm_state *)STATE_ADDR)

/* Own LCG (Numerical Recipes constants), so the firmware's generator and its
 * NOISE LFO and VARIANCE sequences are untouched. Returns -1..+1. */
static float rnd(void)
{
    U32 s = ST.seed * 1664525UL + 1013904223UL;
    ST.seed = s;
    return (float)(S32)s * (1.0f / 2147483648.0f);
}

static void init(void)
{
    unsigned b, i;
    ST.seed = 0x1D872B41UL;
    ST.reset[0] = 0;
    ST.reset[1] = 0;
    ST.ping[0] = 0;
    ST.ping[1] = 0;
    for (b = 0; b < 2; b++) {
        for (i = 0; i < STEPS; i++)
            ST.bus[b].step[i] = 0.0f;
        ST.bus[b].out = 0.0f;
        ST.bus[b].y = 0.0f;
        ST.bus[b].phase = 0;
        ST.bus[b].pos = 0;
        ST.bus[b].primed = 0;
        ST.bus[b].ping_target = 0.0f;
        ST.bus[b].ping_rise = 0;
    }
    ST.magic = MAGIC;
}

/* Loop length 2-32 from the bus's parameter (menu index or 14-bit MIDI). */
static unsigned int length(unsigned int bus)
{
    unsigned int v = PARAM_VALUE(bus ? IDX_LEN2 : IDX_LEN1);
    if (v > 30u)
        v = (unsigned int)(((U32)(v > 16383u ? 16383u : v) * 31UL) >> 14);
    return v + 2u;
}

static float step(volatile struct bus_state *bs, unsigned int which, unsigned int bus)
{
    float v;
    unsigned int len;

    if (!bs->primed) {
        unsigned int i;
        for (i = 0; i < STEPS; i++)
            bs->step[i] = rnd();
        bs->primed = 1;
    }
    if (which == CASE_WALK) {
        v = bs->out + 0.25f * rnd();
        if (v > 1.0f)
            v = 2.0f - v;
        else if (v < -1.0f)
            v = -2.0f - v;
    } else {
        len = length(bus);
        if (++bs->pos >= len)
            bs->pos = 0;
        if (rnd() < -0.75f)                         /* probability 1/8 */
            bs->step[bs->pos] = rnd();
        v = bs->step[bs->pos];
    }
    bs->out = v;
    return v;
}

float pgm_source(unsigned int bus, unsigned int which, void *obj)
{
    volatile struct bus_state *bs;
    volatile U16 *gen;
    U32 inc, period;
    float s, d;

    if (ST.magic != MAGIC)
        init();
    bus &= 1u;
    bs = &ST.bus[bus];
    ((volatile U16 *)obj)[OFS_BIPOLAR + bus] = (which == CASE_PING) ? 0u : 1u;
    gen = (volatile U16 *)obj + (bus ? OFS_GEN2 : OFS_GEN1);
    inc = *(volatile U32 *)(gen + GEN_INC);
    period = *(volatile U32 *)(gen + GEN_PERIOD);

    if (which == CASE_PING) {
        float g = bs->out;
        if (ST.ping[bus]) {                         /* a note: strike */
            float v = *(volatile float *)((volatile U16 *)obj + OFS_VELOCITY);
            ST.ping[bus] = 0;
            if (v < 0.05f) v = 0.05f;
            if (v > 1.0f) v = 1.0f;
            bs->ping_target = g + v * (1.0f - g);
            bs->ping_rise = 1;
        }
        if (bs->ping_rise) {
            g += PING_ATTACK * (bs->ping_target - g);
            if (g >= bs->ping_target - 0.002f) {
                g = bs->ping_target;
                bs->ping_rise = 0;
            }
        } else if (period != 0) {
            g -= PING_K * (float)inc * RECIP((float)period) * g * g;
            if (g < 0.0f)
                g = 0.0f;
        }
        bs->out = g;
        bs->primed = 0;                             /* other sources restart cleanly */
        goto slew;
    }

    bs->phase += inc;
    if (ST.reset[bus]) {                            /* KB RESET on a new note */
        ST.reset[bus] = 0;
        if (bs->primed) {
            bs->phase = 0;
            bs->pos = 0xFFFFu;                      /* the step below plays step 0 */
            step(bs, which, bus);
        }
    }
    if (!bs->primed) {
        bs->phase = 0;
        bs->y = step(bs, which, bus);
    } else if (period != 0 && bs->phase >= period) {
        bs->phase -= period;
        if (bs->phase >= period)                    /* period shrank a lot */
            bs->phase = 0;
        step(bs, which, bus);
    }

slew:
    s = (SLEW.magic == SLEW_MAGIC) ? SLEW.s[bus] : 0.0f;
    if (s <= 0.0f || period == 0) {
        bs->y = bs->out;
    } else {
        d = (float)inc + s * (float)period;
        if (d > 0.0f)
            bs->y += (float)inc * RECIP(d) * (bs->out - bs->y);
    }
    return bs->y;
}
