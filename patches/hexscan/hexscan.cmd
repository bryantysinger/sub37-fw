/* Start of the largest block freed by replacing TI's sscanf (1,689 words). */
MEMORY
{
    PATCH (RWX) : origin = 0x3E40C8, length = 0x0699
}
SECTIONS
{
    .text   : > PATCH
    .const  : > PATCH
    .econst : > PATCH
    .cinit  : > PATCH
}
