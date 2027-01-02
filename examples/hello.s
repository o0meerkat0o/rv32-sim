# Prints a greeting with the write syscall (a7 = 64) and exits with status 0.
        .text
        li   a0, 1              # fd 1 = stdout
        la   a1, msg
        li   a2, 15             # length of msg
        li   a7, 64
        ecall
        li   a0, 0
        li   a7, 93
        ecall

        .data
msg:    .ascii "Hello, RISC-V!\n"
