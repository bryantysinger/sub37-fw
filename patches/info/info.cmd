/* Three blocks freed by hexscan: 421 words at 0x3EADC8, 363 at 0x3EB721,
 * 333 at 0x3EBCBD. */
MEMORY
{
    PATCH  (RWX) : origin = 0x3EADC8, length = 0x01A5
    PATCH2 (RWX) : origin = 0x3EB721, length = 0x016B
    PATCH3 (RWX) : origin = 0x3EBCBD, length = 0x014D
}
SECTIONS
{
    .text   : >> PATCH | PATCH2 | PATCH3
    .const  : > PATCH2
    .econst : > PATCH2
    .cinit  : > PATCH2
    .ebss   : > PATCH2
}
