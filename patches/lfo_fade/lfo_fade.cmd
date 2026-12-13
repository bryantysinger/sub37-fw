/* In space hexscan frees, clear of the other patches and of the regions
 * their link files reserve: 0x3EBF75 (139 words), 0x3EC31F (91),
 * 0x3ECEF9 (139), 0x3ED08F (131), 0x3ED74D (49), 0x3ED7AF (42),
 * 0x3ED8E2 (40). */
MEMORY
{
    PATCH  (RWX) : origin = 0x3EBF75, length = 0x008B
    PATCH2 (RWX) : origin = 0x3EC31F, length = 0x005B
    PATCH3 (RWX) : origin = 0x3ECEF9, length = 0x008B
    PATCH4 (RWX) : origin = 0x3ED08F, length = 0x0083
    PATCH5 (RWX) : origin = 0x3ED74D, length = 0x0031
    PATCH6 (RWX) : origin = 0x3ED7AF, length = 0x002A
    PATCH7 (RWX) : origin = 0x3ED8E2, length = 0x0028
}
SECTIONS
{
    .text   : >> PATCH | PATCH2 | PATCH3 | PATCH4 | PATCH5 | PATCH6 | PATCH7
    .const  : >> PATCH | PATCH2 | PATCH3 | PATCH4 | PATCH5 | PATCH6 | PATCH7
    .econst : >> PATCH | PATCH2 | PATCH3 | PATCH4 | PATCH5 | PATCH6 | PATCH7
    .cinit  : > PATCH
    .ebss   : > PATCH
}
