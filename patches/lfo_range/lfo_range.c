/*
 * LFO slow range from the panel, for the Subsequent 37 (main C28x image,
 * firmware 1.2.0).
 *
 * Each MOD bus's LFO has three ranges: 0 a slow range the panel cannot
 * reach (MIDI CC 76 = 0 for MOD 1), 1 normal, 2 HI. Stock, HI RANGE toggles
 * normal and HI on press. With this patch:
 *
 *   short press (released within 0.5 s)  as stock, normal <-> HI, on release
 *                                         instead of press; from slow, normal
 *                                         (stock would go to HI)
 *   hold for 0.5 s                        slow on; holding again: slow off
 *                                         (normal). Fires while still held.
 *                                         Leaving slow always lands on normal.
 *   while slow                            the HI RANGE LED blinks (333 ms,
 *                                         as KNOB SHIFT's)
 *
 * The range is the stock parameter (0x18 MOD 1, 0x31 MOD 2), so it is saved
 * with presets and MIDI works as before.
 *
 * Entry points:
 *
 *   range_press1/2  replace the call to fn_3ed721 (new press on a button
 *                   object, XAR4) in the HI RANGE handlers (code 0x56 at
 *                   0x3DC06B, 0x59 at 0x3DC031). The handler toggles the
 *                   range when this returns nonzero, so it returns 1 only on
 *                   the release of a short press. Press and release each
 *                   reach the handler as an event (seen on hardware).
 *   range_poll      replaces the call to the button event queue fn_3dc586 in
 *                   the UI tick fn_3dc895 (0x3DC9BB, XAR4 = the synth object
 *                   0xD080), runs it, then fires holds and blinks the LEDs.
 *                   fn_3dc895 is called on every pass of the main loop
 *                   (0x3EB246, next to the arp tick) and also reads and
 *                   walks the knobs; not an interrupt. (The queue's other
 *                   caller, fn_3dc59a at 0x3DC5A8, runs only at start-up
 *                   and on some UI changes: hooked there first, holds
 *                   never fired on hardware.)
 *
 * LEDs are bits set with fn_3dad10(obj, id, on); the range callbacks set
 * MOD 1's (id 0x12) and MOD 2's (0x1D) to "range is HI", so a blinked LED is
 * put right by the stock code as soon as the range leaves slow.
 */

#define HOLD_US         500000UL        /* as ARP SYNC's long press */
#define BLINK_US        333333UL        /* as KNOB SHIFT's blink */
#define MAGIC           0x524E4745UL    /* "RNGE" */

#ifndef U16
#define U16 unsigned int
#define U32 unsigned long
#endif

#ifndef STATE_ADDR
#define STATE_ADDR      0x13FA0UL       /* free L8 RAM (info uses 0x13F80-87) */
#endif
#ifndef RANGE_ADDR
#define RANGE_ADDR      0xCA81UL        /* current range, MOD 1; MOD 2 at +1 */
#endif
#ifndef UI_OBJ
#define UI_OBJ          ((void *)0xD080UL)
#endif

#ifndef HOST
typedef U16 (*press_fn)(void *);
typedef void (*queue_fn)(void *);
typedef void (*setter_fn)(U16, U16, void *);
typedef void (*led_fn)(void *, U16, U16);
typedef U32 (*now_fn)(void *);
#define PRESSED(b)      ((press_fn)0x3ED721UL)(b)        /* new press, arms the object */
#define RELEASED(b)     ((press_fn)0x3ED71EUL)(b)        /* released after a press */
#define QUEUE(o)        ((queue_fn)0x3DC586UL)(o)
#define SETTER(i, v, o) ((setter_fn)0x3DAF8FUL)((i), (v), (o))
#define LED(o, id, on)  ((led_fn)0x3DAD10UL)((o), (id), (on))
#define NOW()           ((now_fn)0x3EAA37UL)((void *)0xA040UL)
#endif

static const U16 PARAM[2] = { 0x18u, 0x31u };
static const U16 LED_ID[2] = { 0x12u, 0x1Du };

struct range_state {
    U32 magic;
    U32 t0[2];                          /* press time */
    U32 blink;                          /* last blink toggle */
    U16 armed[2];                       /* pressed, not yet released */
    U16 fired[2];                       /* the hold already acted */
    U16 phase;                          /* blink: LED on */
};
#define ST (*(volatile struct range_state *)STATE_ADDR)
#define RANGE(n) (((volatile U16 *)RANGE_ADDR)[n])

static void init(U32 now)
{
    if (ST.magic == MAGIC)
        return;
    ST.magic = MAGIC;
    ST.armed[0] = ST.armed[1] = 0;
    ST.fired[0] = ST.fired[1] = 0;
    ST.phase = 0;
    ST.blink = now;
}

static U16 press(U16 n, void *btn)
{
    U32 now = NOW();

    init(now);
    if (PRESSED(btn)) {
        ST.armed[n] = 1;
        ST.fired[n] = 0;
        ST.t0[n] = now;
        return 0;                       /* wait: short or long */
    }
    if (RELEASED(btn) && ST.armed[n]) {
        ST.armed[n] = 0;
        if (ST.fired[n])
            return 0;                   /* the hold already acted */
        if (RANGE(n) == 0) {
            SETTER(PARAM[n], 1u, UI_OBJ);   /* out of slow: normal, not HI */
            return 0;
        }
        return 1;                       /* short: the stock toggle */
    }
    return 0;
}

U16 range_press1(void *btn) { return press(0, btn); }
U16 range_press2(void *btn) { return press(1, btn); }

void range_poll(void *obj)
{
    U32 now;
    U16 n;

    QUEUE(obj);
    now = NOW();
    init(now);
    for (n = 0; n < 2u; n++)
        if (ST.armed[n] && !ST.fired[n] && now - ST.t0[n] >= HOLD_US) {
            ST.fired[n] = 1;
            SETTER(PARAM[n], RANGE(n) == 0 ? 1u : 0u, obj);
        }
    if (now - ST.blink >= BLINK_US) {
        ST.blink = now;
        ST.phase ^= 1u;
        for (n = 0; n < 2u; n++)
            if (RANGE(n) == 0)
                LED(UI_OBJ, LED_ID[n], ST.phase);
    }
}
