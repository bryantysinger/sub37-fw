/* Place the patch in the unused flash at the end of the 1.2.0 main image. */
MEMORY
{
    PATCH (RWX) : origin = 0x3EFADE, length = 0x0522
}
SECTIONS
{
    .text   : > PATCH
    .const  : > PATCH
    .econst : > PATCH
    .cinit  : > PATCH
}
fn_3daf8f = 0x3DAF8F;
