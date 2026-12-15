/*
 * info: values for the TIMING page (main processor side; first called INFO).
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
 *      0xF3  LFO 1 rate (float), 0xF4 LFO 2: in Hz from the generator when
 *            free-running; when synced and following the clock, -(k + 1)
 *            for clock division k, which the panel shows by name (div_code;
 *            a panel routine at 0x2574 draws negative `_f` values from the
 *            division names), or Hz from the steady tempo if the effective
 *            ticks match no division (lfo_hz).
 *            Capped at 999.999 ("%7.3f").
 *
 * 3. Whole-BPM tempo (internal clock). ARP RATE is parameter 3; its callback
 *    (0x3D95C5) maps the 14-bit value to the master period through 8 linear
 *    segments of the float table at 0x3EF8E2 (2, 10, 30, 60, 120, 150, 180,
 *    220, 280 BPM at each eighth of the travel; fn_3df7d4). The RATE knob's
 *    setter call (0x3DB98B, shared with the synced path, which sets CLOCK DIV,
 *    parameter 13) goes through info_rate_knob(), which, with KNOB SHIFT on,
 *    snaps parameter 3 to
 *    the value of the nearest whole BPM, holding the current one until the
 *    knob is HYS steps past its zone, so pot noise cannot flicker between
 *    two. The stored value is the snapped one, so presets keep it.
 *    Snapped values give an exact master period: ARP RATE's callback calls
 *    (0x3D95C2, 0x3D95CA) go through info_rate_apply(), which sets 60,000,000
 *    / BPM us for them (preset recall and MIDI included) and leaves every
 *    other value to the stock interpolation.
 *    The panel's set path (0x3E516F, fn_3dcb7c) goes through info_set():
 *    "set 0xF0 = n" (the encoder on the TEMPO row) sets parameter 3 to the
 *    value for n BPM through the stock setter, on the internal clock only.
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

#define HYS              12u          /* knob steps past a whole BPM's zone */
#ifdef HOST
static const float rate_tab[9] = { 30000000.0f, 6000000.0f, 2000000.0f, 1000000.0f,
    500000.0f, 400000.0f, 333333.34f, 272727.28f, 214285.72f };
#define RATE_TAB         rate_tab
#else
#define RATE_TAB         ((const volatile float *)0x3EF8E2UL)      /* 9 periods, us */
#endif

/* Tempo of ARP RATE value v (0..16383): the stock fn_3df7d4 mapping. */
float rate_bpm(U16 v)
{
    U16 i = v >> 11;
    float p = RATE_TAB[i] + (RATE_TAB[i + 1] - RATE_TAB[i]) * (float)(v & 2047u) * (1.0f / 2048.0f);
    return FDIV(60000000.0f, p);
}

/* ARP RATE value whose tempo is bpm (the inverse, rounded to a step). */
U16 rate_value(float bpm)
{
    float p = FDIV(60000000.0f, bpm), f;
    U16 i;

    for (i = 0; i < 7u && p < RATE_TAB[i + 1]; i++)
        ;
    f = FDIV(RATE_TAB[i] - p, RATE_TAB[i] - RATE_TAB[i + 1]);
    if (f < 0.0f)
        f = 0.0f;
    f = (float)i * 2048.0f + f * 2048.0f + 0.5f;
    return f > 16383.0f ? 16383u : (U16)f;
}

/* Snap ARP RATE value v to the value of a whole BPM; *cur is the current
 * whole BPM (0 = none) and is updated. */
U16 whole_bpm(U16 v, volatile U16 *cur)
{
    U16 b = (U16)(rate_bpm(v) + 0.5f), c = *cur;

    if (b < 2u)
        b = 2u;
    if (b > 280u)
        b = 280u;
    if (c && c != b && v + HYS > rate_value((float)c - 0.5f) && v < rate_value((float)c + 0.5f) + HYS)
        b = c;                                    /* still near the current one */
    *cur = b;
    return rate_value((float)b);
}

/* b rounded to tenths, with whole numbers exact. The panel's encoder edit
 * starts from the shown value truncated to an integer, so 132.99995 (an
 * exact 60e6/133 us period read back) must arrive as 133.0, or up does
 * nothing and down skips 132. No division: the RTS divide may not be exact. */
float tenths(float b)
{
    U32 t = (U32)(b * 10.0f + 0.5f);

    return (float)(t / 10u) + 0.1f * (float)(t % 10u);
}

/* Whole BPM whose snapped value is exactly v, else 0. Such values give an
 * exact master period (60,000,000 / BPM us) instead of the table's
 * interpolation, which can only come within half a step (up to ~0.03 BPM). */
U16 exact_bpm(U16 v)
{
    U16 b = (U16)(rate_bpm(v) + 0.5f);

    return (b >= 2u && b <= 280u && rate_value((float)b) == v) ? b : 0u;
}

/* Clock divisions as ticks per cycle (0x3EF87B, 21 entries, in the order of
 * the panel's names at 0x98BC: 4, 2., 2, 1., 1, ... 1/64T). */
#ifdef HOST
static const U16 div_ticks[21] = { 384, 288, 192, 144, 96, 72, 64, 48, 36, 32, 24,
    18, 16, 12, 9, 8, 6, 4, 3, 2, 1 };
#define DIV_TICKS        div_ticks
#else
#define DIV_TICKS        ((const volatile U16 *)0x3EF87BUL)
#endif

/* Panel code for a synced LFO running at `ticks` per cycle: -(k + 1) for
 * division k, so the row shows its name; 0 when no division has exactly
 * those ticks, and the row shows Hz. The effective ticks are used, so HI
 * range (halved) and the slow range (doubled) name the division actually
 * playing. Past the stock 21, 21 = 8 bars (768, "4" doubled) and 22 =
 * dotted 4 bars (576, "2." doubled), which only the slow range reaches;
 * the panel routine has names for them. */
int div_code(U16 ticks)
{
    U16 k;

    for (k = 0; k < 21u; k++)
        if (DIV_TICKS[k] == ticks)
            return -(int)(k + 1u);
    if (ticks == 768u)
        return -22;
    if (ticks == 576u)
        return -23;
    return 0;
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

typedef void (*setter_fn)(U16, U16, void *);
typedef void (*pset_fn)(void *, U16, U16);
#define SETTER(i, v, o)  ((setter_fn)0x3DAF8FUL)((i), (v), (o))   /* AL, AH, XAR4 */
#define PSET(o, i, v)    ((pset_fn)0x3DCB7CUL)((o), (i), (v))     /* XAR4, AL, AH */
#define P_RATE           3u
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

struct info_state { U32 magic; U32 last; U16 next; U16 bpm;      /* bpm: snapped tempo, 0 = none */
                   U16 btn; U16 btn_n; };                        /* DIAG: last button event, count */

#ifdef LOAD
/* Load diagnostic (build.py --load): the control tick's call to the engine
 * tick fn_3da84f (0x3ED5F9, in the ISR at 0x3ED5D9) goes through info_isr(),
 * which times it with the CPU timers. The tick is CPU timer 1 (its period
 * register holds 90 x 75 us - 1; the ISR is installed as the PIE's INT13
 * vector at 0x3EA9D9, and NOW() reads PRD - TIM of the same timer), so
 * timer 1's PRD - TIM is the cycles from the interrupt to the call; timer 2
 * runs free (period 0xFFFFFFFF, set at 0x3ED49E) and times the call itself.
 * Each sample is interrupt to end of the engine tick: latency, register
 * saves and every mod's tick code, plus any panel-link interrupt that nests
 * into it. Not counted: the ISR's software-timer loop and restores after
 * the call (stock, a few dozen cycles). The main loop shows once a second:
 * TEMPO = average load in % of the tick, LFO1 = the worst sample of that
 * second in us, LFO2 = the worst since power-up in us. */
struct load_state { U32 magic; U32 sum; U32 n; U32 wmax; U32 max; U16 reset; U16 pad;
                    float avg, peak, all; U32 t; };
#define LD     ((volatile struct load_state *)0x13F88UL)
#define T1TIM  (*(volatile U32 *)0x0C08UL)    /* the tick */
#define T1PRD  (*(volatile U32 *)0x0C0AUL)
#define T2TIM  (*(volatile U32 *)0x0C10UL)    /* free-running */
#define LOAD_MAGIC 0x4C4F4144UL              /* "LOAD" */
typedef void (*etick_fn)(void);
void info_isr(void)
{
    U32 a = T2TIM, lat = T1PRD - T1TIM, d;

    ((etick_fn)0x3DA84FUL)();
    d = a - T2TIM + lat;
    if (LD->magic != LOAD_MAGIC)
        return;
    if (LD->reset) {
        LD->sum = 0;
        LD->n = 0;
        LD->wmax = 0;
        LD->reset = 0;
    }
    LD->sum += d;
    LD->n++;
    if (d > LD->wmax)
        LD->wmax = d;
    if (d > LD->max)
        LD->max = d;
}

static void load_window(U32 now)
{
    if (LD->magic != LOAD_MAGIC) {
        LD->sum = LD->n = LD->wmax = LD->max = 0;
        LD->avg = LD->peak = LD->all = 0.0f;
        LD->t = now;
        LD->reset = 1;
        LD->magic = LOAD_MAGIC;
        return;
    }
    if (now - LD->t < 1000000UL || LD->reset)
        return;
    LD->t = now;
    if (LD->n)
        LD->avg = FDIV(100.0f * (float)LD->sum, (float)LD->n * (float)(T1PRD + 1UL));
    LD->peak = (float)LD->wmax * (1.0f / 90.0f);
    LD->all = (float)LD->max * (1.0f / 90.0f);
    LD->reset = 1;                       /* the ISR clears the window */
}
#endif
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
    int code;
    float hz;

    if (sync && *sync && MASTER_RUNNING) {
        ticks = lfo[0x12];
        code = div_code(ticks);
        if (code)
            return (float)code;                      /* the panel shows the name */
        hz = ticks ? FDIV(0.4f * bpm, (float)ticks) : 0.0f;
    } else {
        inc = g[0];
        period = g[2];
        hz = period ? FDIV(TICK_HZ * (float)inc, (float)period) : 0.0f;
    }
    return hz > 999.999f ? 999.999f : hz;
}

/* ARP RATE's callback calls fn_3df7d4(AL = value) at 0x3D95C2 and 0x3D95CA;
 * it only interpolates the period and calls fn_3e8b14(0xA00C, period). */
typedef void (*rapply_fn)(U16);
typedef void (*mset_fn)(void *, U32);
void info_rate_apply(U16 v)
{
    U16 b = exact_bpm(v);

    if (b)
        ((mset_fn)0x3E8B14UL)((void *)0xA00CUL, (U32)(FDIV(60000000.0f, (float)b) + 0.5f));
    else
        ((rapply_fn)0x3DF7D4UL)(v);
}

/* The RATE knob's setter call (0x3DB98B): AL = parameter, AH = value.
 * Snaps only with KNOB SHIFT on (obj = UI object, flag as knob_latch). */
#ifndef OFS_KNOB_SHIFT
#define OFS_KNOB_SHIFT 0x35A5u
#endif
void info_rate_knob(U16 index, U16 value, void *obj)
{
    if (index == P_RATE && ((volatile U16 *)obj)[OFS_KNOB_SHIFT] != 0u)
        value = whole_bpm(value, &ST->bpm);
    SETTER(index, value, obj);
}

/* The panel's set (0x3E516F): XAR4 = 0xD080, AL = id, AH = value. */
void info_set(void *obj, U16 id, U16 value)
{
    if (id != 0xF0) {
        PSET(obj, id, value);
        return;
    }
    if (!FOLLOWING()) {
        if (value < 2u)
            value = 2u;
        if (value > 280u)
            value = 280u;
        ST->bpm = value;
        PSET(obj, P_RATE, rate_value((float)value));
    }
    ST->next = 0;                                 /* show the result now */
}

#ifdef DIAG
/* Diagnostic build (build.py --diag): the button event queue's call to the
 * dispatcher fn_3dbe1b (0x3DC58F, AL = event code 0x20-0x6F or a special
 * code, XAR4 = the synth object) comes here first, so the TIMING page can
 * show the last code and how many events arrived (press and release each
 * queue one, if the panel sends both). */
typedef void (*btn_fn)(U16, void *);
void info_btn(U16 code, void *obj)
{
    ST->btn = code;
    ST->btn_n++;
    ((btn_fn)0x3DBE1BUL)(code, obj);
}
#endif

void info_tick(void *arp)
{
    volatile U16 *a = (volatile U16 *)arp;
    U32 now;
    U16 k, div;

    ARP_TICK(arp);
    now = NOW();
#ifdef LOAD
    load_window(now);
#endif
    if (ST->magic != MAGIC) {
        ST->magic = MAGIC;
        ST->last = now;
        ST->next = NIDS;
        ST->bpm = 0;
#ifdef DIAG
        ST->btn = 0;
        ST->btn_n = 0;
#endif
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
#ifdef LOAD
    if (k == 0)
        SENDF(0xF0, LD->avg);
#else
    if (k == 0)
        SENDF(0xF0, tenths(bpm(now)));
#endif
#ifdef DIAG
    else if (k == 1)
        SENDI(0xF1, ST->btn);
    else if (k == 2)
        SENDI(0xF2, ST->btn_n);
#else
    else if (k == 1)
        SENDI(0xF1, FOLLOWING() ? 1 : 0);
    else if (k == 2) {
        div = a[0x24 + 0xC];
        SENDI(0xF2, div > 20 ? 20 : div);
    }
#endif
#ifdef LOAD
    else
        SENDF(k == 3 ? 0xF3 : 0xF4, k == 3 ? LD->peak : LD->all);
#else
    else
        SENDF(k == 3 ? 0xF3 : 0xF4, lfo_hz(k == 3 ? LFO1 : LFO2, bpm(now)));
#endif
}

#endif
