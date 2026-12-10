/*
 * probe: test readout for the panel display (main processor side).
 *
 * Two hooks:
 *
 * 1. The MIDI clock tick: the call at 0x3E6B3E, fn_3e8a36(0xA00C, now),
 *    which updates the master clock from each incoming 0xF8. After the
 *    stock update, probe_midi_tick() stamps the time of every 24th tick (one
 *    per beat) into a ring of NB beats, and on each beat computes
 *    BPM x 10 = 600,000,000 x k / (time spanned by the last k beats), with k
 *    the fewest beats spanning SPAN_US (all of them until then). The stock
 *    estimate averages each tick interval only half-and-half with the last,
 *    and the tick is timestamped when the main loop gets to it, so it
 *    wobbles about +-1% (59.4-60.6 at 60 BPM, measured): roughly +-0.4 ms
 *    per timestamp. Over at least 4 s that error stays under 0.06 BPM even
 *    at 280 BPM. The shown value moves only when the estimate is more than
 *    0.7 tenths away from it, so it cannot flicker between neighbours.
 *    A silence longer than 3 s empties the ring.
 *
 * 2. The main loop's call to the arp tick (fn_3dfd53 at 0x3EB24D, with the
 *    arp object). About four times a second probe_tick() pushes to the panel
 *    (one frame at a time, never waiting; see below):
 *      0xF0  raw BPM x 10 from the master clock period, 600,000,000 /
 *            *(U32 *)0xA00C (quarter note in microseconds; exact on the
 *            internal clock, jittery when following MIDI clock)
 *      0xF1  steady BPM x 10: the beat-window value while the synth follows
 *            MIDI clock and it is arriving (none missing for 3 s), else raw.
 *            (A device may keep sending clock while stopped, so arrival
 *            alone does not mean the synth is following it.)
 *
 * Time comes from the stock timebase fn_3eaa37(0xA040): CPU timer 1 counted
 * in microseconds. Division uses the stock float divide fn_3ecf84 (R0H/R1H).
 * Built for the host too (tests/test_probe.py), with HOST defined.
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
typedef void (*send_fn)(void *, U32, U16, U16);

#define ARP_TICK(a)     ((tick_fn)0x3DFD53UL)(a)
#define MIDI_TICK(m, t) ((mtick_fn)0x3E8A36UL)((m), (t))
#define NOW()           ((now_fn)0x3EAA37UL)((void *)0xA040UL)
#define SEND(id, v)     ((send_fn)0x3E4EC7UL)((void *)0x11C40UL, (v), 0, (id))
#define MASTER_US       (*(volatile U32 *)0xA00CUL)
typedef U16 (*pred_fn)(void);
/* 1 while the synth follows MIDI clock: the test fn_3e8a36 makes before it
 * writes the master period (flag via *(0x1146C), then a D080 parameter). */
#define FOLLOWING()     (((pred_fn)0x3E6B98UL)() != 0)

#define INTERVAL_US  250000UL

/* The panel prints "_D%7d" into an 8-byte buffer: keep values to 7 digits. */
#define CAP(v)       ((v) > 9999999UL ? 9999999UL : (v))

/*
 * The stock send routine waits in a loop while the link's TX ring is full,
 * and the ring only drains when the panel clocks the link. So send one
 * frame at a time, and only when the ring is empty.
 * TX ring at link +0x24A: +2 size, +3 read index, +4 write index.
 */
#define RING        ((volatile U16 *)(0x11C40UL + 0x24AUL))
#define RING_EMPTY  (RING[3] == RING[4])

struct probe_state { U32 magic; U32 last; U32 seq; U16 pending; };
#define ST     ((volatile struct probe_state *)0x13F80UL)
#define MAGIC  0x50524F43UL               /* "PROC" */
#define TEMPO  ((volatile struct tempo_state *)0x13400UL)   /* 0x20C words */

void probe_midi_tick(void *master, U32 t)
{
    MIDI_TICK(master, t);
    tempo_tick(TEMPO, t);
}

static U32 raw_bpm10(void)
{
    U32 us = MASTER_US;
    return us ? (U32)(FDIV(600000000.0f, (float)us) + 0.5f) : 0;
}

void probe_tick(void *arp)
{
    U32 now, v;
    U16 p;

    ARP_TICK(arp);
    now = NOW();
    if (ST->magic != MAGIC) {
        ST->magic = MAGIC;
        ST->seq = 0;
        ST->last = now;
        ST->pending = 0;
        return;
    }
    if (now - ST->last >= INTERVAL_US) {
        ST->last = now;
        ST->seq++;
        ST->pending = 3;                  /* one bit per id */
    }
    p = ST->pending;
    if (p == 0 || !RING_EMPTY)
        return;
    if (p & 1) {
        ST->pending = p & ~1u;
        SEND(0xF0, CAP(raw_bpm10()));
    } else {
        v = FOLLOWING() ? tempo_steady(TEMPO, now) : 0;
        ST->pending = 0;
        SEND(0xF1, CAP(v ? v : raw_bpm10()));
    }
}

#endif
