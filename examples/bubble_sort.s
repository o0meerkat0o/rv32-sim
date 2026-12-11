# Bubble sort of `array` (signed 32-bit words) in place, ascending.
# Exits with status 0.
        .text
        la   a0, array
        la   t0, count
        lw   a1, 0(t0)
        call bubble_sort
        li   a0, 0
        li   a7, 93
        ecall

# bubble_sort(a0 = base, a1 = length)
bubble_sort:
        addi a1, a1, -1        # a1 = number of adjacent pairs
outer:
        blez a1, done
        li   t0, 0             # t0 = pair index
        mv   t1, a0            # t1 = address of pair
inner:
        lw   t2, 0(t1)
        lw   t3, 4(t1)
        ble  t2, t3, noswap    # signed comparison
        sw   t3, 0(t1)
        sw   t2, 4(t1)
noswap:
        addi t1, t1, 4
        addi t0, t0, 1
        blt  t0, a1, inner
        addi a1, a1, -1        # the largest element has settled
        j    outer
done:
        ret

        .data
        .align 2
count:  .word 9
array:  .word 5, -3, 0x7fffffff, 0, -2147483648, 42, -1, 5, 1
