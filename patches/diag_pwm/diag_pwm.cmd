/* At the end of the block freed by hexscan (ends 0x3E4760), after arp_rhythm. */
MEMORY
{
    PATCH (RWX) : origin = 0x3E46C4, length = 0x009D
}
SECTIONS
{
    .text   : > PATCH
    .const  : > PATCH
    .econst : > PATCH
    .cinit  : > PATCH
}
fn_3daf8f = 0x3DAF8F;
fn_3d9873 = 0x3D9873;
