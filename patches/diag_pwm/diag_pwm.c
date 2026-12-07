/*
 * Diagnostic: identify the main processor's PWM outputs (firmware 1.2.0).
 *
 * Not a mod to keep installed. The C28x drives some LEDs and some control
 * voltages itself through its PWM hardware: fn_3e9052 writes each output's
 * level (0..1 times the output's scale, 1024) into a float table at RAM
 * 0x1500, entries 0-14, and the MOD 2 rate path writes a separate float at
 * 0x1520 (0..1). Which LED or circuit each entry reaches is not known.
 *
 * With KNOB SHIFT on (blinking), the GLIDE TIME knob selects one output:
 * fully counterclockwise is off (stock), then 16 equal zones select
 * entries 0-14 and the 0x1520 value. The selected output is overridden with
 * a blink code, so it identifies itself whether it is an LED or a CV:
 *
 *     (n + 1) short pulses, 0.15 s on and 0.15 s off, then a 1.2 s pause,
 *
 * where n is the entry (0-14); 16 pulses means 0x1520. Count the pulses
 * on whatever lights or sounds. With KNOB SHIFT off, GLIDE TIME is stock,
 * and the selection stays until KNOB SHIFT + GLIDE fully counterclockwise
 * or power-off.
 *
 * Hooks: the knob walker's GLIDE TIME setter call (0x3DB99C) and the LED
 * update tick's call to fn_3d9873 (0x3DA869), which runs after every other
 * per-tick output write, so the override wins.
 */

#ifndef U16
#define U16 unsigned int
#define U32 unsigned long
#endif

#define OFS_KNOB_SHIFT  0x35A5u
#define MAGIC           0x44494147UL                /* "DIAG" */
#define TICKS_ON        2000u                       /* 0.15 s at 13.33 kHz */
#define TICKS_PAUSE     16000u                      /* 1.2 s */
#define ZONES           17u                         /* off + 16 outputs */

#ifndef TABLE_ADDR
#define TABLE_ADDR 0x1500UL
#endif
#ifndef STATE_ADDR
#define STATE_ADDR 0x13F40UL
#endif

struct diag_state {
    U32 magic;
    U16 select;                                     /* 0 off, 1..16 */
    U16 pulse;                                      /* current pulse */
    U16 ticks;                                      /* ticks into the phase */
    U16 on;                                         /* output currently high */
};
#define ST (*(volatile struct diag_state *)STATE_ADDR)
#define TABLE ((volatile float *)TABLE_ADDR)

extern void fn_3daf8f(unsigned int index, unsigned int value, void *obj);
extern void fn_3d9873(void *obj);

void diag_knob(unsigned int index, unsigned int value, void *obj)
{
    unsigned int z;

    if (((volatile U16 *)obj)[OFS_KNOB_SHIFT] == 0u) {
        fn_3daf8f(index, value, obj);
        return;
    }
    if (value > 16383u)
        value = 16383u;
    z = (unsigned int)(((unsigned long)value * ZONES) >> 14);
    if (ST.magic != MAGIC || ST.select != z) {
        ST.select = z;
        ST.pulse = 0;
        ST.ticks = 0;
        ST.on = 1;
        ST.magic = MAGIC;
    }
}

void diag_tick(void *obj)
{
    unsigned int n, sel;
    float v;

    fn_3d9873(obj);
    if (ST.magic != MAGIC || ST.select == 0u)
        return;
    sel = ST.select - 1u;                           /* 0-14 table, 15 = 0x1520 */
    n = sel + 1u;                                   /* pulses per group */
    ST.ticks++;
    if (ST.pulse < n) {
        if (ST.ticks >= TICKS_ON) {
            ST.ticks = 0;
            if (ST.on) {
                ST.on = 0;
            } else {
                ST.on = 1;
                ST.pulse++;
            }
        }
        if (ST.pulse >= n)
            ST.on = 0;
    } else if (ST.ticks >= TICKS_PAUSE) {
        ST.ticks = 0;
        ST.pulse = 0;
        ST.on = 1;
    }
    if (sel < 15u) {
        v = ST.on ? 1024.0f : 0.0f;
        TABLE[sel] = v;
    } else {
        TABLE[16] = ST.on ? 1.0f : 0.0f;            /* 0x1520 */
    }
}
