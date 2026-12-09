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

#ifndef STOCK_STEP
typedef void (*step_fn)(void *);
#define STOCK_STEP(arp) ((step_fn)0x3DF596UL)(arp)
#endif

#ifndef STATE_ADDR
#define STATE_ADDR 0x13EC0UL                        /* 6 words; free RAM */
#endif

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

void arp_rhythm_step(void *arp)
{
    volatile U16 *a = (volatile U16 *)arp;
    U16 n, k, r, i, hit;

    n = index16(PARAM_VALUE(IDX_STEPS));
    if (n == 0u) {                                  /* OFF: stock arp */
        STOCK_STEP(arp);
        return;
    }
    n += 1u;                                        /* 2..16 steps */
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
