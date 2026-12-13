; lfo_fade: restart the fades from the note-on handler fn_3d9d30.
;
; At 0x3D9DF8 fn_3d9d30 calls the VARIANCE routine, LCR 0x3D9D0B, with
; XAR4 = XAR2 = the engine. Just before, it has run KB RESET for both
; buses under one condition: AR3 == 1 (the note started from no keys held,
; or, arp running with STEP 1 RESET on, the pattern's first note) or the
; amp EG MULTI-TRIG flag (engine + 0x59B) set. AR3 is still that value here
; (XAR1-XAR3 survive calls). fade_note applies the same test, calls
; fade_restart (C; keeps XAR1-XAR3) when it holds, and continues into
; fn_3d9d0b with XAR4 restored, which returns to fn_3d9d30.

        .global fade_note, fade_restart
        .text
fade_note:
        MOV     AL, AR3
        CMPB    AL, #1
        SB      go, EQ
        MOVL    XAR0, #0x059B
        MOV     AL, *+XAR2[AR0]
        SB      done, EQ
go:
        LCR     fade_restart
done:
        MOVL    XAR4, XAR2
        LB      0x3D9D0B
