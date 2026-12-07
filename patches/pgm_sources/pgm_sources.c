/*
 * New programmable mod sources (MOD n EDIT > PGM SRC) for the Subsequent 37,
 * firmware 1.2.0. Stock has 13 (FILT EG ... KB TRACK, values 0-12); this adds
 *
 *   13  SHFTRG 8   8-step loop of random values; each step is replaced
 *                  by a new random value with probability 1/8 as it plays
 *   14  SHFTRG16   the same with 16 steps
 *   15  RND.WALK   each step moves a random amount, up to 1/4 of the full
 *                  range, from the last one (reflected at the ends)
 *
 * The first two are modelled on Music Thing Modular's Turing Machine, a
 * shift-register random looping sequencer; hence the names.
 *
 * All three step once per cycle of that bus's LFO rate, so the bus's RATE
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
#define MAGIC           0x50474D53UL                /* "PGMS" */
#define STEPS           16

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
#define STATE_ADDR 0x13F80UL                        /* below lfo_slew's 0x13FF0 */
#endif

struct bus_state {
    float step[STEPS];
    float out;                                      /* current step value */
    float y;                                        /* after slew */
    U32 phase;
    U16 pos;
    U16 primed;
};
struct pgm_state {
    U32 magic;
    U32 seed;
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
    for (b = 0; b < 2; b++) {
        for (i = 0; i < STEPS; i++)
            ST.bus[b].step[i] = 0.0f;
        ST.bus[b].out = 0.0f;
        ST.bus[b].y = 0.0f;
        ST.bus[b].phase = 0;
        ST.bus[b].pos = 0;
        ST.bus[b].primed = 0;
    }
    ST.magic = MAGIC;
}

static float step(volatile struct bus_state *bs, unsigned int which)
{
    float v;
    unsigned int len;

    if (!bs->primed) {
        unsigned int i;
        for (i = 0; i < STEPS; i++)
            bs->step[i] = rnd();
        bs->primed = 1;
    }
    if (which == 15u) {
        v = bs->out + 0.25f * rnd();
        if (v > 1.0f)
            v = 2.0f - v;
        else if (v < -1.0f)
            v = -2.0f - v;
    } else {
        len = (which == 13u) ? 8u : 16u;
        bs->pos = (bs->pos + 1u) & (len - 1u);      /* len is 8 or 16 */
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
    ((volatile U16 *)obj)[OFS_BIPOLAR + bus] = 1u;
    gen = (volatile U16 *)obj + (bus ? OFS_GEN2 : OFS_GEN1);
    inc = *(volatile U32 *)(gen + GEN_INC);
    period = *(volatile U32 *)(gen + GEN_PERIOD);

    bs->phase += inc;
    if (!bs->primed) {
        bs->phase = 0;
        bs->y = step(bs, which);
    } else if (period != 0 && bs->phase >= period) {
        bs->phase -= period;
        if (bs->phase >= period)                    /* period shrank a lot */
            bs->phase = 0;
        step(bs, which);
    }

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
