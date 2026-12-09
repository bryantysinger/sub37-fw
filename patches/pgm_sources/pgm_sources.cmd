/* After lfo_slew in the block freed by hexscan (0x3E4139 + 196 words). */
MEMORY
{
    PATCH (RWX) : origin = 0x3E41FD, length = 0x0273
}
SECTIONS
{
    .text   : > PATCH
    .const  : > PATCH
    .econst : > PATCH
    .cinit  : > PATCH
}
