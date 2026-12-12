; arp_rhythm: the LOOP note order's hook in fn_3df0fb (arp next note).
;
; At 0x3DF13C fn_3df0fb dispatches on the arp mode:
;     MOVB XAR0,#0x58 ; MOV AL,*+XAR2[AR0] ; CMPB AL,#3
; Those three words become LCR arp_loop_hook + NOP. XAR2 is the arp object.
; arp_loop_pick returns the record to play (LOOP on) or 0. On a record, the
; hook drops its own return (POP RPC puts fn_3df0fb's back) and leaves
; through fn_3df0fb's epilogue at 0x3DF2C0, which returns XAR4. Otherwise it
; redoes the three instructions; the flags of the CMPB survive LRETR and the
; NOP, and the stock code after the hook uses only registers it sets itself
; or that C calls preserve (XAR1-XAR3, the stack frame).

        .global arp_loop_hook, arp_loop_pick
        .text
arp_loop_hook:
        MOVL    XAR4, XAR2
        LCR     arp_loop_pick
        MOVL    ACC, XAR4
        SB      take, NEQ
        MOVB    XAR0, #0x58
        MOV     AL, *+XAR2[AR0]
        CMPB    AL, #3
        LRETR
take:
        POP     RPC
        LB      0x3DF2C0
