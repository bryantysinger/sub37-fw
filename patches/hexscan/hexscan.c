/*
 * Small replacement for TI's sscanf in the panel-update path (firmware 1.2.0).
 *
 * The main processor reads each Intel HEX line of the panel image (update
 * step 4) with four sscanf calls in fn_3eb890: "%2X%4X%2X" for the line
 * header and "%2X" for each data byte. Those are the only users of TI's
 * full-featured scanf, which with its floating-point support occupies about
 * 4,100 words (docs/data/free_space_sscanf_1.2.0.json). Redirecting the four
 * calls here makes that space reusable.
 *
 * Supported formats: any sequence of %<width>X conversions (all the firmware
 * uses). For each, like TI's scanf on valid input: skip leading white space,
 * read up to <width> hex digits in either case, store an unsigned int.
 * Returns the number of fields stored, or -1 (EOF) if the input ends before
 * the first one. Stops at the first field with no hex digit, so a malformed
 * line gives a short count and the caller's existing error path.
 *
 * Built with --abi=coffabi so a variadic call passes arguments exactly as the
 * stock call sites do: buffer in XAR4, format and output pointers on the
 * stack.
 */

#include <stdarg.h>

static unsigned int hexval(unsigned int c)
{
    if (c >= '0' && c <= '9')
        return c - '0';
    c |= 0x20u;                               /* fold to lower case */
    if (c >= 'a' && c <= 'f')
        return c - 'a' + 10u;
    return 16u;
}

int hexscan(const char *buf, const char *fmt, ...)
{
    va_list ap;
    int n = 0;
    unsigned int w, v, d, got;

    va_start(ap, fmt);
    while (*fmt != 0) {
        if (*fmt++ != '%')
            continue;
        w = 0;
        while (*fmt >= '0' && *fmt <= '9')
            w = w * 10u + (unsigned int)(*fmt++ - '0');
        if (*fmt != 0)
            fmt++;                            /* the conversion letter, X */
        if (w == 0)
            w = 0xFFFFu;
        while (*buf == ' ' || (*buf >= '\t' && *buf <= '\r'))
            buf++;
        if (*buf == 0) {
            if (n == 0)
                n = -1;
            break;
        }
        v = 0;
        got = 0;
        while (w != 0 && (d = hexval((unsigned int)*buf)) < 16u) {
            v = (v << 4) | d;
            buf++;
            w--;
            got = 1;
        }
        if (!got)
            break;
        *va_arg(ap, unsigned int *) = v;
        n++;
    }
    va_end(ap);
    return n;
}
