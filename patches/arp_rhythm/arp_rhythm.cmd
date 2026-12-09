/* After pgm_sources (ends 0x3E445B), before diag_pwm (0x3E4600). */
MEMORY
{
    PATCH (RWX) : origin = 0x3E4470, length = 0x0190
}
SECTIONS
{
    .text   : > PATCH
    .const  : > PATCH
    .econst : > PATCH
    .cinit  : > PATCH
    .ebss   : > PATCH
}
