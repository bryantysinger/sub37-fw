/* In space hexscan frees (the 23-word run at 0x3EBF4E). */
MEMORY
{
    PATCH (RWX) : origin = 0x3EBF4E, length = 0x0017
}
SECTIONS
{
    .text   : > PATCH
    .const  : > PATCH
    .econst : > PATCH
    .cinit  : > PATCH
}
