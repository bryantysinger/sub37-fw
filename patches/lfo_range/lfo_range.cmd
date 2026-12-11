/* In space hexscan frees (the 235-word run at 0x3EC49D). */
MEMORY
{
    PATCH (RWX) : origin = 0x3EC49D, length = 0x00EB
}
SECTIONS
{
    .text   : > PATCH
    .const  : > PATCH
    .econst : > PATCH
    .cinit  : > PATCH
}
