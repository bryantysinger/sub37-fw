/*
 * Arp RATE LED: blink only while the arpeggiator is running, for the Subsequent 37
 * (main C28x image, firmware 1.2.0).
 *
 * Stock, the arp tick fn_3dfd53 turns the ARP RATE LED on at every beat of
 * the master clock (call at 0x3DFDEC, fn_3df776(AL = 1)) and off again a
 * moment later. The master clock always runs, so the LED keeps blinking with
 * the arpeggiator and sequencer off (a Moog-confirmed bug since 1.0.2).
 *
 * arp_led_beat replaces that call and passes it on only while the arp
 * would step: arp object (0xA300) +0x57 (arp on) and +0x49 (notes held, kept
 * while LATCH is on) both set, the same test fn_3df596 makes before it
 * advances the arp or sequencer. Otherwise the LED stays dark. The call
 * that turns it off, and every other use of the LED, are untouched. (The
 * master clock's running flag, 0xA00C + 7, is set whether or not the arp is
 * on, so it is no use here.)
 *
 * arp_led_ontime makes each flash short. Stock, the beat stores half the
 * beat period (fn_3e8d03 on the clock, >> 1) as the LED's on-time at arp
 * object +0x1C (0x3DFDF2-0x3DFDF4), so at 120 BPM the LED is on for 250 ms;
 * the tick turns it off once NOW passes +0x42 + +0x1C. That store is
 * replaced by a call that caps the on-time at ON_MAX_US. The LED ignores the
 * brightness setting (it is a plain pin), and a short flash reads as dimmer
 * than a long one. +0x1C is used for nothing else.
 *
 * The LED itself (object at 0x106C2) is bound to the main processor's GPIO
 * 58, a plain pin with no PWM, which is why it ignores the LED brightness
 * setting.
 */

#ifndef U16
#define U16 unsigned int
#endif

#define ON_MAX_US        30000UL

#ifndef HOST
typedef void (*led_fn)(U16);
#define ARP_LED(on)      ((led_fn)0x3DF776UL)(on)
#define ARP_ON           (*(volatile U16 *)(0xA300UL + 0x57))
#define NOTES_HELD       (*(volatile U16 *)(0xA300UL + 0x49))
#define ON_TIME          (*(volatile unsigned long *)(0xA300UL + 0x1C))
#endif

void arp_led_beat(U16 on)
{
    if (ARP_ON && NOTES_HELD)
        ARP_LED(on);
}

void arp_led_ontime(unsigned long period_us)
{
    unsigned long t = period_us >> 1;
    ON_TIME = t < ON_MAX_US ? t : ON_MAX_US;
}
