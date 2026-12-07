/* After hexscan in the largest block freed by replacing TI's sscanf. */
MEMORY
{
    PATCH (RWX) : origin = 0x3E4139, length = 0x0628
}
SECTIONS
{
    .text   : > PATCH
    .const  : > PATCH
    .econst : > PATCH
    .cinit  : > PATCH
}
fn_3daf8f = 0x3DAF8F;
fn_3e7e13 = 0x3E7E13;
