"""A fixed, repeatable worst case for the control-tick load diagnostic.

Sets the Sub 37 up over NRPN so that as much of the 13.3 kHz control tick's
code runs as possible, then keeps it busy for a set time: MIDI clock, a held
chord for the arpeggiator re-pressed every few seconds (restarting the
envelopes, KB RESET and the fades), and a stream of parameter changes like
fast knob turns. Halfway through, the two mod buses swap roles, so each bus
runs both an LFO with the fade and one of the new PGM sources.

Read the TIMING page of the load build (patches/info/load) during and after
the run: LOAD PCT, PEAK US, MAX US. Run it identically on the base build
(stock plus the diagnostic) and the full build; settings that only the mods
read go to parameter slots stock firmware ignores, so the same run is fair
to both.

What it sets (per bus; the other bus is the mirror image):
  LFO bus:   SOURCE square (slew acts on it; the triangle skips slew), RATE
             at the top of the HIGH range, KB RESET on, slew full, FADE IN
             on with no delay and a 10 s fade (the gain is ramping, its
             busiest path, until the chord is re-pressed).
  PGM bus:   SOURCE F.EG/PGM, PGM SRC SHFTRG (MOD 1) or RND.WALK (MOD 2),
             SHFT LEN 32, RATE high, KB RESET on, slew full.
  Both:      pitch, filter and PGM amounts non-zero so the bus is applied.
  Arp:       on, PATTERN RND, RATE 280 BPM, Euclidean rhythm 16 steps /
             7 hits, RND LOOP 8 with MUTATE 5.

Before running: Sub 37 on USB with NRPN receive on (as for the other
measure scripts). If you want it to follow the incoming clock, set that in
GLOBAL; otherwise it runs on its own clock at 280 BPM and the clock bytes
are ignored. Nothing is stored; load a preset afterwards (or save this
setup as a preset first if you want it on the panel).

usage:
  python -m sub37fw.measure.stress --seconds 60
  python -m sub37fw.measure.stress --simulate
  python -m sub37fw.measure.stress --list
"""

from __future__ import annotations

import argparse
import time

# NRPN numbers (parameter index + 400). Settings with few values take the
# plain index (notes.md, "Settings with few values").
ARP_RATE, ARP_PATTERN, ARP_ON = 403, 409, 410
RHY_ON, STEPS, HITS, ROTATE, RND_LOOP, RND_MUTATE = 414, 429, 431, 432, 456, 457
CUTOFF = 499
BUS = {   # MOD 1, MOD 2
    "rate": (423, 448), "range": (424, 449), "sync": (425, 450), "kb_reset": (426, 451),
    "slew": (434, 454), "shft_len": (433, 458),
    "source": (440, 465), "pgm_src": (441, 466), "pgm_amt": (444, 469),
    "pitch_amt": (445, 470), "filter_amt": (446, 471),
    "fade_on": (473, 474), "delay": (459, 478), "fade": (475, 523),
}
SQUARE, PGM = 1, 5
SHFTRG, RND_WALK = 13, 14
HIGH = 2
TOP = 16383
CHORD = (48, 55, 60, 64, 67)
CLOCK_BPM = 280
REPRESS_S = 8.0
KNOB_HZ = 60


def nrpn(out, ch, n, v):
    import mido
    for c, x in ((99, n >> 7), (98, n & 0x7F), (6, (v >> 7) & 0x7F), (38, v & 0x7F)):
        out.send(mido.Message("control_change", channel=ch, control=c, value=x))


def bus_setup(out, ch, k: int, role: str):
    """Bus k (0 = MOD 1) as the LFO bus or the PGM bus."""
    def p(name, v):
        nrpn(out, ch, BUS[name][k], v)
    p("rate", TOP)
    p("range", HIGH)
    p("sync", 0)
    p("kb_reset", 1)
    p("slew", TOP)
    p("pitch_amt", 9000)
    p("filter_amt", 12000)
    p("pgm_amt", 12000)
    if role == "lfo":
        p("source", SQUARE)
        p("fade_on", 1)
        p("delay", 0)
        p("fade", 29)                          # 10 s
    else:
        p("source", PGM)
        p("pgm_src", SHFTRG if k == 0 else RND_WALK)
        p("shft_len", 30)                      # 32 steps
        p("fade_on", 0)


def setup(out, ch, swap: bool):
    bus_setup(out, ch, 0, "pgm" if swap else "lfo")
    bus_setup(out, ch, 1, "lfo" if swap else "pgm")
    for n, v in ((ARP_RATE, TOP), (ARP_PATTERN, 3), (RHY_ON, 1), (STEPS, 14), (HITS, 6),
                 (ROTATE, 0), (RND_LOOP, 7), (RND_MUTATE, 5), (ARP_ON, 1)):
        nrpn(out, ch, n, v)


def chord(out, ch, on: bool):
    import mido
    for note in CHORD:
        out.send(mido.Message("note_on" if on else "note_off", channel=ch, note=note, velocity=100))


class SimOut:
    """Counts what would be sent."""
    name = "simulated"

    def __init__(self):
        self.counts = {}

    def send(self, msg):
        key = msg.type if msg.type != "control_change" else f"cc{msg.control}"
        self.counts[key] = self.counts.get(key, 0) + 1

    def close(self):
        pass


def run(out, ch, seconds: float, clock: bool, sleep=time.sleep, now=time.perf_counter):
    import mido
    tick = 60.0 / CLOCK_BPM / 24
    knob = 1.0 / KNOB_HZ
    setup(out, ch, swap=False)
    if clock:
        out.send(mido.Message("start"))
    chord(out, ch, True)
    t0 = now()
    next_tick = next_knob = t0
    next_repress = t0 + REPRESS_S
    swapped, step = False, 0
    while True:
        t = now()
        if t - t0 >= seconds:
            break
        if not swapped and t - t0 >= seconds / 2:
            setup(out, ch, swap=True)
            swapped = True
        if clock and t >= next_tick:
            out.send(mido.Message("clock"))
            next_tick += tick
        if t >= next_knob:                     # a fast knob: cutoff and MOD 1 pitch amount
            v = (step * 523) % 16384
            nrpn(out, ch, CUTOFF, v)
            nrpn(out, ch, BUS["pitch_amt"][step & 1], 4000 + v // 4)
            step += 1
            next_knob += knob
        if t >= next_repress:                  # restart envelopes, KB RESET, fades, arp
            chord(out, ch, False)
            chord(out, ch, True)
            next_repress += REPRESS_S
        sleep(max(0.0, min(next_tick if clock else next_knob, next_knob) - now()))
    chord(out, ch, False)
    if clock:
        out.send(mido.Message("stop"))
    out.send(mido.Message("control_change", channel=ch, control=123, value=0))


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--list", action="store_true", help="list MIDI outputs, then exit")
    ap.add_argument("--midi", default="Sub 37", help="MIDI output name (substring)")
    ap.add_argument("--midi-channel", type=int, default=1)
    ap.add_argument("--seconds", type=float, default=60.0)
    ap.add_argument("--no-clock", action="store_true", help="do not send MIDI clock")
    ap.add_argument("--simulate", action="store_true", help="count the messages instead of sending them")
    args = ap.parse_args(argv)
    import mido
    if args.list:
        for name in mido.get_output_names():
            print(name)
        return 0
    if args.simulate:
        out = SimOut()
        clock = [0.0]
        run(out, args.midi_channel - 1, args.seconds, not args.no_clock,
            sleep=lambda s: clock.__setitem__(0, clock[0] + max(s, 1e-4)), now=lambda: clock[0])
        print(f"simulated {args.seconds:g} s: " + ", ".join(f"{k} {v}" for k, v in sorted(out.counts.items())))
        return 0
    names = [n for n in mido.get_output_names() if args.midi.lower() in n.lower()]
    if not names:
        raise SystemExit(f"no MIDI output matching {args.midi!r}; try --list")
    out = mido.open_output(names[0])
    print(f"stress on {names[0]} for {args.seconds:g} s (buses swap at half time); "
          f"watch PRESET EDIT > TIMING")
    try:
        run(out, args.midi_channel - 1, args.seconds, not args.no_clock)
    finally:
        out.close()
    print("done: note LOAD PCT, PEAK US and MAX US")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
