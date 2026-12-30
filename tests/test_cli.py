import struct

import pytest

from rv32.cli import EXIT_TIMEOUT, listing, main
from rv32.assembler import assemble

SUM_PROGRAM = """\
  li a0, 5
  li a1, 0
loop:
  add a1, a1, a0
  addi a0, a0, -1
  bnez a0, loop
  mv a0, a1
  li a7, 93
  ecall
"""


@pytest.fixture
def src(tmp_path):
    def make(text, name="prog.s"):
        path = tmp_path / name
        path.write_text(text)
        return str(path)
    return make


def test_run_returns_exit_code(src):
    assert main(["run", src(SUM_PROGRAM)]) == 15


def test_exit_code_is_masked_to_a_byte(src):
    assert main(["run", src("li a0, 0x1ff\nli a7, 93\necall\n")]) == 0xFF
    assert main(["run", src("li a0, -1\nli a7, 93\necall\n")]) == 0xFF


def test_ebreak_exits_zero(src, capsys):
    assert main(["run", src("ebreak\n")]) == 0
    assert "ebreak at 0x00000000" in capsys.readouterr().err


def test_step_limit(src, capsys):
    assert main(["run", src("spin: j spin\n"), "--max-steps", "50"]) == EXIT_TIMEOUT
    assert "step limit reached after 50" in capsys.readouterr().err


def test_sp_starts_at_top_of_memory(src, capsys):
    code = main(["run", src("li a7, 93\nmv a0, sp\necall\n"), "--memory", "4096", "--regs"])
    out = capsys.readouterr().out
    assert code == 0  # 4096 & 0xff
    assert "x2  (  sp) = 0x00001000" in out


def test_run_with_base_address(src):
    source = "li a0, 3\nli a7, 93\necall\n"
    assert main(["run", src(source), "--base", "0x100"]) == 3


def test_base_outside_memory_is_an_error(src, capsys):
    assert main(["run", src("nop\n"), "--base", "0x2000", "--memory", "4096"]) == 1
    assert "runtime error" in capsys.readouterr().err


def test_assemble_error_reports_line(src, capsys):
    assert main(["run", src("nop\nfrobnicate x1\n")]) == 1
    assert "line 2" in capsys.readouterr().err


def test_missing_file(capsys):
    assert main(["run", "/nonexistent/prog.s"]) == 1
    assert capsys.readouterr().err.startswith("error:")


def test_runtime_fault_is_reported(src, capsys):
    assert main(["run", src("li t0, 1\nlw a0, 0(t0)\n")]) == 1
    assert "runtime error" in capsys.readouterr().err


def test_illegal_instruction_is_reported(src, capsys):
    assert main(["run", src(".data\n.word 0\n")]) == 1  # pc runs off the end into zeros
    assert "runtime error" in capsys.readouterr().err


def test_assemble_listing_to_stdout(src, capsys):
    assert main(["assemble", src("addi a0, zero, 5\nret\n")]) == 0
    lines = capsys.readouterr().out.splitlines()
    assert lines[0].startswith("00000000: 00500513  addi a0, zero, 5")
    assert lines[1].startswith("00000004: 00008067")


def test_assemble_writes_binary_image(src, tmp_path, capsys):
    out = tmp_path / "out.bin"
    assert main(["assemble", src(SUM_PROGRAM), "-o", str(out)]) == 0
    assert capsys.readouterr().out == ""
    program = assemble(SUM_PROGRAM)
    assert out.read_bytes() == program.to_bytes()
    assert struct.unpack("<I", out.read_bytes()[:4])[0] == program.words[0]


def test_assemble_output_includes_data_section(src, tmp_path):
    out = tmp_path / "out.bin"
    main(["assemble", src("nop\n.data\n.word 0x11223344\n"), "-o", str(out)])
    assert out.read_bytes() == bytes([0x13, 0, 0, 0, 0x44, 0x33, 0x22, 0x11])


def test_assemble_listing_flag_with_output(src, tmp_path, capsys):
    out = tmp_path / "out.bin"
    main(["assemble", src("nop\n"), "-o", str(out), "--listing", "--base", "0x40"])
    assert capsys.readouterr().out.startswith("00000040: 00000013  addi zero, zero, 0")


def test_listing_uses_program_base():
    lines = listing(assemble("j next\nnext: nop\n", base=0x100))
    assert lines[0] == "00000100: 0040006f  jal zero, 4 # 0x104"


def test_trace_shows_register_changes(src, capsys):
    assert main(["trace", src(SUM_PROGRAM)]) == 15
    lines = capsys.readouterr().out.splitlines()
    assert lines[0] == "00000000: 00500513  addi a0, zero, 5  ; a0=0x00000005"
    assert lines[1].endswith("addi a1, zero, 0")  # no change, no annotation
    assert lines[-1].startswith("0000001c: 00000073  ecall")
    assert len(lines) == 2 + 5 * 3 + 3


def test_trace_never_reports_x0_writes(src, capsys):
    main(["trace", src("addi zero, zero, 5\nebreak\n")])
    assert ";" not in capsys.readouterr().out


def test_trace_wraparound_value(src, capsys):
    main(["trace", src("li a0, -1\naddi a0, a0, 1\nebreak\n")])
    lines = capsys.readouterr().out.splitlines()
    assert lines[0].endswith("; a0=0xffffffff")
    assert lines[1].endswith("; a0=0x00000000")


def test_stdin_source(monkeypatch, capsys):
    import io
    monkeypatch.setattr("sys.stdin", io.StringIO("li a0, 9\nli a7, 93\necall\n"))
    assert main(["run", "-"]) == 9


def test_module_entry_point(src):
    import subprocess, sys
    result = subprocess.run([sys.executable, "-m", "rv32", "run", src(SUM_PROGRAM)])
    assert result.returncode == 15


def test_run_stats_prints_cycles_and_cpi(src, capsys):
    assert main(["run", src(SUM_PROGRAM), "--stats"]) == 15
    out = capsys.readouterr().out
    assert "instructions: 20" in out
    assert "cycles: 24" in out
    assert "cpi: 1.200" in out
    assert "  branch: 5" in out


def test_run_without_stats_prints_nothing_extra(src, capsys):
    main(["run", src(SUM_PROGRAM)])
    assert "cycles" not in capsys.readouterr().out


LOAD_USE_PROGRAM = """\
  li t1, 200
  sw t1, 0(t1)
  lw t0, 0(t1)
  add a0, t0, t0
  li a7, 93
  ecall
"""


def test_pipeline_reports_totals_and_exit_code(src, capsys):
    status = main(["pipeline", src(LOAD_USE_PROGRAM)])
    out = capsys.readouterr().out
    assert status == 400 & 0xFF  # a0 = 200 + 200, masked to a byte
    assert "instructions: 6" in out
    assert "data stall cycles: 1" in out
    assert "control bubble cycles: 0" in out
    assert "\ncycles: 11\n" in out  # 6 + 4 fill cycles + 1 load-use stall


def test_pipeline_no_forwarding_is_slower(src, capsys):
    path = src(LOAD_USE_PROGRAM)
    main(["pipeline", path])
    fast = capsys.readouterr().out
    main(["pipeline", path, "--no-forwarding"])
    slow = capsys.readouterr().out

    def cycles(text):
        return int(next(l for l in text.splitlines() if l.startswith("cycles:")).split()[1])

    assert cycles(slow) > cycles(fast)


def test_pipeline_diagram_respects_limit(src, capsys):
    main(["pipeline", src(LOAD_USE_PROGRAM), "--diagram", "--diagram-limit", "2"])
    lines = capsys.readouterr().out.splitlines()
    assert lines[0].startswith("cycle")
    assert lines[1].startswith("00000000") and lines[2].startswith("00000004")
    assert not lines[3].startswith("0000000")
    assert " F" in lines[1]


def test_pipeline_step_limit(src, capsys):
    assert main(["pipeline", src("loop: j loop\n"), "--max-steps", "10"]) == EXIT_TIMEOUT
    assert "step limit" in capsys.readouterr().err


def test_pipeline_runtime_error(src, capsys):
    assert main(["pipeline", src("lw a0, 1(zero)\n")]) == 1
    assert "misaligned" in capsys.readouterr().err


LOOP_PROGRAM = """
  li t0, 5
loop:
  addi t0, t0, -1
  bnez t0, loop
  li a7, 93
  ecall
"""


def test_pipeline_predictor_option(src, capsys):
    path = src(LOOP_PROGRAM)
    main(["pipeline", path])
    default = capsys.readouterr().out
    assert "branches: 5" in default
    assert "mispredictions: 4" in default
    main(["pipeline", path, "--predictor", "btfn"])
    btfn = capsys.readouterr().out
    assert "mispredictions: 1" in btfn

    def cycles(text):
        return int(next(l for l in text.splitlines() if l.startswith("cycles:")).split()[1])

    assert cycles(btfn) < cycles(default)


def test_pipeline_rejects_unknown_predictor(src, capsys):
    with pytest.raises(SystemExit):
        main(["pipeline", src(LOOP_PROGRAM), "--predictor", "oracle"])


def test_listing_pseudo_mode_and_default():
    program = assemble("nop\nmv a0, a1\nj next\nnext: ret\n", base=0x100)
    assert [line.split("  ", 1)[1] for line in listing(program)][:2] == [
        "addi zero, zero, 0", "addi a0, a1, 0"]
    assert [line.split("  ", 1)[1] for line in listing(program, pseudo=True)] == [
        "nop", "mv a0, a1", "j 4 # 0x10c", "ret"]


def test_assemble_pseudo_flag(src, capsys):
    main(["assemble", src("li a0, 5\nret\n"), "--pseudo"])
    out = capsys.readouterr().out.splitlines()
    assert out[0].endswith("li a0, 5") and out[1].endswith("ret")


def test_trace_pseudo_flag(src, capsys):
    main(["trace", src("li a0, 3\nli a7, 93\necall\n"), "--pseudo"])
    out = capsys.readouterr().out
    assert "li a0, 3" in out and "addi" not in out


ECHO_PROGRAM = """\
  li a7, 63
  li a0, 0
  la a1, buf
  li a2, 16
  ecall
  mv a2, a0
  li a7, 64
  li a0, 1
  la a1, buf
  ecall
  li a0, 0
  li a7, 93
  ecall
.data
buf: .space 16
"""


@pytest.mark.parametrize("command", ["run", "trace", "pipeline"])
def test_stdin_file_is_served_to_read_syscall(src, tmp_path, capfd, command):
    data = tmp_path / "input.txt"
    data.write_bytes(b"echo me")
    assert main([command, src(ECHO_PROGRAM), "--stdin", str(data)]) == 0
    assert "echo me" in capfd.readouterr().out


def test_run_without_stdin_reads_end_of_input(src, capfd):
    assert main(["run", src(ECHO_PROGRAM)]) == 0
    assert capfd.readouterr().out == ""
