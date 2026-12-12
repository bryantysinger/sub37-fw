/* After pgm_sources (ends 0x3E445D), before diag_pwm (0x3E46C4). */
MEMORY
{
    PATCH (RWX) : origin = 0x3E4470, length = 0x0254
}
SECTIONS
{
    .text   : > PATCH
    .const  : > PATCH
    .econst : > PATCH
    .cinit  : > PATCH
    .ebss   : > PATCH
}
