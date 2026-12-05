/*
 * WAVE latch for the Subsequent 37 (main C28x image, firmware 1.2.0).
 *
 * Replaces the knob walker's call to the parameter setter (fn_3daf8f) for
 * the OSC 1 and OSC 2 WAVE knobs. With KNOB SHIFT off, it passes the knob
 * value through unchanged (stock behavior). With KNOB SHIFT on (blinking),
 * the knob's travel is split into six equal zones, each snapping to a
 * measured stop: triangle, saw, square, 1/4 pulse, 1/8 pulse, narrowest.
 * MIDI, preset recall and modulation never pass through here, so they stay
 * continuous.
 *
 * Calling convention matches fn_3daf8f: AL = parameter index,
 * AH = knob value (0..16383), XAR4 = the synth object (0xD080).
 */

#define IDX_OSC1_WAVE   80u
#define OFS_KNOB_SHIFT  0x35A5u          /* object field, nonzero = shift on */
/* Current (stored) WAVE values, raw 0..16383. Overridable for host tests. */
#ifndef CUR_OSC1_WAVE
#define CUR_OSC1_WAVE   (*(volatile unsigned int *)0xCAECu)
#define CUR_OSC2_WAVE   (*(volatile unsigned int *)0xCAF0u)
#endif
#define NSTOPS          6u
#define HYST            256u             /* about 1.6% of knob travel */

/* Stock parameter setter in the 1.2.0 image (address given at link time). */
extern void fn_3daf8f(unsigned int index, unsigned int value, void *obj);

/* Measured stops, docs/wave-stops.md */
static const unsigned int stops1[NSTOPS] = {384, 6240, 11368, 14080, 15450, 16383};
static const unsigned int stops2[NSTOPS] = {384, 6112, 11248, 13952, 15320, 16383};

/* Lower edge of zone z: z * 16384 / 6, rounded down. */
static unsigned int zone_edge(unsigned int z)
{
    return (unsigned int)(((unsigned long)z << 14) / NSTOPS);
}

void wave_latch(unsigned int index, unsigned int value, void *obj)
{
    const unsigned int *stops;
    unsigned int cur, z, cz, lo, hi;

    if (((volatile unsigned int *)obj)[OFS_KNOB_SHIFT] == 0u) {
        fn_3daf8f(index, value, obj);
        return;
    }

    if (index == IDX_OSC1_WAVE) {
        stops = stops1;
        cur = CUR_OSC1_WAVE;
    } else {
        stops = stops2;
        cur = CUR_OSC2_WAVE;
    }

    if (value > 16383u)
        value = 16383u;
    z = (unsigned int)(((unsigned long)value * NSTOPS) >> 14);

    /* Hysteresis: if the current value is one of our stops, stay on it
     * until the knob is HYST past that zone's edges. */
    for (cz = 0; cz < NSTOPS; cz++)
        if (stops[cz] == cur)
            break;
    if (cz < NSTOPS && z != cz) {
        lo = zone_edge(cz);
        hi = zone_edge(cz + 1u);
        lo = (lo > HYST) ? lo - HYST : 0u;
        hi = hi + HYST;
        if (value >= lo && value < hi)
            z = cz;
    }

    /* Only send changes, so MIDI out and the display see one event per step. */
    if (stops[z] != cur)
        fn_3daf8f(index, stops[z], obj);
}
