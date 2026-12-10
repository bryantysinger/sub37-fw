/* Two blocks freed by hexscan: 421 words at 0x3EADC8, 363 at 0x3EB721. */
MEMORY
{
    PATCH  (RWX) : origin = 0x3EADC8, length = 0x01A5
    PATCH2 (RWX) : origin = 0x3EB721, length = 0x016B
}
SECTIONS
{
    .text   : >> PATCH | PATCH2
    .const  : > PATCH2
    .econst : > PATCH2
    .cinit  : > PATCH2
    .ebss   : > PATCH2
}
