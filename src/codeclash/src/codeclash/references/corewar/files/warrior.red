;redcode-94
;name Relay
;author CodeClash reference
;strategy Replicate a launch loop at staggered locations in the simulated core.
        org     start
start   spl     1
        spl     1
        spl     1
spread  spl     @0,     1137
        mov.i   }spread, >spread
        spl     @0,     2851
copy    mov.i   }-1,    >-1
        mov.i   <-2,    <1
        djn.f   @0,     <4211
        end     start
