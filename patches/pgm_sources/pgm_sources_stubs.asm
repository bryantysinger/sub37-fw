; Jump-table entries for the new PGM SRC values. fn_3da088 arrives here by
; LB *XAR7 with the bus number in AR6 and the synth object in XAR4. Load
; pgm_source's arguments (AL = bus, AH = value) and branch; its LRETR returns
; to fn_3da088's caller with the result in R0H, as the stock cases do.
        .global pgm_source
        .global pgm_case13, pgm_case14
        .global pgm_table
        .text
pgm_case13:
        MOV     AL, AR6
        MOVB    AH, #13
        LB      pgm_source
pgm_case14:
        MOV     AL, AR6
        MOVB    AH, #14
        LB      pgm_source

; KB RESET: the note-on calls to the LFO reset fn_3eab81 (XAR4 = LFO object)
; come here instead; set reset[bus] in pgm_sources' state and continue into
; the stock reset, which returns to the note-on code. STATE_ADDR + 4 is
; struct pgm_state's reset[] (pgm_sources.c).
        .global pgm_kbr1, pgm_kbr2
pgm_kbr1:
        MOVL    XAR5, #0x13E04
        MOV     *+XAR5[0], #1
        LB      0x3EAB81
pgm_kbr2:
        MOVL    XAR5, #0x13E05
        MOV     *+XAR5[0], #1
        LB      0x3EAB81

; The stock table's 12 entries (values 1-12), then the new ones.
        .sect   ".econst"
        .align  2
pgm_table:
        .long   0x3DA098, 0x3DA09B, 0x3DA09E, 0x3DA0A6
        .long   0x3DA0C7, 0x3DA0CA, 0x3DA0D5, 0x3DA0DA
        .long   0x3DA0ED, 0x3DA0F0, 0x3DA0F3, 0x3DA0F6
        .long   pgm_case13, pgm_case14
