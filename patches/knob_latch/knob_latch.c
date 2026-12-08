/*
 * KNOB SHIFT latches for the Subsequent 37 (main C28x image, firmware 1.2.0).
 *
 * Replaces the knob walker's call to the parameter setter (fn_3daf8f) for
 * six knobs. With KNOB SHIFT off, the knob value passes through unchanged
 * (stock behavior). With KNOB SHIFT on (blinking), the knob's travel is
 * split into zones, each snapping to one stop:
 *
 *   OSC 1 / OSC 2 WAVE   triangle, sharktooth, saw, square, 1/3 and 1/6
 *                        pulse (the Minimoog's switch: 35% and 15%)
 *   OSC 2 FREQUENCY      semitones -7..+7
 *   MOD 1 / MOD 2 PITCH  0, ±1, 2, 3, 4, 5, 7, 12, 19, 24 semitones
 *   FILTER KB TRACK      off, 1:2, 1:1, 2:1
 *
 * MIDI, preset recall and modulation never pass through here, so they stay
 * continuous. Stop values: docs/wave-stops.md and docs/notes.md.
 *
 * Zones are equal (OSC 2 FREQUENCY, PITCH AMT) or nearest-stop (WAVE,
 * KB TRACK): with NEAREST set, each zone's edges are the midpoints between
 * neighbouring stops, so the knob lands where the stock knob would.
 *
 * Calling convention matches fn_3daf8f: AL = parameter index,
 * AH = knob value (0..16383), XAR4 = the synth object (0xD080).
 */

#define OFS_KNOB_SHIFT  0x35A5u          /* object field, nonzero = shift on */

/* Current (stored) value of parameter i: word 4-5 of its 10-word entry in the
 * parameter table at 0x11440 is a pointer to it. Overridable for host tests. */
#ifndef PARAM_CUR
#define PARAM_CUR(i) \
    (*(volatile unsigned int *)(*(const unsigned long *)(0x11440UL + 10UL * (i) + 4UL)))
#endif

extern void fn_3daf8f(unsigned int index, unsigned int value, void *obj);

#define NEAREST 0x8000u

/*
 * Latch table, packed to save flash: for each group,
 *   count of parameter indices, the indices, number of stops,
 *   hysteresis (| NEAREST for nearest-stop zones), the stops in knob order.
 * A zero count ends the table.
 */
static const unsigned int latches[] = {
    1, 80, 6, NEAREST | 256,                         /* OSC 1 WAVE (measured) */
        384, 2048, 6240, 11368, 13184, 14976,
    1, 84, 6, NEAREST | 256,                         /* OSC 2 WAVE (measured) */
        384, 2016, 6112, 11248, 13056, 14848,
    1, 87, 15, 160,                                  /* OSC 2 FREQUENCY, -7..+7 */
        0, 819, 1725, 2731, 3855, 5120, 6554, 8192,
        9830, 11264, 12528, 13653, 14659, 15564, 16383,
    2, 45, 70, 19, 160,                              /* MOD 1, MOD 2 PITCH AMT */
        1890, 2470, 3641, 4934, 5632, 6036, 6485, 6987, 7552, 8192,
        8832, 9397, 9898, 10348, 10752, 11450, 12743, 13914, 14493,
    1, 104, 4, NEAREST | 384,                         /* FILTER KB TRACK */
        0, 4096, 8192, 16383,
    0
};

/* Lower edge of zone z of n: the midpoint between stops z-1 and z for
 * nearest-stop zones, else z * 16384 / n rounded down. Edge n is 16384. */
static unsigned int zone_edge(const unsigned int *stops, unsigned int z,
                              unsigned int n, unsigned int nearest)
{
    if (nearest && z > 0u && z < n)
        return (stops[z - 1u] + stops[z]) >> 1;
    return (unsigned int)(((unsigned long)z << 14) / n);
}

void knob_latch(unsigned int index, unsigned int value, void *obj)
{
    const unsigned int *p = latches, *stops = 0;
    unsigned int k, i, n = 0, hyst = 0, nearest, cur, z, cz, lo, hi;

    if (((volatile unsigned int *)obj)[OFS_KNOB_SHIFT] != 0u) {
        while ((k = *p++) != 0u) {
            unsigned int hit = 0u;
            for (i = 0; i < k; i++)
                if (p[i] == index)
                    hit = 1u;
            p += k;
            n = *p++;
            hyst = *p++;
            if (hit) {
                stops = p;
                break;
            }
            p += n;
        }
    }
    if (stops == 0) {
        fn_3daf8f(index, value, obj);
        return;
    }

    cur = PARAM_CUR(index);
    if (value > 16383u)
        value = 16383u;
    nearest = hyst & NEAREST;
    hyst &= ~NEAREST;
    if (nearest) {
        z = 0u;
        while (z + 1u < n && value >= zone_edge(stops, z + 1u, n, 1u))
            z++;
    } else {
        z = (unsigned int)(((unsigned long)value * n) >> 14);
    }

    /* Hysteresis: if the current value is one of these stops, stay on it
     * until the knob is hyst past that zone's edges. */
    for (cz = 0; cz < n; cz++)
        if (stops[cz] == cur)
            break;
    if (cz < n && z != cz) {
        lo = zone_edge(stops, cz, n, nearest);
        hi = zone_edge(stops, cz + 1u, n, nearest) + hyst;
        lo = (lo > hyst) ? lo - hyst : 0u;
        if (value >= lo && value < hi)
            z = cz;
    }

    /* Only send changes, so MIDI out and the display see one event per step. */
    if (stops[z] != cur)
        fn_3daf8f(index, stops[z], obj);
}
