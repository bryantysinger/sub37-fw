/*
 * arp_rhythm: Euclidean rhythm mask for the Subsequent 37 arpeggiator,
 * firmware 1.2.0.
 *
 * The arp's per-tick routine fn_3dfd53 calls fn_3df596 (XAR4 = arp object
 * 0xA300) at 0x3DFDE5 on every clock step: it advances the arp and starts
 * the next note. That call comes here instead. With the rhythm on, each
 * clock step is one step of a STEPS-long pattern with HITS hits spread as
 * evenly as possible (Bjorklund's algorithm), shifted by ROTATE; steps that
 * are not hits skip fn_3df596, so they are rests and the note order only
 * advances on hits. Swing, gate length and ratchets are handled elsewhere
 * in fn_3dfd53 and are unaffected.
 *
 * Settings are spare preset parameters (saved with presets; NRPN 429, 431,
 * 432), set from the ARP RHYTHM menu page (panel_edits.json), which sends
 * option indices 0-15:
 *   29  STEPS   0 = OFF (stock arp), 1-15 = 2-16 steps
 *   31  HITS    0-15 = 1-16 hits (at most STEPS)
 *   32  ROTATE  0-15 steps (taken modulo STEPS)
 * MIDI values above 15 are scaled to the same 16 indices.
 *
 * fn_3df596 does nothing unless the arp is on (+0x57) and holds notes
 * (+0x49); while either is 0 the pattern position is reset, so a new phrase
 * starts at the pattern's first step (with LATCH the pattern keeps going).
 *
 * Rhythm on/off: parameter 14 (spare, three values; nonzero = on), toggled
 * by holding ARP ON (below); STEPS, HITS and ROTATE are kept while off.
 * STEPS is 0-14 for 2-16 steps.
 *
 * Holding ARP ON. The ON handler (button 0x4E, 0x3DC112) asks fn_3ed721
 * whether this is a new press (0x3DC117) and then: with a step selected in
 * step edit (UI object +0x35BF >= 0) toggles that step's rest; while the
 * sequencer records (fn_3dee03 / fn_3dedfc) enters a REST; otherwise
 * toggles ARP ON (parameter 10) through fn_3daf8f. arp_on_press takes the
 * fn_3ed721 call: in the first two cases it answers as fn_3ed721 does, on
 * the press; in the third it waits, as lfo_range does for HI RANGE: a
 * release within HOLD_US gives the stock toggle, on release; a hold turns
 * the rhythm on and the arp on when the arp is off, and toggles the rhythm
 * when it is on. arp_poll, in place of the main loop's call to the UI tick
 * fn_3dc895 (0x3EB246), runs it and then fires holds and blinks the ON LED
 * (fn_3dad10 id 8, set by parameter 10's callback) while the arp runs with
 * the rhythm on, outside step edit, where that LED shows the step's rest.
 *
 * LOOP note order (Turing Machine-style), with PATTERN on RND only. The stock step asks fn_3df0fb for
 * the next note record; at 0x3DF13C, where it dispatches on the arp mode
 * (+0x58), arp_loop_hook (arp_rhythm_stubs.asm) calls arp_loop_pick first.
 * With LOOP on, that picks the note itself and the hook leaves fn_3df0fb
 * through its epilogue (0x3DF2C0) with the record; otherwise it redoes the
 * three replaced instructions and the stock modes run. The pick: a loop of
 * LOOP values (0-65535), one per step; MUTATE m gives a chance m*m/225 of
 * replacing the value as it plays (0 locks the loop, 15 replaces nearly
 * every step). The value picks a place among the held notes sorted by
 * pitch across the ARP RANGE octaves, so the phrase keeps its contour when
 * the chord changes. The octave is set the way fn_3df041 does it: +0x4D the
 * octave index, +0x4F the offset table[0x123E3 + index] (0, 12, 24),
 * negated when +0x59 < 3. Held notes: a linked list from the note manager
 * (0xB0C0 + 0x52C); record +0 next, +4 note, +9 the field fn_3e53ba turns
 * into "eligible", as the stock modes use it. Settings (spare preset
 * parameters, ARP RHYTHM page): 56 LOOP 0 = OFF, 1-15 = 2-16 steps;
 * 57 MUTATE 0-15. The loop restarts from its first step with a new phrase,
 * as the rhythm does.
 */

#ifndef U16
#define U16 unsigned int                            /* 16-bit on C28x */
#define U32 unsigned long
#endif

#ifndef PARAM_VALUE
#define PARAM_VALUE(idx) \
    (*(volatile U16 *)(*(volatile U32 *)(0x11440UL + 10UL * (idx) + 4UL)))
#endif

#define IDX_STEPS   29u
#define IDX_HITS    31u
#define IDX_ROTATE  32u
#define OFS_ON      0x57u                           /* arp object: arp on */
#define OFS_HELD    0x49u                           /* arp object: notes held */
#define MAGIC       0x4152u                         /* "AR" */
#define IDX_RHY_ON  14u                             /* rhythm on (spare, 3 values) */
#define IDX_ARP_ON  10u
#define IDX_LOOP    56u
#define IDX_MUTATE  57u
#define LOOP_MAGIC  0x4C50u                         /* "LP" */
#define OFS_OCT     0x4Du                           /* arp: octave index */
#define OFS_RANGE   0x4Eu                           /* arp: ARP RANGE, last index */
#define OFS_OFFSET  0x4Fu                           /* arp: octave offset, semitones */
#define OFS_OCTDIR  0x59u

#ifndef STOCK_STEP
typedef void (*step_fn)(void *);
#define STOCK_STEP(arp) ((step_fn)0x3DF596UL)(arp)
#endif

#ifndef STATE_ADDR
#define STATE_ADDR 0x13EC0UL                        /* 6 words; free RAM */
#endif

#ifndef LOOP_ADDR
#define LOOP_ADDR 0x13EC8UL                         /* 20 words; free RAM */
#endif

/* Held-note list and the stock helpers; overridable for host tests. */
#ifndef NOTE_HEAD
#define NOTE_HEAD()    ((volatile U16 *)(*(volatile U32 *)(0xB0C0UL + 0x52CUL)))
#define REC_NEXT(r)    ((volatile U16 *)(*(volatile U32 *)(r)))
#define REC_NOTE(r)    ((r)[4])
#define REC_FIELD(r)   ((r)[9])
typedef U16 (*elig_fn)(volatile void *, U16);
#define ELIGIBLE(r)    ((elig_fn)0x3E53BAUL)((volatile void *)0xB0C0UL, REC_FIELD(r))
#define OCT_TABLE(i)   (*(volatile int *)(0x123E3UL + (i)))
#endif

#ifndef BTN_ADDR
#define BTN_ADDR 0x13EE0UL                          /* 10 words; free RAM */
#endif
#define HOLD_US     500000UL                        /* as HI RANGE / ARP SYNC */
#define BLINK_US    333333UL                        /* as KNOB SHIFT's */
#define BTN_MAGIC   0x4F4Eu                         /* "ON" */
#define LED_ON      8u

#ifndef PRESSED
typedef U16 (*press_fn)(void *);
typedef void (*setter_fn)(U16, U16, void *);
typedef void (*led_fn)(void *, U16, U16);
typedef U32 (*now_fn)(void *);
typedef U16 (*query_fn)(void *);
typedef void (*tick_fn)(void *);
#define PRESSED(b)      ((press_fn)0x3ED721UL)(b)
#define RELEASED(b)     ((press_fn)0x3ED71EUL)(b)
#define SETTER(i, v, o) ((setter_fn)0x3DAF8FUL)((i), (v), (o))
#define LED(o, id, on)  ((led_fn)0x3DAD10UL)((o), (id), (on))
#define NOW()           ((now_fn)0x3EAA37UL)((void *)0xA040UL)
#define SEQ_PLAY()      ((query_fn)0x3DEE03UL)((void *)0xA300UL)
#define SEQ_REC()       ((query_fn)0x3DEDFCUL)((void *)0xA300UL)
#define UI_TICK(o)      ((tick_fn)0x3DC895UL)(o)
#define UI_OBJ          ((void *)0xD080UL)
#define STEP_SEL        (*(volatile int *)(0xD080UL + 0x35BFUL))
#define ARP_ON_NOW      (*(volatile U16 *)0xCA62UL)  /* parameter 10's value */
#endif

struct btn_state {
    U16 magic;
    U16 armed;                                      /* pressed, not yet released */
    U32 t0;                                         /* press time */
    U32 blink;
    U16 fired;                                      /* the hold acted */
    U16 phase;
    U16 shown;                                      /* we are blinking the LED */
};
#define BT (*(volatile struct btn_state *)BTN_ADDR)

struct loop_state {
    U16 magic;
    U16 pos;
    U32 seed;
    U16 v[16];
};
#define LS (*(volatile struct loop_state *)LOOP_ADDR)

struct rhythm_state {
    U16 magic;
    U16 pos;                                        /* pattern step, 0..n-1 */
    U16 n, k;                                       /* pattern the mask is for */
    U16 mask;                                       /* bit i: step i is a hit */
};
#define ST (*(volatile struct rhythm_state *)STATE_ADDR)

/* Menu index (0-15) or 14-bit MIDI value -> index 0-15. */
static U16 index16(U16 v)
{
    if (v > 15u)
        v = (U16)(((U32)(v > 16383u ? 16383u : v) * 16UL) >> 14);
    return v;
}

/* Bjorklund: k hits over n steps (1 <= k <= n <= 16) as a bit mask, step 0
 * in bit 0. Repeatedly pairs the leading groups with the trailing ones
 * until at most one trailing group is left, as in Toussaint's paper. */
U16 euclid_mask(U16 k, U16 n)
{
    U16 bits[16], len[16];
    U16 na = k, nb = n - k, i, m;

    for (i = 0; i < n; i++) {
        bits[i] = (i < k) ? 1u : 0u;
        len[i] = 1u;
    }
    /* groups: a = bits[0..na), b = bits[na..na+nb) */
    while (nb > 1u) {
        m = (na < nb) ? na : nb;
        for (i = 0; i < m; i++) {                   /* a[i] = a[i] + b[i] */
            bits[i] |= (U16)(bits[na + i] << len[i]);
            len[i] += len[na + i];
        }
        if (na > m) {                               /* leftover a's become b */
            nb = na - m;                            /* already at bits[m..na) */
        } else {                                    /* leftover b's stay b */
            for (i = 0; i < nb - m; i++) {
                bits[m + i] = bits[na + m + i];
                len[m + i] = len[na + m + i];
            }
            nb = nb - m;
        }
        na = m;
    }
    {
        U16 out = 0, pos = 0;
        for (i = 0; i < na + nb; i++) {
            out |= (U16)(bits[i] << pos);
            pos += len[i];
        }
        return out;
    }
}

static U16 rand16(void)
{
    LS.seed = LS.seed * 1103515245UL + 12345UL;
    return (U16)(LS.seed >> 16);
}

static void loop_init(void)
{
    U16 i;
    LS.seed = 0x2545F491UL;
    for (i = 0; i < 16u; i++)
        LS.v[i] = rand16();
    LS.pos = 0;
    LS.magic = LOOP_MAGIC;
}

/* Called at 0x3DF13C (via arp_loop_hook) with the arp object: the record to
 * play, or 0 for the stock modes. */
volatile U16 *arp_loop_pick(volatile U16 *a)
{
    volatile U16 *r, *q;
    U16 len, m, v, n, octs, idx, oct, rank;
    int off;

    if (a[0x58] != 3u)                              /* PATTERN not RND: stock */
        return 0;
    len = index16(PARAM_VALUE(IDX_LOOP));
    if (len == 0u)
        return 0;
    len += 1u;                                      /* 2..16 */

    n = 0;                                          /* eligible held notes */
    for (r = NOTE_HEAD(); r; r = REC_NEXT(r))
        if (ELIGIBLE(r))
            n++;
    if (n == 0u)
        return 0;

    if (LS.magic != LOOP_MAGIC)
        loop_init();
    if (LS.pos >= len)
        LS.pos = 0;
    m = index16(PARAM_VALUE(IDX_MUTATE));
    if (m && (U32)rand16() < (U32)m * m * 291UL)    /* m*m/225 of 65536 */
        LS.v[LS.pos] = rand16();
    v = LS.v[LS.pos];
    LS.pos = (LS.pos + 1u >= len) ? 0u : LS.pos + 1u;

    octs = a[OFS_RANGE] + 1u;
    if (octs > 3u)
        octs = 3u;
    idx = (U16)(((U32)v * (U32)(n * octs)) >> 16);  /* 0 .. n*octs-1 */
    oct = 0;
    while (idx >= n) {                              /* no RTS: no / or % */
        idx -= n;
        oct++;
    }

    /* The idx-th note by pitch (ties by list order): its rank is the number
     * of eligible notes that sort before it. */
    for (r = NOTE_HEAD(); r; r = REC_NEXT(r)) {
        U16 before = 0, seen = 0;
        if (!ELIGIBLE(r))
            continue;
        for (q = NOTE_HEAD(); q; q = REC_NEXT(q)) {
            if (q == r) {
                seen = 1;
                continue;
            }
            if (!ELIGIBLE(q))
                continue;
            if (REC_NOTE(q) < REC_NOTE(r) || (REC_NOTE(q) == REC_NOTE(r) && !seen))
                before++;
        }
        rank = before;
        if (rank == idx) {
            a[OFS_OCT] = oct;
            off = OCT_TABLE(oct);
            if (a[OFS_OCTDIR] < 3u)
                off = -off;
            a[OFS_OFFSET] = (U16)off;
            return r;
        }
    }
    return 0;                                       /* not reached */
}

void arp_rhythm_step(void *arp)
{
    volatile U16 *a = (volatile U16 *)arp;
    U16 n, k, r, i, hit;

    if ((!a[OFS_ON] || !a[OFS_HELD]) && LS.magic == LOOP_MAGIC)
        LS.pos = 0;                                 /* new phrase: loop from the top */
    if (PARAM_VALUE(IDX_RHY_ON) == 0u) {            /* rhythm off: stock arp */
        STOCK_STEP(arp);
        return;
    }
    n = index16(PARAM_VALUE(IDX_STEPS));
    if (n > 14u)
        n = 14u;
    n += 2u;                                        /* 2..16 steps */
    k = index16(PARAM_VALUE(IDX_HITS)) + 1u;
    if (k > n)
        k = n;
    r = index16(PARAM_VALUE(IDX_ROTATE));
    while (r >= n)                                  /* no RTS: no % */
        r -= n;

    if (ST.magic != MAGIC || ST.n != n || ST.k != k) {
        if (ST.magic != MAGIC)
            ST.pos = 0;
        ST.mask = euclid_mask(k, n);
        ST.n = n;
        ST.k = k;
        ST.magic = MAGIC;
    }
    if (!a[OFS_ON] || !a[OFS_HELD]) {               /* not running: restart */
        ST.pos = 0;
        STOCK_STEP(arp);
        return;
    }
    if (ST.pos >= n)
        ST.pos = 0;
    i = ST.pos + r;
    if (i >= n)
        i -= n;
    hit = (ST.mask >> i) & 1u;
    ST.pos = (ST.pos + 1u >= n) ? 0u : ST.pos + 1u;
    if (hit)
        STOCK_STEP(arp);
}

static void btn_init(U32 now)
{
    if (BT.magic == BTN_MAGIC)
        return;
    BT.magic = BTN_MAGIC;
    BT.armed = BT.fired = BT.phase = BT.shown = 0;
    BT.blink = now;
}

/* In place of fn_3ed721 in the ARP ON handler (XAR4 = button object). */
U16 arp_on_press(void *btn)
{
    U32 now = NOW();

    btn_init(now);
    if (PRESSED(btn)) {
        if (STEP_SEL >= 0 || SEQ_PLAY() || SEQ_REC())
            return 1;                               /* step edit, REST: stock */
        BT.armed = 1;
        BT.fired = 0;
        BT.t0 = now;
        return 0;                                   /* wait: short or long */
    }
    if (RELEASED(btn) && BT.armed) {
        BT.armed = 0;
        return BT.fired ? 0u : 1u;                  /* short: the stock toggle */
    }
    return 0;
}

/* In place of the main loop's call to the UI tick (XAR4 = UI object). */
void arp_poll(void *obj)
{
    U32 now;

    UI_TICK(obj);
    now = NOW();
    btn_init(now);
    if (BT.armed && !BT.fired && now - BT.t0 >= HOLD_US) {
        BT.fired = 1;
        if (!ARP_ON_NOW) {                          /* hold from off: on, with rhythm */
            SETTER(IDX_RHY_ON, 1u, UI_OBJ);
            SETTER(IDX_ARP_ON, 1u, UI_OBJ);
        } else {
            SETTER(IDX_RHY_ON, PARAM_VALUE(IDX_RHY_ON) ? 0u : 1u, UI_OBJ);
        }
    }
    if (ARP_ON_NOW && PARAM_VALUE(IDX_RHY_ON) && STEP_SEL < 0) {
        if (!BT.shown || now - BT.blink >= BLINK_US) {
            BT.blink = now;
            BT.phase = BT.shown ? BT.phase ^ 1u : 0u;
            BT.shown = 1;
            LED(UI_OBJ, LED_ON, BT.phase);
        }
    } else if (BT.shown) {                          /* put the stock LED back */
        BT.shown = 0;
        if (STEP_SEL < 0)
            LED(UI_OBJ, LED_ON, ARP_ON_NOW ? 1u : 0u);
    }
}
