/*
 * New programmable mod sources (MOD n EDIT > PGM SRC) for the Subsequent 37,
 * firmware 1.2.0. Stock has 13 (FILT EG ... KB TRACK, values 0-12); this adds
 *
 *   13  SHFTRG     loop of 2-32 random values; each step is replaced by a
 *                  new random value with probability 1/8 as it plays
 *   14  RND.WALK   each step moves a random amount, up to 1/4 of the full
 *                  range, from the last one (reflected at the ends)
 *
 * SHFTRG is modelled on Music Thing Modular's Turing Machine, a shift-
 * register random looping sequencer. Its length is a per-bus preset
 * parameter in reserved slots 33 (MOD 1) and 58 (MOD 2), set from the
 * SHFT LEN row of the MOD n EDIT menu (panel_edits.json). The menu sends
 * the option index 0-30 (lengths 2-32); MIDI NRPN 433 / 458 send 0-16383,
 * so values above 30 are scaled to the same 31 lengths. Shortening the loop
 * keeps the steps past the end, so lengthening it again brings them back.
 *
 * Timing. With the bus's SYNC on, both step when the bus's clock divider
 * (the LFO object's own, on the master clock's grid: fn_3e8bab, called at
 * 0x3EAB56 in the LFO tick before the sources are read) passes a division
 * boundary, so they land with the arp. pgm_div takes that call, passes its
 * result on, and records it in fired[bus]. With SYNC off they step once per
 * cycle of the bus's RATE on their own phase counter (below).
 *
 * KB RESET: the note-on code calls the LFO reset fn_3eab81 for a bus whose
 * KB RESET is on (0x3D9DE0 for MOD 1, 0x3D9DF2 for MOD 2, the only calls),
 * which re-anchors the bus's divider to the key press. pgm_kbr1/pgm_kbr2
 * take those calls into pgm_kbr, which sets reset[bus]. If one of these
 * sources is playing on a synced bus, it skips the stock reset so the
 * divider stays on the grid, and the loop restarts (SHFTRG from its first
 * step, RND.WALK with a step) at the next boundary. Otherwise it goes on
 * to the stock reset and the next tick restarts at once, as before.
 *
 * Free-running (SYNC off), the bus's RATE knob sets the step rate. With
 * SOURCE on F.EG/PGM the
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
 * values 1-12. The patch moves the table here with two more entries; each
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
#define MAGIC           0x50474D34UL                /* "PGM4": layout changed */
#define STEPS           32
#define IDX_LEN1        33u                         /* reserved preset parameters */
#define IDX_LEN2        58u
#define CASE_SHFTRG     13u
#define CASE_WALK       14u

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
#define STATE_ADDR 0x13E00UL                        /* 154 words; free RAM */
#endif

/* The buses' LFO objects (synth 0xC4C0 + 0x7EA / + 0x858); word 0x5E-0x5F
 * points to the bus's SYNC setting. Overridable for host tests. */
#ifndef SYNCED
#define SYNCED(obj, bus) \
    (*(volatile U16 *)(*(volatile U32 *)((volatile U16 *)(obj) + ((bus) ? 0x858u : 0x7EAu) + 0x5Eu)))
#endif
#ifndef DIV_BUS
#define DIV_BUS(lfo) ((U32)(lfo) == 0xCCAAUL ? 0u : (U32)(lfo) == 0xCD18UL ? 1u : 2u)
#endif
#ifndef DIVIDER
typedef U16 (*div_fn)(volatile void *);
#define DIVIDER(lfo) ((div_fn)0x3E8BABUL)(lfo)      /* 1 when a division boundary passed */
#endif
#ifndef STOCK_RESET
typedef void (*reset_fn)(volatile void *);
#define STOCK_RESET(lfo) ((reset_fn)0x3EAB81UL)(lfo)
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
    U16 reset[2];                                   /* set by pgm_kbr */
    struct bus_state bus[2];
    U16 fired[2];                                   /* divider passed a boundary */
    U16 active[2];                                  /* source ran within the last tick */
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
    ST.fired[0] = ST.fired[1] = 0;
    ST.active[0] = ST.active[1] = 0;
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
    ((volatile U16 *)obj)[OFS_BIPOLAR + bus] = 1u;
    gen = (volatile U16 *)obj + (bus ? OFS_GEN2 : OFS_GEN1);
    inc = *(volatile U32 *)(gen + GEN_INC);
    period = *(volatile U32 *)(gen + GEN_PERIOD);


    ST.active[bus] = 2;                             /* pgm_div counts it down */
    if (SYNCED(obj, bus)) {                         /* on the divider's grid */
        U16 fired = ST.fired[bus];
        ST.fired[bus] = 0;
        bs->phase = 0;
        if (!bs->primed) {
            bs->y = step(bs, which, bus);
        } else if (fired) {
            if (ST.reset[bus]) {                    /* KB RESET: restart on the beat */
                ST.reset[bus] = 0;
                bs->pos = 0xFFFFu;
            }
            step(bs, which, bus);
        }
    } else {
        ST.fired[bus] = 0;
        bs->phase += inc;
        if (ST.reset[bus]) {                        /* KB RESET on a new note */
            ST.reset[bus] = 0;
            if (bs->primed) {
                bs->phase = 0;
                bs->pos = 0xFFFFu;                  /* the step below plays step 0 */
                step(bs, which, bus);
            }
        }
        if (!bs->primed) {
            bs->phase = 0;
            bs->y = step(bs, which, bus);
        } else if (period != 0 && bs->phase >= period) {
            bs->phase -= period;
            if (bs->phase >= period)                /* period shrank a lot */
                bs->phase = 0;
            step(bs, which, bus);
        }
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

/* Replaces the LFO tick's call to its divider (0x3EAB56, XAR4 = LFO object):
 * same result, also noted for pgm_source. */
U16 pgm_div(volatile void *lfo)
{
    U16 due = DIVIDER(lfo);
    unsigned int bus = DIV_BUS(lfo);

    if (bus < 2u && ST.magic == MAGIC) {
        if (due)
            ST.fired[bus] = 1;
        if (ST.active[bus])
            ST.active[bus]--;
    }
    return due;
}

/* KB RESET on a note (pgm_kbr1/2, XAR4 = LFO object, AL = bus). */
void pgm_kbr(unsigned int bus, volatile void *lfo, void *obj)
{
    if (ST.magic != MAGIC)
        init();
    bus &= 1u;
    ST.reset[bus] = 1;
    if (ST.active[bus] && SYNCED(obj, bus))
        return;                                     /* keep the divider on the grid */
    STOCK_RESET(lfo);
}
