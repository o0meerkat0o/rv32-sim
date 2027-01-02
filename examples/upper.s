# Reads stdin (up to 64 bytes per read) until end of input, converts ASCII
# lowercase letters to uppercase and writes the result to stdout.
# Exits with status 0.
        .text
loop:
        li   a0, 0              # fd 0 = stdin
        la   a1, buf
        li   a2, 64
        li   a7, 63             # read
        ecall
        beqz a0, done           # 0 bytes means end of input
        mv   s0, a0             # bytes read
        la   t0, buf
        mv   t1, s0
conv:
        lbu  t2, 0(t0)
        addi t3, t2, -97        # 'a'
        li   t4, 26
        bgeu t3, t4, skip       # not a lowercase letter
        addi t2, t2, -32
        sb   t2, 0(t0)
skip:
        addi t0, t0, 1
        addi t1, t1, -1
        bnez t1, conv
        li   a0, 1              # fd 1 = stdout
        la   a1, buf
        mv   a2, s0
        li   a7, 64             # write
        ecall
        j    loop
done:
        li   a0, 0
        li   a7, 93
        ecall

        .data
buf:    .space 64
