# String routines: strlen, strcmp and an in-place reverse.
# Stores strlen(msg) in `length`, strcmp(msg, other) in `order`,
# and reverses `buf` in place. Exits with status 0.
        .text
        la   a0, msg
        call strlen
        la   t0, length
        sw   a0, 0(t0)

        la   a0, msg
        la   a1, other
        call strcmp
        la   t0, order
        sw   a0, 0(t0)

        la   a0, buf
        call reverse
        li   a0, 0
        li   a7, 93
        ecall

# strlen(a0 = s) -> a0
strlen:
        mv   t0, a0
sl_loop:
        lbu  t1, 0(t0)
        beqz t1, sl_done
        addi t0, t0, 1
        j    sl_loop
sl_done:
        sub  a0, t0, a0
        ret

# strcmp(a0 = s, a1 = t) -> a0 = difference of first differing bytes
strcmp:
sc_loop:
        lbu  t0, 0(a0)
        lbu  t1, 0(a1)
        bne  t0, t1, sc_done
        beqz t0, sc_done
        addi a0, a0, 1
        addi a1, a1, 1
        j    sc_loop
sc_done:
        sub  a0, t0, t1
        ret

# reverse(a0 = s): reverse the NUL-terminated string in place
reverse:
        mv   t0, a0            # t0 = start
        mv   t1, a0
rv_end:
        lbu  t2, 0(t1)
        beqz t2, rv_swap
        addi t1, t1, 1
        j    rv_end
rv_swap:
        addi t1, t1, -1        # t1 = last character
rv_loop:
        bgeu t0, t1, rv_done
        lbu  t2, 0(t0)
        lbu  t3, 0(t1)
        sb   t3, 0(t0)
        sb   t2, 0(t1)
        addi t0, t0, 1
        addi t1, t1, -1
        j    rv_loop
rv_done:
        ret

        .data
msg:    .asciz "Hello, RISC-V"
other:  .asciz "Hello, risc-v"
buf:    .asciz "stressed"
        .align 2
length: .word 0
order:  .word 0
