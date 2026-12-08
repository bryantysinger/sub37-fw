/* After pgm_sources in the block freed by hexscan. */
MEMORY
{
    PATCH (RWX) : origin = 0x3E43A0, length = 0x03C1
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
