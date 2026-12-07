/*
 * LFO slew for the Subsequent 37 (main C28x image, firmware 1.2.0).
 *
 * With KNOB SHIFT on (blinking), the MOD 1 / MOD 2 RATE knobs set a slew
 * amount for that bus's LFO instead of its rate; the rate keeps its value.
 * The slew is a one-pole lag on the LFO output whose time constant is a
 * fraction of the LFO period (0 up to 0.5), so the shape of the result is
 * the same at every rate. It applies to square, saw, ramp and S&H; the
 * triangle passes through. Slew is not stored in presets and starts at 0
 * (stock) after power-up.
 *
 * Two entry points:
 *
 *   lfo_slew_knob  replaces fn_3daf8f at the four RATE knob call sites in
 *                  the knob walker (AL = parameter index, AH = value,
 *                  XAR4 = the synth object 0xD080): rate (0x17, 0x30) when
 *                  SYNC is off, clock division (0x1B, 0x34) when it is on.
 *                  The division call passes a table value, so the raw knob
 *                  reading is taken from the object instead.
 *   lfo_slew_tick  replaces the call to the LFO generator fn_3e7e13 in the
 *                  LFO tick fn_3eab53 (XAR4 = generator = LFO object +0x24;
 *                  float result in R0H, which the caller stores at LFO
 *                  object +0x6C). The tick runs from the CPU timer 2
 *                  interrupt every 75 us (13.33 kHz), once per LFO.
 *
 * Generator fields used (16-bit word offsets): +2 shape code
 * (6 triangle, 5 square, 2 saw, 3 ramp, 9 S&H), +0x14 phase increment,
 * +0x18 period in phase units, +0x48 the previous output (LFO +0x6C).
 */

#define OFS_KNOB_SHIFT  0x35A5u
#define IDX_MOD1_RATE   0x17u
#define IDX_MOD1_SYNC   0x1Bu           /* clock division, sent when SYNC is on */
#define IDX_MOD2_SYNC   0x34u
#define OFS_MOD1_KNOB   0x30Au          /* raw RATE knob readings in the object */
#define OFS_MOD2_KNOB   0x392u
#define GEN_MOD1        0xCCCEUL        /* 0xC4C0 + 0x7EA + 0x24 */
#define CODE_TRIANGLE   6u
#define KNOB_OFF        256u            /* knob values below this: no slew */
#define SLEW_MAX        0.5f            /* time constant at full knob, in periods */
#define MAGIC           0x534C4557UL    /* "SLEW" */

/* C28x: int is 16 bits, long 32. Host tests override these. */
#ifndef U16
#define U16 unsigned int
#define U32 unsigned long
#endif
#ifndef IS_MOD1
#define IS_MOD1(gen) ((unsigned long)(gen) == GEN_MOD1)
#endif

/* State in L8 RAM above everything the stock image touches. RAM is not
 * cleared at reset, so the magic word marks it valid. Overridable for host
 * tests. */
#ifndef STATE_ADDR
#define STATE_ADDR 0x13FF0UL
#endif
struct slew_state {
    U32 magic;
    float s[2];                         /* time constant / period, per LFO */
};
#define STATE (*(volatile struct slew_state *)STATE_ADDR)

#ifndef RECIP
#define RECIP(d) recip(d)
static float recip(float d)
{
    float r = __einvf32(d);             /* 8-bit estimate, two Newton steps */
    r = r * (2.0f - d * r);
    return r * (2.0f - d * r);
}
#endif

extern void fn_3daf8f(unsigned int index, unsigned int value, void *obj);
extern float fn_3e7e13(void *gen);

void lfo_slew_knob(unsigned int index, unsigned int value, void *obj)
{
    float u;
    unsigned int lfo = (index == IDX_MOD1_RATE || index == IDX_MOD1_SYNC) ? 0u : 1u;

    if (((volatile U16 *)obj)[OFS_KNOB_SHIFT] == 0u) {
        fn_3daf8f(index, value, obj);
        return;
    }
    if (STATE.magic != MAGIC) {
        STATE.s[0] = 0.0f;
        STATE.s[1] = 0.0f;
        STATE.magic = MAGIC;
    }
    if (index == IDX_MOD1_SYNC || index == IDX_MOD2_SYNC)
        value = ((volatile U16 *)obj)[lfo ? OFS_MOD2_KNOB : OFS_MOD1_KNOB];
    /* Squared curve: fine control at the short end. */
    if (value < KNOB_OFF) {
        u = 0.0f;
    } else {
        if (value > 16383u)
            value = 16383u;
        u = (float)(value - KNOB_OFF) * (1.0f / (16383.0f - KNOB_OFF));
    }
    STATE.s[lfo] = SLEW_MAX * u * u;
}

float lfo_slew_tick(U16 *gen)
{
    float x = fn_3e7e13(gen), s, inc, d, y;

    if (STATE.magic != MAGIC || gen[2] == CODE_TRIANGLE)
        return x;
    s = STATE.s[IS_MOD1(gen) ? 0 : 1];
    if (s <= 0.0f)
        return x;
    /* One pole, a = 1 - exp(-1/tau) approximated by 1/(1 + tau), with
     * tau = s * period / increment ticks: a = inc / (inc + s * period). */
    inc = (float)*(U32 *)(gen + 0x14);
    d = inc + s * (float)*(U32 *)(gen + 0x18);
    if (d <= 0.0f)
        return x;
    y = *(float *)(gen + 0x48);
    return y + inc * RECIP(d) * (x - y);
}
