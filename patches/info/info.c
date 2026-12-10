/*
 * info: values for the INFO page (main processor side).
 *
 * Two hooks:
 *
 * 1. The MIDI clock tick: the call at 0x3E6B3E, fn_3e8a36(0xA00C, now),
 *    which updates the master clock from each incoming 0xF8. After the
 *    stock update, info_midi_tick() keeps a steady tempo for display: every
 *    16th note a least-squares fit of tick time against tick number over the
 *    last 2 s; a half beat more than 2% off the shown value twice running
 *    drops the older ticks, so a real change is followed at once. The stock
 *    estimate averages each tick interval only half-and-half with the last,
 *    timestamped when the main loop gets to the tick, and wobbles about +-1%.
 *
 * 2. The main loop's call to the arp tick (fn_3dfd53 at 0x3EB24D, with the
 *    arp object). About four times a second info_tick() pushes to the panel
 *    (one frame at a time, never waiting; see below):
 *      0xF0  TEMPO, BPM as a float: the steady value while the synth follows
 *            MIDI clock (fn_3e6b98) and ticks are arriving, else
 *            60,000,000 / the master quarter-note period (*(U32 *)0xA00C).
 *            Capped at 999.9 (the row is "%5.1f": at most 7 characters).
 *      0xF1  CLOCK source, an option index: 0 INT, 1 MIDI (following).
 *      0xF2  ARP DIV, an option index 0-20 into the 21 clock divisions
 *            (ticks table 0x3EF87B; names at panel 0x98BC): the arp clock
 *            follower's division, arp +0x24 +0xC, set by fn_3e8b42 from
 *            CLOCK DIV on the internal clock and from RATE when synced.
 *      0xF3  LFO 1 rate in Hz (float), 0xF4 LFO 2: from the generator when
 *            free-running, from the steady tempo and the division when
 *            synced (lfo_hz).
 *            Capped at 999.999 ("%7.3f").
 *
 * Time comes from the stock timebase fn_3eaa37(0xA040): CPU timer 1 counted
 * in microseconds. Division uses the stock float divide fn_3ecf84 (R0H/R1H).
 * Built for the host too (tests/test_info.py), with HOST defined.
 */

typedef unsigned int U16;
typedef unsigned long U32;

#define NR          256u                   /* tick times kept: 2 s at 280 BPM is 224 */
#define PPQ         24u
#define WIN_US      2000000UL              /* fit over the ticks of the last 2 s ... */
#define MIN_FIT     24u                    /* ... but at least a beat's worth */
#define EVERY       6u                     /* refit every 6 ticks (a 16th note) */
#define SHORT       12u                    /* change test: the last half beat */
#define GAP_US      3000000UL              /* longer silence: clock stopped */
#define HYST        0.7f                   /* tenths of a BPM */
#define CHANGE      0.02f                  /* half beat this far off, twice: changed */

struct tempo_state {
    U32 magic;
    U32 last;                              /* time of the latest tick */
    U16 n;                                 /* ticks in the ring (<= NR) */
    U16 head;                              /* next slot to write */
    U16 count;                             /* ticks since the last fit */
    U16 odd;                               /* last change test failed */
    U32 shown;                             /* steady BPM x 10, 0 = none */
    float est;                             /* latest fit, tenths */
    U32 ring[NR];                          /* tick times */
};
#define TEMPO_MAGIC 0x54454D53UL           /* "TEMS" */

#ifdef HOST
#define FDIV(a, b)  ((a) / (b))
#else
typedef float (*fdiv_fn)(float, float);
#define FDIV(a, b)  ((fdiv_fn)0x3ECF84UL)((a), (b))
#endif

#define BACK(s, k)  (((s)->head + NR - 1u - (k)) & (NR - 1u))   /* slot k ticks back */

/*
 * Least-squares slope of tick time against tick number over the newest m
 * ticks, in microseconds per tick. Times are taken relative to the newest
 * tick and the fit is centred, so single-precision floats keep well under
 * a microsecond of rounding.
 */
static float slope(volatile struct tempo_state *s, U16 m)
{
    U16 k, i;
    U32 t0 = s->ring[BACK(s, 0)];
    float xm = 0.5f * (float)(m - 1), ym = 0, sxy = 0, sxx = 0, x, y;

    for (k = 0, i = BACK(s, 0); k < m; k++, i = (i - 1u) & (NR - 1u))
        ym += (float)(t0 - s->ring[i]);
    ym = FDIV(ym, (float)m);
    for (k = 0, i = BACK(s, 0); k < m; k++, i = (i - 1u) & (NR - 1u)) {
        x = (float)k - xm;
        y = (float)(t0 - s->ring[i]) - ym;
        sxy += x * y;
        sxx += x * x;
    }
    return FDIV(sxy, sxx);
}

/*
 * One MIDI clock tick at time t (microseconds). Every 16th note: fit the
 * ticks of the last 2 s (at least 24) for the tempo, and test the last half
 * beat against the shown value; two failures in a row (more than 2% off,
 * far beyond timing jitter) mean the tempo changed, and the older ticks are
 * dropped so the fit follows at once.
 */
void tempo_tick(volatile struct tempo_state *s, U32 t)
{
    U16 m;
    float est, d, half;

    if (s->magic != TEMPO_MAGIC || t - s->last > GAP_US) {
        s->magic = TEMPO_MAGIC;
        s->n = 0;
        s->head = 0;
        s->count = 0;
        s->odd = 0;
        s->shown = 0;
    }
    s->last = t;
    s->ring[s->head] = t;
    s->head = s->head + 1u >= NR ? 0 : s->head + 1u;
    if (s->n < NR)
        s->n++;
    if (++s->count < EVERY || s->n < 3)
        return;
    s->count = 0;

    if (s->shown && s->n > SHORT) {
        half = FDIV(25000000.0f * SHORT, (float)(t - s->ring[BACK(s, SHORT)]));
        d = half - (float)s->shown;
        if (d < 0)
            d = -d;
        if (d > CHANGE * (float)s->shown) {
            if (s->odd) {                 /* changed: keep only the last half beat */
                s->n = SHORT + 1;
                s->shown = 0;
                s->odd = 0;
            } else {
                s->odd = 1;
            }
        } else {
            s->odd = 0;
        }
    }

    for (m = 2; m < s->n && (m < MIN_FIT || t - s->ring[BACK(s, m)] <= WIN_US); m++)
        ;
    est = FDIV(25000000.0f, slope(s, m));
    s->est = est;
    d = est - (float)s->shown;
    if (s->shown == 0 || d > HYST || d < -HYST)
        s->shown = (U32)(est + 0.5f);
}

/* Steady BPM x 10 at time now, or 0 when MIDI clock is not arriving. */
U32 tempo_steady(volatile struct tempo_state *s, U32 now)
{
    if (s->magic != TEMPO_MAGIC || now - s->last > GAP_US)
        return 0;
    return s->shown;
}

#ifndef HOST

typedef void (*tick_fn)(void *);
typedef void (*mtick_fn)(void *, U32);
typedef U32 (*now_fn)(void *);
typedef void (*fsend_fn)(void *, float, U16, U16);
typedef void (*isend_fn)(void *, U32, U16, U16);
typedef U16 (*pred_fn)(void);

#define LINK            ((void *)0x11C40UL)
#define ARP_TICK(a)     ((tick_fn)0x3DFD53UL)(a)
#define MIDI_TICK(m, t) ((mtick_fn)0x3E8A36UL)((m), (t))
#define NOW()           ((now_fn)0x3EAA37UL)((void *)0xA040UL)
/* fn_3e4efb: float value frame (kind 0x80); XAR4 link, R0H value, AL
 * namespace flag, AH id. fn_3e4ec7: int frame (0x81); XAR4, ACC, AR5, stack. */
#define SENDF(id, v)    ((fsend_fn)0x3E4EFBUL)(LINK, (v), 0, (id))
#define SENDI(id, v)    ((isend_fn)0x3E4EC7UL)(LINK, (v), 0, (id))
#define MASTER_US       (*(volatile U32 *)0xA00CUL)
#define MASTER_RUNNING  (*(volatile U16 *)(0xA00CUL + 7u) != 0)
/* 1 while the synth follows MIDI clock: the test fn_3e8a36 makes before it
 * writes the master period (flag via *(0x1146C), then a D080 parameter).
 * Clock can keep arriving while the synth runs on its own tempo (the
 * Octatrack sends clock while stopped), so arrival alone is not enough. */
#define FOLLOWING()     (((pred_fn)0x3E6B98UL)() != 0)

#define INTERVAL_US  250000UL
#define NIDS         5u
#define LFO1         ((volatile U16 *)0xCCAAUL)   /* synth 0xC4C0 +0x7EA */
#define LFO2         ((volatile U16 *)0xCD18UL)   /* synth +0x858 */
#define TICK_HZ      13333.333f                   /* control tick, 75 us */

/*
 * The stock send routine waits in a loop while the link's TX ring is full,
 * and the ring only drains when the panel clocks the link. So send one
 * frame at a time, and only when the ring is empty.
 * TX ring at link +0x24A: +2 size, +3 read index, +4 write index.
 */
#define RING        ((volatile U16 *)(0x11C40UL + 0x24AUL))
#define RING_EMPTY  (RING[3] == RING[4])

struct info_state { U32 magic; U32 last; U16 next; U16 pad; };
#define ST     ((volatile struct info_state *)0x13F80UL)
#define MAGIC  0x494E464FUL               /* "INFO" */
#define TEMPO  ((volatile struct tempo_state *)0x13400UL)   /* 0x20C words */

void info_midi_tick(void *master, U32 t)
{
    MIDI_TICK(master, t);
    tempo_tick(TEMPO, t);
}

static float bpm(U32 now)
{
    U32 v = FOLLOWING() ? tempo_steady(TEMPO, now) : 0;
    U32 us;
    float b;

    if (v)
        b = 0.1f * (float)v;
    else {
        us = MASTER_US;
        b = us ? FDIV(60000000.0f, (float)us) : 0.0f;
    }
    return b > 999.9f ? 999.9f : b;
}

/*
 * LFO rate in Hz. Free-running: the generator (LFO +0x24) advances its phase
 * by the U32 at +0x14 each 75 us tick and wraps at the U32 at +0x18 (16-bit
 * word offsets; +0x16 is the phase), so Hz = 13,333.33 x inc / period
 * (confirmed: 0.103 to 103.6 Hz, x10 on HI range). Synced (the flag behind
 * the LFO's +0x5E pointer, which fn_3eab53 checks before using the clock
 * follower): fn_3e7db6 writes the follower's period into the generator's
 * +0x18 without touching the increment, so that formula no longer applies.
 * The follower's period (LFO +0x10, us) tracks the stock tempo estimate and
 * wobbles with MIDI clock (seen on hardware), so use the steady tempo and
 * the effective ticks per cycle (follower +0x12, after the range adjustment
 * in fn_3eab3e: HI halves them): Hz = BPM x 24 / (60 x ticks).
 * Followers only step while the master clock runs (word +7 of 0xA00C,
 * checked first in fn_3e8bab; set by MIDI Start or a running arp): when it
 * is clear, a synced LFO keeps the generator period it had, and RATE
 * changes the division but not the sound (seen on hardware after the synth
 * rebooted under a running Octatrack). Then the generator formula is the
 * rate actually playing: a phase accumulator runs at tick rate x increment
 * / period whatever units its period is in.
 */
static float lfo_hz(volatile U16 *lfo, float bpm)
{
    volatile U32 *g = (volatile U32 *)(lfo + 0x24 + 0x14);
    volatile U16 *sync = *(U16 * volatile *)(lfo + 0x5E);
    U32 inc, period;
    U16 ticks;
    float hz;

    if (sync && *sync && MASTER_RUNNING) {
        ticks = lfo[0x12];
        hz = ticks ? FDIV(0.4f * bpm, (float)ticks) : 0.0f;
    } else {
        inc = g[0];
        period = g[2];
        hz = period ? FDIV(TICK_HZ * (float)inc, (float)period) : 0.0f;
    }
    return hz > 999.999f ? 999.999f : hz;
}

void info_tick(void *arp)
{
    volatile U16 *a = (volatile U16 *)arp;
    U32 now;
    U16 k, div;

    ARP_TICK(arp);
    now = NOW();
    if (ST->magic != MAGIC) {
        ST->magic = MAGIC;
        ST->last = now;
        ST->next = NIDS;
        return;
    }
    if (now - ST->last >= INTERVAL_US) {
        ST->last = now;
        ST->next = 0;
    }
    k = ST->next;
    if (k >= NIDS || !RING_EMPTY)
        return;
    ST->next = k + 1;
    if (k == 0)
        SENDF(0xF0, bpm(now));
    else if (k == 1)
        SENDI(0xF1, FOLLOWING() ? 1 : 0);
    else if (k == 2) {
        div = a[0x24 + 0xC];
        SENDI(0xF2, div > 20 ? 20 : div);
    } else
        SENDF(k == 3 ? 0xF3 : 0xF4, lfo_hz(k == 3 ? LFO1 : LFO2, bpm(now)));
}

#endif
