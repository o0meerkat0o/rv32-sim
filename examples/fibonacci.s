# Fill `fibs` with the first 16 Fibonacci numbers (fib(0)=0, fib(1)=1).
# Exits with status 0.
        .text
        la   t0, fibs          # t0 = write pointer
        li   t1, 0             # t1 = fib(n-2)
        li   t2, 1             # t2 = fib(n-1)
        li   t3, 16            # t3 = numbers left to store
loop:
        sw   t1, 0(t0)
        add  t4, t1, t2        # next = fib(n-2) + fib(n-1)
        mv   t1, t2
        mv   t2, t4
        addi t0, t0, 4
        addi t3, t3, -1
        bnez t3, loop
        li   a0, 0
        li   a7, 93
        ecall

        .data
        .align 2
fibs:   .space 64
