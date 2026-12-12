/* After pgm_sources (ends 0x3E445D), before diag_pwm (0x3E46C4); and a
 * two more blocks freed by hexscan, 0x3EC825 (215 words) and 0x3ECD33
 * (156 words). */
MEMORY
{
    PATCH  (RWX) : origin = 0x3E4470, length = 0x0254
    PATCH2 (RWX) : origin = 0x3EC825, length = 0x00D7
    PATCH3 (RWX) : origin = 0x3ECD33, length = 0x009C
}
SECTIONS
{
    .text   : >> PATCH | PATCH2 | PATCH3
    .const  : > PATCH
    .econst : > PATCH
    .cinit  : > PATCH
    .ebss   : > PATCH
}
