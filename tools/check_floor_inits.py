#!/usr/bin/env python3
"""Fail if a floor-build engine binary has AVX2+ instructions in pre-main initializers.

Why: STRATA_ISA_FLOOR=avx builds keep Strata's hand-written AVX2 kernels in the
binary, dispatched at runtime behind a CPU check (engine/cmake/backends/quant.cmake
compiles dot_avx2.cpp / act_avx2.cpp per-file with -mavx2 -mfma -mf16c regardless
of the floor - by design, so the kernels are available on capable CPUs).  Code
that runs BEFORE main - the dynamic initializers, the _GLOBAL__sub_I_* functions -
has no such dispatch: it executes unconditionally on whatever CPU starts the
engine.  If the compiler auto-vectorizes such an initializer into AVX2+ code,
the binary SIGILLs on the floor target (pre-AVX2 CPUs, e.g. Sandy Bridge)
before dispatch can protect it.  This is exactly how engine 0.1.99 broke on
h2's E5-2670: upstream 0.2.47 added the k_mxfp4_e8m0_half LUT whose loop
constructor GCC 13 vectorized into 66 AVX2 instructions in _GLOBAL__sub_I
(upstream's own stock builds dodge it only by being compiled with GCC 11, whose
vectorizer leaves the loop scalar).

The fork's carried patch (fork-patches/0001-*) forces that one constructor
scalar; this gate is the durable net for the whole bug class - any future
upstream or compiler change that puts AVX2+ code into a pre-main initializer
fails here, in the build job, before the image is pushed anywhere.  A gate
failure stops the pipeline: :latest only ever moves to a gated build.

What counts as fatal on an AVX1-only CPU (the floor):
  - EVEX-encoded instructions (first byte 0x62): AVX512, always fatal, whatever
    the operands - this closes the whole AVX512 mnemonic tail;
  - FMA (vfmadd*/vfmsub*/vfnmadd*/vfnmsub*): AVX2 regardless of operand width;
  - AVX2-only mnemonics even in 128-bit form (vpbroadcast*, vpermq, vpermps/d,
    vblendvp*, vextracti128/vinserti128, the variable shifts, the gathers,
    vperm2f128/vperm2i128, the vpins/vpextr/vpmov/vpack scalar-tail ops);
  - ymm operands on a mnemonic that is not AVX1 float (VEX-256 integer and
    other AVX2 work): the vectorizer's 256-bit output.  Unknown mnemonic +
    ymm fails closed (a human reviews).
What is fine: legacy SSE and earlier, VEX-128/256 *float* ops (AVX1 - Sandy
Bridge has those), vextractf128/vinsertf128 (AVX1), vzeroupper/vzeroall.

Scope: guards the AVX-floor seed builds (the sync-upstream pipeline).  A
"none"-floor (SSE4.2) binary would also die on the VEX float code - scan those
with the same script only after checking their floor story; the shipped seed
image is AVX-floor.

Usage: check_floor_inits.py <strata-binary> [<more binaries>...]
Works on linked executables and on relocatable .o files (section-aware).
Exit 0 = clean; 1 = landmine(s) found (each printed with its symbol and the
offending instructions); 2 = usage/tooling error.
"""

import re
import subprocess
import sys

INIT_PREFIX = "_GLOBAL__sub_I"
MAX_REPORT_PER_RANGE = 10

# VEX float mnemonics whose 256-bit (ymm) forms are AVX1 - legal on the floor.
# Anything else carrying ymm is treated as AVX2 (fail closed: a human reviews).
AVX1_FLOAT_PREFIXES = (
    "vadd", "vsub", "vmul", "vdiv", "vsqrt", "vrcp", "vrsqrt",
    "vand", "vor", "vxor", "vmax", "vmin",
    "vunpck", "vpermil", "vcvt",
)
AVX1_FLOAT_EXACT = {
    "vmovaps", "vmovups", "vmovss", "vmovsd",
    "vcmpps", "vshufps", "vblendps", "vblendpd",
    "vextractf128", "vinsertf128",
}
# FMA: AVX2 (or later) whatever the operand width.
FMA_PREFIXES = ("vfmadd", "vfmsub", "vfnmadd", "vfnmsub")
# AVX2+/AVX512-only mnemonics that can appear without a ymm operand (the
# vectorizer's scalar tail handling and broadcast/shuffle helpers).  The
# VEX-encoded integer families below are AVX2 at any operand width.
AVX2_EXACT = {
    "vpbroadcastb", "vpbroadcastw", "vpbroadcastd", "vpbroadcastq",
    "vperm2f128", "vperm2i128", "vpermq", "vpermps", "vpermd",
    "vblendvps", "vblendvpd", "vpblendvb", "vextracti128", "vinserti128",
    "vpsllvd", "vpsllvq", "vpsrlvd", "vpsrlvq", "vpsravd",
    "vgatherdps", "vgatherdpd", "vgatherqps", "vgatherqpd",
    "vpgatherdd", "vpgatherdq", "vpgatherqd", "vpgatherqq",
    "vpternlogd", "vscatterdps", "vscatterdpd", "vscatterqps", "vscatterqpd",
    "vcompressps", "vcompresspd", "vpopcntd", "vreduceps", "vrangeps",
}
AVX2_PREFIX_FAMILIES = (
    "vpins", "vpextr", "vpmov", "vpack", "vpunpck", "vpshuf",
)
YMM_RE = re.compile(r"\bymm\d+\b")
INSN_RE = re.compile(r"^\s*([0-9a-fA-F]+):\t([0-9a-f ]+)\t(.*)$")
SECTION_RE = re.compile(r"^Disassembly of section (\S+):$")


def die(msg):
    print(f"::error::{msg}", file=sys.stderr)
    sys.exit(2)


def init_ranges(binary):
    """{section_name: [(start, end, sym)]} for every _GLOBAL__sub_I_* symbol.

    Section-aware so relocatable .o files (each section has its own address
    space starting at 0) are handled as correctly as linked executables.
    """
    p = subprocess.run(["readelf", "-sW", binary], capture_output=True, text=True)
    if p.returncode != 0:
        die(f"readelf -sW {binary} failed: {p.stderr.strip()}")
    # Section index -> name, so a symbol's Ndx column can be resolved.
    sec_by_idx = {}
    sp = subprocess.run(["readelf", "-SW", binary], capture_output=True, text=True)
    if sp.returncode != 0:
        die(f"readelf -SW {binary} failed: {sp.stderr.strip()}")
    for line in sp.stdout.splitlines():
        m = re.match(r"\s*\[\s*(\d+)\]\s+(\S+)", line)
        if m:
            sec_by_idx[int(m.group(1))] = m.group(2)
    out, unsized = {}, 0
    for line in p.stdout.splitlines():
        f = line.split()
        # readelf columns: Num: Value Size Type Bind Vis Ndx Name
        if len(f) < 8 or not f[0].endswith(":") or f[3] != "FUNC":
            continue
        name = f[7]
        if not name.startswith(INIT_PREFIX):
            continue
        ndx = f[6]
        if ndx in ("UND", "ABS", "COM"):
            continue
        try:
            addr, size, sec = int(f[1], 16), int(f[2], 16), int(ndx)
        except ValueError:
            continue
        secname = sec_by_idx.get(sec)
        if secname is None:
            die(f"{binary}: initializer {name} references unknown section index {ndx}")
        if size == 0:
            unsized += 1  # cannot bound the scan; GCC sizes these, so this is a warning
            continue
        out.setdefault(secname, []).append((addr, addr + size, name))
    for lst in out.values():
        lst.sort()
    return out, unsized


def classify(mnemonic, operands):
    """True if the instruction needs more than AVX1 (the floor)."""
    if mnemonic in AVX2_EXACT or mnemonic.startswith(FMA_PREFIXES):
        return True
    if mnemonic.startswith(AVX2_PREFIX_FAMILIES):
        return True
    if YMM_RE.search(operands):
        base = mnemonic
        if base in AVX1_FLOAT_EXACT or base.startswith(AVX1_FLOAT_PREFIXES):
            return False  # VEX-256 float = AVX1, legal on the floor
        return True  # 256-bit integer or unknown: AVX2 (fail closed)
    return False


def scan(binary):
    ranges_by_sec, unsized = init_ranges(binary)
    if not ranges_by_sec:
        die(f"{binary}: no {INIT_PREFIX}* symbols with a size found - wrong binary "
            f"or unreadable symbol table; the gate refuses to pass blind")
    if unsized:
        print(f"::warning::{binary}: {unsized} initializer symbol(s) have size 0 and "
              f"were not scanned", file=sys.stderr)
    p = subprocess.Popen(["objdump", "-d", binary], stdout=subprocess.PIPE,
                         text=True, errors="replace")
    if p.stdout is None:
        die("objdump produced no output")
    landmines = []  # (sym, start, [(addr, text, why), ...])
    cur_ranges = None   # sorted [(start, end, sym)] for the section being walked
    cur = None          # (start, end, sym) of the range the address is inside
    ri = 0              # cursor: first range that has not fully ended before addr
    n_insns = n_scanned = 0
    for line in p.stdout:
        sm = SECTION_RE.match(line)
        if sm:
            secname = sm.group(1)
            cur_ranges = ranges_by_sec.get(secname)
            cur, ri = None, 0
            continue
        if not cur_ranges:
            continue
        m = INSN_RE.match(line)
        if not m:
            continue
        addr = int(m.group(1), 16)
        raw = m.group(2).replace(" ", "")
        text = m.group(3).strip()
        n_insns += 1
        # Addresses ascend within a section; ranges are sorted by start.
        if cur is not None and addr >= cur[1]:
            cur = None
        while ri < len(cur_ranges) and cur_ranges[ri][1] <= addr:
            ri += 1
        if cur is None and ri < len(cur_ranges):
            start, end, sym = cur_ranges[ri]
            if start <= addr < end:
                cur = (start, end, sym)
        if cur is None:
            continue
        n_scanned += 1
        start, end, sym = cur
        first_byte = raw[:2]
        if first_byte == "62":
            verdict, why = True, "EVEX (AVX512)"
        else:
            parts = text.split(None, 1)
            mn = parts[0] if parts else ""
            ops = parts[1] if len(parts) > 1 else ""
            verdict, why = classify(mn, ops), ""
        if verdict:
            if not landmines or landmines[-1][0] != sym:
                landmines.append((sym, start, []))
            if len(landmines[-1][2]) < MAX_REPORT_PER_RANGE:
                landmines[-1][2].append((addr, text, why))
    rc = p.wait()
    if rc != 0:
        die(f"objdump -d {binary} exited {rc}")
    return ranges_by_sec, unsized, landmines, n_scanned


def main():
    binaries = sys.argv[1:]
    if not binaries:
        sys.exit(__doc__.splitlines()[0] + "\n\nusage: check_floor_inits.py <binary> [...]")
    bad = 0
    for b in binaries:
        try:
            ranges_by_sec, unsized, landmines, n_scanned = scan(b)
        except FileNotFoundError as e:
            die(f"{e.filename} not found - install binutils (readelf/objdump)")
        n_init = sum(len(v) for v in ranges_by_sec.values())
        if landmines:
            bad += 1
            print(f"LANDMINE in {b}: {len(landmines)} initializer(s) with AVX2+ code "
                  f"({n_init} initializers scanned, {n_scanned} instructions in range):",
                  file=sys.stderr)
            for sym, start, insns in landmines:
                print(f"  {sym} @ 0x{start:x}", file=sys.stderr)
                for addr, text, why in insns:
                    tag = f"  [{why}]" if why else ""
                    print(f"    0x{addr:x}: {text}{tag}", file=sys.stderr)
                if len(insns) >= MAX_REPORT_PER_RANGE:
                    print(f"    ... (first {MAX_REPORT_PER_RANGE} shown)", file=sys.stderr)
            print(file=sys.stderr)
            print("A pre-main initializer with AVX2+ code SIGILLs on the floor target "
                  "(pre-AVX2 CPUs) before any runtime CPU dispatch can run. Fix the "
                  "source (see fork-patches/0001-force-scalar-init-for-mxfp4-lut.patch "
                  "for the pattern) - do not ship this binary.", file=sys.stderr)
        else:
            print(f"{b}: clean - {n_init} pre-main initializer(s) scanned "
                  f"({n_scanned} instructions in range), no AVX2+ code")
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
