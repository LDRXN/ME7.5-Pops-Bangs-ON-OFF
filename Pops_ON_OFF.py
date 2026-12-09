#!/usr/bin/env python3
"""ME7.5 Pops & Bangs with dynamic switch inputs (v1.9).

Existing profile/menu/CLI choices remain available. Activation menu:
  1 / always: apply the existing profile directly, as before.
  2 / rear:   B_sksc from the matching .ecu (rear heater status via Clima1 CAN).
  3 / cruise: S_fgrhs, the MAIN cruise switch, not active speed regulation.
  4 / ac:     B_koe, A/C compressor enable condition (not direct A/C button).

Examples:
  python Pops_rearwindow_fixed_v1.8_AC.py input.bin --ecu input.ecu -p low -a cruise
  python Pops_rearwindow_fixed_v1.8_AC.py input.bin --ecu input.ecu -p low -a rear
  python Pops_rearwindow_fixed_v1.8_AC.py input.bin --ecu input.ecu -p low -a ac

All selected inputs are level-sensitive: bit clear -> original maps,
bit set -> existing Pops profile in copied maps. There is no toggle counter.
Input addresses and masks are read from the matching .ecu.
The rear mode requires a valid Clima1 CAN rear-heater signal at the ECU;
Golf Mk4 and similar variants without that CAN signal will not switch.
B_koe indicates a compressor-enable condition, not the physical A/C switch;
actual operation must be verified with live ECU logging.

Map/axis references and supported Bosch lookup instruction sequences are
validated from the BIN. Unsupported/ambiguous variants abort. This is not
a universal patcher for every ME7.5 ROM. Programmatic regression used the
supplied 06A906032DR SW0002 ROM and a focused C166 instruction model;
actual CAN inputs, scheduler timing and physical ECU operation are untested.
Existing checksum handling remains: me7sum.exe if available, otherwise the
output is explicitly marked CHECKSUM REQUIRED.

Instruction reference: https://www.keil.com/dd/docs/datashts/infineon/c166ism.pdf
"""
from __future__ import annotations
import argparse, re, sys, io, contextlib, subprocess, shutil
from dataclasses import dataclass
from pathlib import Path
import xml.etree.ElementTree as ET

APP_NAME = "ME7.5 1.8T Pops & Bangs Switch"
APP_VERSION = "1.9-split-bank"
EXPECTED_SIZE = 1024 * 1024
ALIGNMENT = 0x10
PREFERRED_CAL_START = 0xC0000
FALLBACK_CAL_START = 0x70000

_USE_COLOR = bool(getattr(sys.stdout, "isatty", lambda: False)())
RESET = "\033[0m" if _USE_COLOR else ""
BOLD  = "\033[1m" if _USE_COLOR else ""
GREEN = "\033[92m" if _USE_COLOR else ""
CYAN  = "\033[96m" if _USE_COLOR else ""
RED   = "\033[91m" if _USE_COLOR else ""

TERM_WIDTH = 72

def c(text, color):
    return f"{color}{BOLD}{text}{RESET}" if _USE_COLOR else text

def ok(msg):
    print(f"{c('[ OK ]', GREEN)} {msg}")

def warn(msg):
    print(f"{c('[ WARN ]', RED)} {msg}")

def err(msg):
    print(f"{c('[ ERROR ]', RED)} {msg}")

def separator(char="─"):
    print(char * TERM_WIDTH)

def section(title):
    title = f" {title} "
    side = max(2, (TERM_WIDTH - len(title)) // 2)
    line = ("─" * side) + title + ("─" * (TERM_WIDTH - side - len(title)))
    print("\n" + c(line, CYAN))

def banner(mode=None):
    title = "ME7.5 1.8T  •  POPS & BANGS  •  SWITCH ACTIVATION"
    inner = TERM_WIDTH - 2
    print()
    print("╔" + "═" * inner + "╗")
    print("║" + title.center(inner) + "║")
    print("╚" + "═" * inner + "╝")

def info_row(label, value):
    print(f"{label:<18}: {value}")

def menu(title, items):
    section(title)
    for key, label in items:
        print(f"  [{key}] {label}")
    print()

class PBError(RuntimeError): pass

@dataclass(frozen=True)
class Profile:
    name: str
    kfzwmn: int
    kfnwegm: int
    kftvsa: int
    kftvsakat: int

PROFILES = {
    "low": Profile("LOW", 230, 170, 150, 255),
    "medium": Profile("MEDIUM", 223, 170, 200, 255),
    "high": Profile("HIGH", 216, 170, 255, 255),
}
ACTIVATIONS = {
    "always": "ALWAYS ACTIVE",
    "rear": "REAR WINDOW HEATER (CAN CLIMA1)",
    "cruise": "CRUISE MAIN SWITCH",
    "ac": "A/C COMPRESSOR ENABLE CONDITION (B_koe)",
}
# Symbol names describe the input; addresses and masks come ONLY from .ecu.
TRIGGER_NAMES = {
    "rear": ("b_sksc",),
    "cruise": ("s_fgrhs",),
    "ac": ("b_koe",),
}
TRIGGER_ALIASES = {
    "rear": (),
    "cruise": ("mainswitchcruisecontrol",),
    "ac": (),
}

# Compatibility notes are deliberately shown for interactive and CLI selection.
ACTIVATION_NOTICES = {
    "rear": (
        "REAR WINDOW is CAN-only: B_sksc is derived from Clima1 CAN status. "
        "Golf Mk4 and similar vehicles WITHOUT rear-window status sent to ECU "
        "via CAN cannot use this activation; the heater button alone is insufficient."
    ),
    "ac": (
        "A/C uses B_koe (ECU compressor-enable condition), NOT the physical "
        "A/C button state. The flag may change when ECU inhibits the compressor; "
        "verify its behavior in live ECU logging before relying on this mode."
    ),
}

def show_activation_notice(activation:str):
    notice=ACTIVATION_NOTICES.get(activation)
    if notice:
        warn(notice)
KFNWEGM_PATTERN_1 = bytes([128] * 30 + [26])
KFNWEGM_PATTERN_2 = bytes([
    128,128,126,125,124,123,145,141,
    128,128,125,124,122,121,148,145,
    128,128,125,124,122,121,149,146,
    128,128,125,124,122,121,26,
])
KFZWMN_OFFSETS = (
    96,97,108,109,120,121,132,133,144,145,156,157,
    168,169,170,171,180,181,182,183,184,185,
)
KFTVSA_WRITES = (
    (3,-100),(4,-50),(5,0),(6,0),(7,0),
    (11,-100),(12,-50),(13,0),(14,0),(15,0),
    (19,-100),(20,-50),(21,0),(22,0),(23,0),
    (27,-100),(28,-50),(29,0),(30,0),(31,0),
    (35,-100),(36,-50),(37,0),(38,0),(39,0),
)
KFTVSAKAT_OFFSETS=(7,4,5,6,15,12,13,14,20,21,22,23,28,29,30,31)

# Z-data lengths from the supplied WinOLS CSV definition.
MAP_SIZES = {
    "KFZWMN": 12*16,      # 192
    "KFNWEGM": 8*5,       # 40
    "KFTVSA": 8*5,        # 40
    "KFTVSAKAT": 4*8,     # 32
}

@dataclass
class EcuEntry:
    name:str
    address:int
    size:int
    mask:int
    alias:str = ""
    description:str = ""
    ambiguous:bool = False

def parse_ecu(path:Path)->dict[str,EcuEntry]:
    try:
        txt=path.read_text(encoding="latin-1")
    except OSError as exc:
        raise PBError(f"Cannot read .ecu: {exc}") from exc
    out={}
    for raw in txt.splitlines():
        s=raw.strip()
        if not s or s[0] in ";#/[":
            continue
        comments=[]
        def repl(m):
            comments.append(m.group(1)); return f"#C{len(comments)-1}"
        line=re.sub(r"\{([^}]*)\}", repl, raw)
        cols=[x.strip() for x in line.replace("\t","").split(",")]
        if len(cols)<5: continue
        for i,comment in enumerate(comments):
            cols=[x.replace(f"#C{i}",comment) if x==f"#C{i}" else x for x in cols]
        try:
            name=cols[0].lower()
            addr=int(cols[2],16)
            size=int(cols[3],10)
            mask=int(cols[4],16)
        except Exception:
            continue
        entry=EcuEntry(name,addr,size,mask,cols[1],cols[10] if len(cols)>10 else "")
        previous=out.get(name)
        if previous and (previous.ambiguous or (previous.address,previous.size,previous.mask)!=(addr,size,mask)):
            entry.ambiguous=True
        out[name]=entry
    if not out:
        raise PBError("The .ecu file contains no measurement definitions")
    return out


def parse_ecu_identification(path:Path) -> dict[str,str]:
    """Read [Identification] values from ME7Info .ecu without hardcoding ECU identity."""
    txt = path.read_text(encoding="latin-1", errors="replace")
    section_name = None
    out = {}
    wanted = {"HWNumber","SWNumber","PartNumber","SWVersion","EngineId"}
    for raw in txt.splitlines():
        line = raw.strip()
        if not line or line.startswith(";"):
            continue
        if line.startswith("[") and line.endswith("]"):
            section_name = line[1:-1].strip()
            continue
        if section_name != "Identification" or "=" not in line:
            continue
        k,v = line.split("=",1)
        k = k.strip()
        if k not in wanted:
            continue
        v = v.split(";",1)[0].strip()
        if v.startswith("{") and v.endswith("}"):
            v = v[1:-1]
        out[k] = v.strip()
    return out

def try_resolve_ecu_for_ident(inp:Path, explicit:Path|None):
    if explicit:
        p = explicit.expanduser().resolve()
        return p if p.is_file() else None
    exact = inp.with_suffix(".ecu")
    if exact.is_file():
        return exact.resolve()
    cands = sorted(inp.parent.glob("*.ecu"))
    return cands[0].resolve() if len(cands)==1 else None

def resolve_ecu(bin_path:Path, explicit:Path|None)->Path:
    if explicit:
        q=explicit.expanduser().resolve()
        if not q.is_file(): raise PBError(f".ecu not found: {q}")
        return q
    exact=bin_path.with_suffix(".ecu")
    if exact.is_file():
        return exact.resolve()
    candidates=list(bin_path.parent.glob("*.ecu"))
    uniq=[]
    for q in candidates:
        q=q.resolve()
        if q.is_file() and q not in uniq: uniq.append(q)
    if len(uniq)==1: return uniq[0]
    raise PBError("Matching .ecu is required for switched activation. Put one .ecu next to BIN or use --ecu FILE.")

def resolve_trigger(entries, activation):
    if activation == "always":
        return None
    if activation not in TRIGGER_NAMES:
        raise PBError(f"Unsupported activation mode: {activation}")
    matches=[entries[n] for n in TRIGGER_NAMES[activation] if n in entries]
    matches += [e for e in entries.values() if e.alias.casefold() in TRIGGER_ALIASES[activation]]
    for entry in matches:
        _validate_trigger(entry)
    unique={(e.address,e.size,e.mask):e for e in matches}
    if len(unique)>1:
        raise PBError(f"{ACTIVATIONS[activation]}: conflicting signal definitions in .ecu")
    if unique:
        entry=next(iter(unique.values()))
        _validate_trigger(entry)
        return entry
    raise PBError(f"{ACTIVATIONS[activation]}: required .ecu symbol {TRIGGER_NAMES[activation][0]} not found")

def _validate_ecu_identity(binary:bytes, path:Path):
    ident=parse_ecu_identification(path)
    for key in ("HWNumber","SWNumber","PartNumber"):
        value=ident.get(key,"").strip()
        if not value or value.encode("ascii",errors="replace") not in binary:
            raise PBError(f".ecu does not match BIN: missing or different {key}")

def find_last(data:bytes, pat:bytes):
    last=None; count=0; start=0
    while True:
        p=data.find(pat,start)
        if p<0: return (None if last is None else last+len(pat),count)
        last=p; count+=1; start=p+1

def detect_kfzwmn(data:bytes):
    candidates=[]
    for match in re.finditer(rb'\x10\x0C[\x0B-\x1D]',data):
        raw=match.start();address=raw+30
        if address+192>len(data) or data[raw+193]<=128:
            continue
        try:
            _locate_kfzwmn_hook(data,address)
            _pops_axis_payload(data,raw+2,16)
            _pops_axis_payload(data,raw+18,12)
        except PBError:
            continue
        candidates.append(address)
    if len(candidates)>1:
        raise PBError('KFZWMN: multiple calibration/lookup candidates')
    return (candidates[0] if candidates else None),len(candidates)

def detect_maps(data:bytes):
    kf,kfc=detect_kfzwmn(data)
    if kf is None:
        raise PBError('KFZWMN: no calibration with a supported executable lookup')
    candidates={}
    for alg,pattern in enumerate((KFNWEGM_PATTERN_1,KFNWEGM_PATTERN_2),1):
        pos=0
        while True:
            pos=data.find(pattern,pos)
            if pos<0:
                break
            start=pos+len(pattern);pos+=1
            if start+112>len(data):
                continue
            try:
                for name,delta in (('KFNWEGM',0),('KFTVSA',40),('KFTVSAKAT',80)):
                    _locate_lookup_call(data,start+delta,name)
            except PBError:
                continue
            candidates[start]=alg
    if len(candidates)!=1:
        raise PBError(f'Pops maps: expected 1 complete calibration/lookup group, got {len(candidates)}')
    kfn,alg=next(iter(candidates.items()))
    maps={'KFZWMN':kf,'KFNWEGM':kfn,'KFTVSA':kfn+40,'KFTVSAKAT':kfn+80}
    # Validate axes before any copy or profile write, including Always Active.
    _locate_xdf_metadata(data,maps)
    return maps,kfc,alg

def align_up(v,a=ALIGNMENT): return (v+a-1)&~(a-1)
def find_ff_hole(data:bytes|bytearray,size:int,start:int,end=None,alignment=ALIGNMENT):
    if end is None or end>len(data): end=len(data)
    run=None
    for i in range(max(0,start),end):
        if data[i]==0xFF:
            if run is None: run=i
        else:
            if run is not None:
                a=align_up(run,alignment)
                if a+size<=i:return a
            run=None
    if run is not None:
        a=align_up(run,alignment)
        if a+size<=end:return a
    return None

def _unreserved_ff(data, size, start, end, protected):
    """Find an aligned FF interval after excluding all reserved half-open ranges."""
    for lo, hi in sorted(protected):
        if hi <= start:
            continue
        if lo >= end:
            break
        if start + size <= lo:
            found = find_ff_hole(data, size, start, lo)
            if found is not None:
                return found
        start = max(start, hi)
    return find_ff_hole(data, size, start, end) if start + size <= end else None

def _stock_map_ranges(data, maps):
    metadata=_locate_xdf_metadata(bytes(data),maps)
    protected=[]
    for name,source in maps.items():
        size=MAP_SIZES[name]
        if not 0<=source<source+size<=len(data):
            raise PBError(f'{name}: source range outside the BIN')
        protected.append((source,source+size))
        for axis in ('x','y'):
            address,count,*_=metadata[name][axis]
            protected.append((address-2,address+count))
    return protected

def build_bank(data:bytearray, maps:dict[str,int]):
    """Prefer the original contiguous layout; otherwise use each map's own DPP page."""
    protected = _stock_map_ranges(data, maps)
    total = sum(MAP_SIZES.values())
    page = maps['KFZWMN'] & ~0x3FFF
    cursor = _unreserved_ff(data, total, page, page + 0x4000, protected)
    dest = {}
    for name, size in MAP_SIZES.items():
        if cursor is not None:
            dest[name] = cursor
            cursor += size
        else:
            page = maps[name] & ~0x3FFF
            pos = _unreserved_ff(data, size, page, page + 0x4000, protected)
            if pos is None:
                raise PBError(f'{name}: no unreserved {size}-byte FF hole in DPP page '
                              f'0x{page:06X}..0x{page+0x3FFF:06X} (alignment {ALIGNMENT}).')
            dest[name] = pos
            protected.append((pos, pos + size))

    # Finish planning before writing. Copied 0xFF cells still occupy space.
    for name, pos in dest.items():
        size = MAP_SIZES[name]
        src = bytes(data[maps[name]:maps[name]+size])
        data[pos:pos+size] = src
        if data[pos:pos+size] != src:
            raise PBError(f'{name}: copy verification failed')
    return dest, dest['KFZWMN'], total

def patch_maps(data:bytearray, p:Profile, addr:dict[str,int]):
    changed=0
    def wr(a,v):
        nonlocal changed
        v &= 0xff
        if data[a]!=v: changed+=1
        data[a]=v
    for o in KFZWMN_OFFSETS: wr(addr["KFZWMN"]+o,p.kfzwmn)
    for o in range(40): wr(addr["KFNWEGM"]+o,p.kfnwegm)
    for o,adj in KFTVSA_WRITES: wr(addr["KFTVSA"]+o,p.kftvsa+adj)
    for o in KFTVSAKAT_OFFSETS: wr(addr["KFTVSAKAT"]+o,p.kftvsakat)
    return changed

def math_eq(f,o):
    if abs(o)<1e-12:return f"{f:g} * X"
    return f"({f:g} * X) {'+' if o>=0 else '-'} {abs(o):g}"


# ---------------------------------------------------------------------------
# C167 runtime selector
# ---------------------------------------------------------------------------
R4  = 0xF4
R12 = 0xFC
R13 = 0xFD

def _le16(v:int)->bytes:
    return bytes((v & 0xFF, (v >> 8) & 0xFF))

def _bitoff(address:int)->int:
    if address & 1:
        raise PBError(f"Unaligned C167 bit WORD: 0x{address:06X}")
    if 0xFD00<=address<=0xFDFE:
        return (address-0xFD00)//2
    if 0xFF00<=address<=0xFFDE:
        return 0x80+(address-0xFF00)//2
    raise PBError(f"Address is not a C167 bit WORD: 0x{address:06X}")

def _single_bit(mask:int)->int:
    if mask <= 0 or (mask & (mask-1)):
        raise PBError(f"Activation mask 0x{mask:X} is not a single bit")
    bit=mask.bit_length()-1
    if bit > 15:
        raise PBError(f"Activation bit {bit} exceeds 16-bit trigger word")
    return bit

def _calls_operand(code_cave:int)->bytes:
    if code_cave & 1 or not 0<=code_cave<EXPECTED_SIZE:
        raise PBError(f"Invalid CALLS destination: 0x{code_cave:X}")
    a=code_cave+0x800000
    h=f"{a:06x}"
    return bytes.fromhex(h[0:2]+h[4:6]+h[2:4])

def _calls_bytes(code_cave:int)->bytes:
    return b"\xDA" + _calls_operand(code_cave)

def _flash_operand(addr:int)->tuple[int,int,int]:
    base=addr & ~0x3FFF
    dpp=(base+0x800000)//0x4000
    return base,dpp,addr-base

class _C167Builder:
    def __init__(self):
        self.b=bytearray(); self.labels={}; self.fix=[]
    def label(self,name):
        if name in self.labels: raise PBError(f"Duplicate runtime label: {name}")
        self.labels[name]=len(self.b)
    def emit(self,*parts):
        for p in parts:
            if isinstance(p,int): self.b.append(p & 0xFF)
            else: self.b.extend(p)
    def jbit(self,is_set,address,bit,label):
        if not 0 <= bit <= 15: raise PBError(f"Invalid trigger bit {bit}")
        pos=len(self.b)
        self.emit(0x8A if is_set else 0x9A,_bitoff(address),0x00,(bit<<4)&0xF0)
        self.fix.append((pos,label,4))
    def jmpr(self,cc,label):
        pos=len(self.b)
        self.emit((cc<<4)|0x0D,0)
        self.fix.append((pos,label,2))
    def finish(self):
        for pos,label,length in self.fix:
            if label not in self.labels: raise PBError(f"Missing runtime label: {label}")
            delta=self.labels[label]-(pos+length)
            if delta % 2: raise PBError(f"Unaligned C167 branch to {label}")
            words=delta//2
            if not -128 <= words <= 127:
                raise PBError(f"C167 branch to {label} out of range")
            self.b[pos+(2 if length==4 else 1)]=words & 0xFF
        return bytes(self.b)

def _validate_trigger(trigger:EcuEntry):
    if trigger.ambiguous:
        raise PBError(f"{trigger.name}: conflicting .ecu definitions for the selected input")
    bit=_single_bit(trigger.mask)
    if trigger.size not in (1,2) or bit>=8*trigger.size:
        raise PBError(f"{trigger.name}: mask does not fit BYTE/WORD size")
    if trigger.size==2 and trigger.address & 1:
        raise PBError(f"{trigger.name}: WORD input must be aligned")
    end=trigger.address+trigger.size
    # Input flags must be data RAM, not a guessed SFR/flash address.
    if not (0xF600<=trigger.address<end<=0xFE00 or
            0x380000<=trigger.address<end<=0x390000):
        raise PBError(f"{trigger.name}: unsupported input RAM 0x{trigger.address:06X}")
    return bit

def _emit_trigger_test(a:_C167Builder, trigger:EcuEntry, on_label:str):
    """Branch on the current level, preserving all registers and PSW.

    FDxx flags use JB directly. Other BYTE/WORD RAM flags use one explicit
    page-qualified read; no assumptions about the caller's DPP registers.
    """
    bit=_validate_trigger(trigger)
    if 0xFD00<=trigger.address<trigger.address+trigger.size<=0xFE00:
        a.jbit(True,trigger.address & ~1,bit+8*(trigger.address & 1),on_label)
        return
    a.emit(0xEC,0x88,0xEC,R4)  # PUSH PSW; PUSH R4
    a.emit(0xD7,0x40,_le16(trigger.address>>14))  # EXTP page,#1
    a.emit(0xC2 if trigger.size==1 else 0xF2,R4,_le16(trigger.address & 0x3FFF))
    a.emit(0x66,R4,_le16(trigger.mask))  # AND R4,#mask
    a.jmpr(3,"trigger_set")
    a.emit(0xFC,R4,0xFC,0x88)  # POP R4; POP PSW
    a.jmpr(0,"trigger_clear")
    a.label("trigger_set")
    a.emit(0xFC,R4,0xFC,0x88)
    a.jmpr(0,on_label)
    a.label("trigger_clear")

def _emit_mov_imm(a:_C167Builder,reg:int,val:int):
    a.emit(0xE6,reg,_le16(val))
def _emit_rets(a:_C167Builder):
    a.emit(0xDB,0x00)
def _emit_call_raw(a:_C167Builder,raw:bytes):
    if len(raw)!=4 or raw[0]!=0xDA:
        raise PBError(f"Invalid stock CALLS: {raw.hex(' ')}")
    a.emit(raw)

def _pad16(code:bytes)->bytes:
    return code + b"\xFF"*((16-len(code)%16)%16)

def _logical_near(addr:int)->int:
    # Supported Audi DPP0/DPP1 calibration windows. Do not truncate a far
    # address to a seemingly valid near pointer (DPP2 is RAM on this layout).
    if not 0x10000<=addr<0x18000:
        raise PBError(f'Unsupported Audi near flash address 0x{addr:06X}')
    return addr-0x10000

def _build_kfzwmn_wrapper(trigger:EcuEntry, ori:int, pb:int)->bytes:
    # The stock hook is only MOV R4,#logical_Z, so incoming PSW flags must be
    # preserved exactly.  The working MultiMap selector does the same thing.
    page=ori & ~0x3FFF
    if any((address & ~0x3FFF)!=page for address in (ori+191,pb,pb+191)):
        raise PBError("KFZWMN P&B copy must fit in the original 16 KiB DPP page")
    a=_C167Builder()
    a.emit(0xEC,0x88)  # PUSH PSW
    _emit_trigger_test(a,trigger,"pb")
    a.emit(0xFC,0x88)  # POP PSW
    _emit_mov_imm(a,R4,_logical_near(ori))
    _emit_rets(a)
    a.label("pb")
    a.emit(0xFC,0x88)  # POP PSW
    _emit_mov_imm(a,R4,_logical_near(pb))
    _emit_rets(a)
    return _pad16(a.finish())

def _build_lookup_wrapper(trigger:EcuEntry, pb:int, stock_call:bytes)->bytes:
    # Preserve the caller flags while testing B_sksc.  OFF keeps the stock
    # R12/R13 prepared by Bosch code; ON replaces only the Z pointer and then
    # executes the very same stock lookup CALLS.
    a=_C167Builder()
    a.emit(0xEC,0x88)  # PUSH PSW
    _emit_trigger_test(a,trigger,"pb")
    a.emit(0xFC,0x88)  # POP PSW
    _emit_call_raw(a,stock_call)
    _emit_rets(a)
    a.label("pb")
    a.emit(0xFC,0x88)  # POP PSW
    _,dpp,op=_flash_operand(pb)
    _emit_mov_imm(a,R12,op)
    _emit_mov_imm(a,R13,dpp)
    _emit_call_raw(a,stock_call)
    _emit_rets(a)
    return _pad16(a.finish())

def _locate_kfzwmn_hook(binary:bytes,z:int):
    if not 30<=z<z+192<=len(binary) or binary[z-30:z-28]!=b'\x10\x0C':
        raise PBError('KFZWMN: invalid map/header range or dimensions')
    logical=_logical_near(z)
    _logical_near(z-30);_logical_near(z+191)
    expected=(b'\xE6\xF4'+_le16(logical)+b'\x88\x40'+
              b'\xC2\xFC'+_le16(logical-30)+b'\xE6\xFD'+_le16(logical-28)+
              b'\xC2\xFE'+_le16(logical-29)+b'\xE6\xFF'+_le16(logical-12))
    rx=re.compile(re.escape(expected)+rb'\xDA[\x00\x80-\x8F]..\x08\x06',re.S)
    hits=[]
    for match in rx.finditer(binary):
        if match.start()&1:
            continue
        cp=match.start()+len(expected)
        _stock_call_target(binary,cp)
        hits.append(match.start())
    if len(hits)!=1:
        raise PBError(f'KFZWMN: expected 1 complete lookup setup, found {len(hits)}')
    return hits[0],binary[hits[0]:hits[0]+4]

def _locate_lookup_call(binary:bytes,z:int,name:str):
    """Require the complete far BYTE lookup, stride pointer and stack cleanup."""
    _,page,operand=_flash_operand(z)
    setup=b'\xE6\xFC'+_le16(operand)+b'\xE6\xFD'+_le16(page)
    rx=re.compile(re.escape(setup)+rb'\xE6\xFE..\xE6\xFF..\xDA[\x80-\x8F]..\x08\x04',re.S)
    signature=bytes.fromhex(
        'd4 a0 00 00 d4 b0 02 00 dc 4f a9 4e c0 4e f0 1a c0 31 1b 1e '
        'f2 f1 0e fe 00 c1 f0 1b c0 31 00 c1 dc 4d a9 4c c0 42 5c 8b '
        '7c 1b 2d 0a dc 4d f4 6c 01 00 c0 63 20 32 5c 13 0b 3b f2 f3 '
        '0c fe 00 23 f0 42 5c 8a 7c 1a 2d 15 00 ce dc 4d 99 4c c0 42 '
        '78 b0 2d 09 dc 4d a9 6c c0 63 20 32 5c 13 0b 3b f2 f3 0c fe '
        '00 23 20 24 5c 12 0b 2a f2 f2 0c fe 00 42 db 00')
    hits=[]
    for match in rx.finditer(binary):
        if match.start()&1:
            continue
        pos=match.start();cp=pos+16;target=_stock_call_target(binary,cp)
        if binary[target:target+len(signature)]!=signature:
            raise PBError(f'{name}: unsupported unsigned BYTE interpolator')
        hits.append((pos,cp,binary[cp:cp+4]))
    if len(hits)!=1:
        raise PBError(f'{name}: expected 1 complete lookup setup, found {len(hits)}')
    return hits[0]

def _find_code_cave(data:bytes|bytearray,size:int,protected=()):
    # Each wrapper must fit within one 64 KiB instruction segment.
    for start in (0xB0000,0xA0000,0xC0000,0xD0000,0xE0000,0xF0000):
        p=_unreserved_ff(data,size,start,start+0x10000,protected)
        if p is not None:
            return p
    raise PBError(f"No FF code cave large enough for {size} bytes")

def install_runtime_selector(data:bytearray,maps:dict[str,int],copy:dict[str,int],trigger:EcuEntry):
    # Locate all four stock access points before modifying anything.
    kf_hook,kf_orig=_locate_kfzwmn_hook(bytes(data),maps["KFZWMN"])
    sites={}
    for n in ("KFNWEGM","KFTVSA","KFTVSAKAT"):
        sites[n]=_locate_lookup_call(bytes(data),maps[n],n)

    wrappers={}
    wrappers["KFZWMN"]=_build_kfzwmn_wrapper(trigger,maps["KFZWMN"],copy["KFZWMN"])
    for n in ("KFNWEGM","KFTVSA","KFTVSAKAT"):
        wrappers[n]=_build_lookup_wrapper(trigger,copy[n],sites[n][2])

    total=sum(len(wrappers[n]) for n in ("KFZWMN","KFNWEGM","KFTVSA","KFTVSAKAT"))
    protected = _stock_map_ranges(data, maps)
    protected.extend((pos, pos + MAP_SIZES[n]) for n, pos in copy.items())
    cave=_find_code_cave(data,total,protected)
    expected_hooks=[(kf_hook,kf_orig)]+[(cp,stock) for _,cp,stock in sites.values()]
    positions=sorted(p for p,_ in expected_hooks)
    if any(b<a+4 for a,b in zip(positions,positions[1:])):
        raise PBError("Runtime hooks overlap")
    if any(bytes(data[p:p+4])!=raw for p,raw in expected_hooks):
        raise PBError("Stock hook bytes changed before writing")
    if any(v!=0xFF for v in data[cave:cave+total]):
        raise PBError("Runtime code cave changed before writing")
    caves={}; cur=cave
    for n in ("KFZWMN","KFNWEGM","KFTVSA","KFTVSAKAT"):
        code=wrappers[n]
        caves[n]=cur
        if any(x!=0xFF for x in data[cur:cur+len(code)]):
            raise PBError(f"Code cave collision for {n} at 0x{cur:06X}")
        data[cur:cur+len(code)]=code
        cur += len(code)

    # Patch hooks only after all wrappers/caves validated.
    hooks={}
    data[kf_hook:kf_hook+4]=_calls_bytes(caves["KFZWMN"])
    hooks["KFZWMN"]=kf_hook
    for n in ("KFNWEGM","KFTVSA","KFTVSAKAT"):
        _,cp,stock=sites[n]
        if bytes(data[cp:cp+4]) != stock:
            raise PBError(f"{n}: stock CALLS changed before hook write")
        data[cp:cp+4]=_calls_bytes(caves[n])
        hooks[n]=cp

    # Post-write validation.
    for n,h in hooks.items():
        expected=_calls_bytes(caves[n])
        if bytes(data[h:h+4]) != expected:
            raise PBError(f"{n}: hook verification failed")
        code=wrappers[n]
        if bytes(data[caves[n]:caves[n]+len(code)]) != code:
            raise PBError(f"{n}: wrapper verification failed")

    return {
        "hooks":hooks,
        "caves":caves,
        "wrapper_sizes":{n:len(wrappers[n]) for n in wrappers},
        "cave_start":cave,
        "cave_end":cur-1,
        "code_size":total,
        "stock_calls":{n:(sites[n][2] if n in sites else None) for n in sites},
    }


def _xdf_math(factor:float, offset:float=0.0)->str:
    if abs(offset) < 1e-12:
        return f"{factor:g} * X"
    sign = "+" if offset >= 0 else "-"
    return f"({factor:g} * X) {sign} {abs(offset):g}"


def _xdf_text(parent, tag, value):
    e=ET.SubElement(parent,tag)
    e.text=str(value)
    return e


def _xdf_axis(parent, ident, address, count, unit, factor, offset, *, signed=False, outputtype=None):
    a=ET.SubElement(parent,"XDFAXIS",{"id":ident,"uniqueid":"0x0"})
    ET.SubElement(a,"EMBEDDEDDATA",{
        "mmedtypeflags":"0x01" if signed else "0x00",
        "mmedaddress":f"0x{address:X}",
        "mmedelementsizebits":"8",
        "mmedcolcount":str(count),
        "mmedmajorstridebits":"8",
        "mmedminorstridebits":"0",
    })
    _xdf_text(a,"units",unit)
    _xdf_text(a,"indexcount",count)
    if outputtype is not None:
        _xdf_text(a,"outputtype",outputtype)
    ET.SubElement(a,"embedinfo",{"type":"1"})
    _xdf_text(a,"datatype",0)
    _xdf_text(a,"unittype",0)
    ET.SubElement(a,"DALINK",{"index":"0"})
    m=ET.SubElement(a,"MATH",{"equation":_xdf_math(factor,offset)})
    ET.SubElement(m,"VAR",{"id":"X"})
    return a


def _xdf_z(parent, address, rows, cols, unit, factor, offset, *, signed=False, decimalpl=2):
    z=ET.SubElement(parent,"XDFAXIS",{"id":"z"})
    ET.SubElement(z,"EMBEDDEDDATA",{
        "mmedtypeflags":"0x01" if signed else "0x00",
        "mmedaddress":f"0x{address:X}",
        "mmedelementsizebits":"8",
        "mmedrowcount":str(rows),
        "mmedcolcount":str(cols),
        "mmedmajorstridebits":"0",
        "mmedminorstridebits":"0",
    })
    _xdf_text(z,"units",unit)
    _xdf_text(z,"decimalpl",decimalpl)
    _xdf_text(z,"min",-128.0*factor+offset if signed else 0.0*factor+offset)
    _xdf_text(z,"max",127.0*factor+offset if signed else 255.0*factor+offset)
    _xdf_text(z,"outputtype",1)
    m=ET.SubElement(z,"MATH",{"equation":_xdf_math(factor,offset)})
    ET.SubElement(m,"VAR",{"id":"X"})
    return z


def _xdf_table(root, *, uid:int, title:str, desc:str, zaddr:int, meta:dict, category:int):
    t=ET.SubElement(root,"XDFTABLE",{"uniqueid":f"0x{uid:X}","flags":"0x0"})
    _xdf_text(t,"title",title)
    _xdf_text(t,"description",desc)
    ET.SubElement(t,"CATEGORYMEM",{"index":"0","category":str(category)})

    xa=meta["x"]; ya=meta["y"]
    zu,zf,zo,zsigned=meta["z"]
    _xdf_axis(t,"x",xa[0],xa[1],xa[2],xa[3],xa[4],outputtype=2 if 'rpm' in xa[2].lower() else None)
    _xdf_axis(t,"y",ya[0],ya[1],ya[2],ya[3],ya[4],outputtype=2 if 'rpm' in ya[2].lower() else None)
    _xdf_z(t,zaddr,meta["rows"],meta["cols"],zu,zf,zo,signed=zsigned,
           decimalpl=2 if abs(zf) >= 0.1 else 3)
    return t


def generate_xdf(output:Path,maps:dict[str,int],copy:dict[str,int]|None, *, binary:bytes):
    """Generate a complete TunerPro XDF 1.80 paired with the actual BIN layout."""
    meta=_locate_xdf_metadata(binary,maps)

    root=ET.Element("XDFFORMAT",{"version":"1.80"})
    hdr=ET.SubElement(root,"XDFHEADER")
    _xdf_text(hdr,"flags","0x1")
    _xdf_text(hdr,"fileversion","Version 1")
    _xdf_text(hdr,"deftitle",output.stem)
    _xdf_text(hdr,"description","Bosch ME7.5 Pops & Bangs - ORI + switched P&B bank")
    _xdf_text(hdr,"author",APP_NAME)
    ET.SubElement(hdr,"BASEOFFSET",{"offset":"0","subtract":"0"})
    ET.SubElement(hdr,"DEFAULTS",{
        "datasizeinbits":"8","sigdigits":"2","outputtype":"1",
        "signed":"0","lsbfirst":"0","float":"0"
    })
    ET.SubElement(hdr,"REGION",{
        "type":"0xFFFFFFFF","startaddress":"0x0","size":"0x100000",
        "regioncolor":"0x0","regionflags":"0x0","name":"Binary File",
        "desc":"1 MiB Bosch ME7.5 binary"
    })
    ET.SubElement(hdr,"CATEGORY",{"index":"0x0","name":"Pops & Bangs - Original"})
    ET.SubElement(hdr,"CATEGORY",{"index":"0x1","name":"Pops & Bangs - Switched Bank"})

    uid=0x7100
    for n in ("KFZWMN","KFNWEGM","KFTVSA","KFTVSAKAT"):
        _xdf_table(root,uid=uid,title=n,desc=f"Original {n}",zaddr=maps[n],meta=meta[n],category=0)
        uid += 1
    if copy:
        for n in ("KFZWMN","KFNWEGM","KFTVSA","KFTVSAKAT"):
            _xdf_table(root,uid=uid,title=f"P&B_{n}",
                       desc=f"Pops & Bangs copy of {n}; uses original X/Y axes",
                       zaddr=copy[n],meta=meta[n],category=1)
            uid += 1

    xdf=output.with_suffix('.xdf')
    ET.indent(root,space='  ')
    ET.ElementTree(root).write(xdf,encoding='utf-8',xml_declaration=True)

    check=ET.parse(xdf).getroot()
    tables=check.findall('XDFTABLE')
    expected=8 if copy else 4
    if len(tables)!=expected:
        raise PBError(f"XDF validation failed: expected {expected} tables, got {len(tables)}")
    for t in tables:
        title=t.findtext('title') or '?'
        axes={a.get('id'):a for a in t.findall('XDFAXIS')}
        if set(axes)!={'x','y','z'}:
            raise PBError(f"XDF validation failed for {title}: x/y/z axes incomplete")
        for aid in ('x','y','z'):
            d=axes[aid].find('EMBEDDEDDATA')
            if d is None or 'mmedaddress' not in d.attrib:
                raise PBError(f"XDF validation failed for {title}/{aid}: address missing")
            a=int(d.get('mmedaddress'),16)
            if not (0 <= a < EXPECTED_SIZE):
                raise PBError(f"XDF validation failed for {title}/{aid}: 0x{a:X} outside BIN")
    return xdf



def _find_me7sum(bin_path:Path)->Path|None:
    script_dir=Path(__file__).resolve().parent
    candidates=[
        bin_path.parent/"me7sum.exe",
        Path.cwd()/"me7sum.exe",
        script_dir/"me7sum.exe",
    ]
    for p in candidates:
        try:
            if p.is_file():
                return p.resolve()
        except OSError:
            pass
    return None

def _run_me7sum(raw_bin:Path):
    tool=_find_me7sum(raw_bin)
    if tool is None:
        return None, "me7sum.exe not found"
    wine=None if sys.platform=="win32" else shutil.which("wine")
    if sys.platform!="win32" and not wine:
        return None, "wine not found"
    csok=raw_bin.with_name(raw_bin.stem+"_CSOK.bin")
    if csok.exists():
        csok.unlink()
    cmd=([wine] if wine else [])+[str(tool),raw_bin.name,csok.name]
    proc=subprocess.run(
        cmd,cwd=str(raw_bin.parent),
        stdout=subprocess.PIPE,stderr=subprocess.STDOUT,
        text=True,encoding="utf-8",errors="replace",
    )
    if proc.returncode != 0:
        return None, f"me7sum exit code {proc.returncode}: {proc.stdout[-1200:].strip()}"
    if not csok.is_file() or csok.stat().st_size != raw_bin.stat().st_size:
        return None, "me7sum did not create a valid 1 MiB output"
    return csok, proc.stdout.strip()

def _fmt_delta(delta:int)->str:
    sign="+" if delta >= 0 else "-"
    return f"{sign}0x{abs(delta):06X}"

def choose_profile():
    print("\nSelect Pops & Bangs profile:\n")
    print("  [1] LOW")
    print("  [2] MEDIUM")
    print("  [3] HIGH")
    print()
    while True:
        choice = input("Choice: ").strip()
        p = {"1":PROFILES["low"], "2":PROFILES["medium"], "3":PROFILES["high"]}.get(choice)
        if p:
            print()
            ok(f"Profile selected: {p.name}")
            return p
        err("Invalid profile selection")

def choose_activation():
    print()
    print("Select activation method:")
    print()
    print("  [1] Always Active")
    print("  [2] Rear Window Heater (CAN Clima1 ONLY)")
    print("      WARNING: Golf Mk4/similar WITHOUT rear heater CAN status: NOT WORKING")
    print("  [3] Cruise Main Switch ON/OFF")
    print("  [4] A/C - B_koe (compressor enable condition, NOT direct button)")
    print()
    while True:
        choice = input("Choice: ").strip()
        a = {"1":"always", "2":"rear", "3":"cruise", "4":"ac"}.get(choice)
        if a:
            label = ACTIVATIONS[a]
            print()
            ok(f"Activation selected: {label}")
            return a
        err("Invalid activation selection")

def _stock_call_target(binary:bytes,cp:int)->int:
    if cp&1 or not 0<=cp<cp+4<=len(binary) or binary[cp]!=0xDA:
        raise PBError('Invalid aligned CALLS instruction')
    segment=binary[cp+1]
    if segment not in (0,*range(0x80,0x90)):
        raise PBError('Unsupported stock CALLS segment')
    # Segment 0 is the ROM mirror used by the stock near interpolation code.
    target=((segment&15)<<16)|int.from_bytes(binary[cp+2:cp+4],'little')
    if target&1 or target>=len(binary):
        raise PBError('Stock CALLS target is outside the BIN or unaligned')
    return target

def _locate_xdf_metadata(binary:bytes,maps:dict[str,int]):
    """Resolve axes through the executable lookup; no DR map/axis addresses."""
    z=maps['KFZWMN']
    _locate_kfzwmn_hook(binary,z)
    metadata={'KFZWMN':{
        'x':(_pops_axis_payload(binary,z-12,12),12,'%',0.75,0.0),
        'y':(_pops_axis_payload(binary,z-28,16),16,'rpm',40.0,0.0),
        'z':('deg KW',0.75,0.0,True),'rows':16,'cols':12}}
    for name,cols,rows,xunit,xf,xo,yunit,yf,yo,zunit,zf in (
        ('KFNWEGM',8,5,'gear',1.0,0.0,'deg C',0.75,-48.0,'rpm',40.0),
        ('KFTVSA',8,5,'rpm',40.0,0.0,'deg C',0.75,-48.0,'s',0.01),
        ('KFTVSAKAT',4,8,'deg C',5.0,-50.0,'rpm',40.0,0.0,'ms',40.0)):
        setup,_,_=_locate_lookup_call(binary,maps[name],name)
        op=int.from_bytes(binary[setup+10:setup+12],'little')
        page=int.from_bytes(binary[setup+14:setup+16],'little')
        header=(page<<14)+(op&0x3FFF)-0x800000
        if not 0<=header<header+cols+1<=len(binary) or binary[header]!=cols:
            raise PBError(f'{name}: column header disagrees with map dimensions')
        x=_pops_axis_payload(binary,header+1,cols)
        y=_pops_row_axis(binary,setup,rows)
        metadata[name]={'x':(x,cols,xunit,xf,xo),'y':(y,rows,yunit,yf,yo),
                        'z':(zunit,zf,0.0,False),'rows':rows,'cols':cols}
    return metadata

def _pops_axis_payload(binary: bytes, address: int, count: int):
    if not 0<=address<address+count<=len(binary):
        raise PBError('Pops axis is outside the BIN')
    values=list(binary[address:address+count])
    if len(set(values))<2 or any(a>b for a,b in zip(values,values[1:])):
        raise PBError('Pops axis is not an increasing BYTE axis')
    return address

def _pops_row_axis(binary: bytes, setup: int, count: int):
    """Follow the last pushed packed input to its page-qualified axis producer.

    The unsigned far lookup takes Y and X from [R0]/[R0+2]. R14/R15
    hold the column-count pointer, not the packed interpolation inputs.
    """
    load=binary[setup-6:setup]
    if (len(load)!=6 or load[0]!=0xF2 or load[1]<0xF0 or
            load[4:]!=bytes((0x88,(load[1]&15)<<4))):
        raise PBError('Pops lookup: unsupported software-stack input setup')
    prefix=binary[setup-10:setup-6]
    word=int.from_bytes(load[2:4],'little')
    if prefix[:2]==b'\xD7\x40':
        page=int.from_bytes(prefix[2:],'little')
    else:
        page=(0x204,0x205,0xE0,3)[word>>14]
    ram=(page<<14)+(word&0x3FFF)
    # Exact instruction families, including the complete result store.
    rx=re.compile(
        rb'\xE6\xFC(?P<axis>..)\xE6\xFD(?P<page>..)'
        rb'(?:\xD7\x40..)?\xC2\xFE..'
        rb'(?:\xD7\x40..\xF2\xFF..)?\xDA...'
        rb'\xD7\x40(?P<ram_page>..)\xF6\xF4(?P<result>..)',re.S)
    axes=set()
    for match in rx.finditer(binary):
        if match.start()&1:
            continue
        store=(int.from_bytes(match['ram_page'],'little')<<14)+(int.from_bytes(match['result'],'little')&0x3FFF)
        if store!=ram:
            continue
        header=(int.from_bytes(match['page'],'little')<<14)+(int.from_bytes(match['axis'],'little')&0x3FFF)-0x800000
        if not 0<=header<header+count+1<=len(binary) or binary[header]!=count:
            raise PBError('Pops axis producer disagrees with the table geometry')
        axes.add(_pops_axis_payload(binary,header+1,count))
    if len(axes)!=1:
        raise PBError(f'Pops row axis: expected one resolved axis, got {len(axes)}')
    return axes.pop()

def main():
    ap=argparse.ArgumentParser()
    ap.add_argument("input",type=Path)
    ap.add_argument("--ecu",type=Path)
    ap.add_argument("-p","--profile",choices=PROFILES)
    ap.add_argument("-a","--activation",choices=tuple(ACTIVATIONS),
                    help="always, rear (CAN Clima1 only), cruise (main switch), ac (B_koe)")
    ap.add_argument("--debug", action="store_true")
    ap.add_argument("--dev-bank-only", action="store_true")
    args=ap.parse_args()

    inp=args.input.expanduser().resolve()
    if not inp.is_file():
        raise PBError(f"BIN not found: {inp}")
    original=inp.read_bytes()
    if len(original)!=EXPECTED_SIZE:
        raise PBError(f"Expected 1 MiB BIN, got {len(original)}")

    # Resolve optional ECU definition up-front for identity display.
    ident_ecu = try_resolve_ecu_for_ident(inp,args.ecu)
    ident = parse_ecu_identification(ident_ecu) if ident_ecu else {}

    banner()
    print()
    ok(f"BIN loaded: {inp.name}")
    ok(f"BIN size: {len(original)} bytes (1 MB)")
    if ident:
        pn = ident.get("PartNumber","UNKNOWN")
        ok(f"ECU identified: {pn}")
        ok(f"HW: {ident.get('HWNumber','UNKNOWN')}")
        ok(f"SW: {ident.get('SWNumber','UNKNOWN')}")
        ok(f"SW Version: {ident.get('SWVersion','UNKNOWN')}")
    else:
        warn("ECU identification unavailable (.ecu not resolved)")

    section("CONFIGURATION")
    profile=PROFILES[args.profile] if args.profile else choose_profile()
    if args.profile:
        ok(f"Profile selected: {profile.name}")

    activation=args.activation or choose_activation()
    if activation not in ACTIVATIONS:
        raise PBError(f"Unsupported activation mode: {activation}")
    act_short=ACTIVATIONS[activation]
    if args.activation:
        ok(f"Activation selected: {act_short}")
    show_activation_notice(activation)

    section("MAP DETECTION")
    maps,kfc,alg=detect_maps(original)
    for n in ("KFZWMN","KFNWEGM","KFTVSA","KFTVSAKAT"):
        ok(f"{n} found")
        print(f"       ORI address    : 0x{maps[n]:06X}")
        print(f"       Size           : {MAP_SIZES[n]} bytes")
        print()
    ok("All 4 required maps found.")

    # Runtime access points are located and validated during selector installation.

    trigger=None
    ecu_path=None
    entries=None
    if activation!="always":
        ecu_path=resolve_ecu(inp,args.ecu)
        _validate_ecu_identity(original,ecu_path)
        entries=parse_ecu(ecu_path)
        trigger=resolve_trigger(entries,activation)

    data=bytearray(original)
    copy=None
    changed=0

    if activation!="always":
        section("FREE SPACE SEARCH")
        ok("Searching for safe free flash area...")
        copy,_,total=build_bank(data,maps)
        ok(f"Allocated {total} bytes for map copies; source maps and axes excluded.")
        for n, start in copy.items():
            end = start + MAP_SIZES[n] - 1
            print(f"       {n:<10} 0x{start:06X}..0x{end:06X} ({MAP_SIZES[n]} bytes)")

        section("MAP BANK CREATION")
        for n in ("KFZWMN","KFNWEGM","KFTVSA","KFTVSAKAT"):
            delta=copy[n]-maps[n]
            ok(f"Copying {n}")
            print()
            print(f"       Source ORI     : 0x{maps[n]:06X}")
            print(f"       Destination    : 0x{copy[n]:06X}")
            print(f"       Size           : {MAP_SIZES[n]} bytes")
            print(f"       Delta          : {_fmt_delta(delta)}")
            print()
            print("       Copy verify    : MATCH")
            print(f"       P&B address    : 0x{copy[n]:06X}")
            print()
        ok("P&B map bank successfully created.")
        ok("Original maps preserved.")

        section("PROFILE PATCH")
        print(f"Profile: {profile.name}")
        print()
        changed=patch_maps(data,profile,copy)
        for n in ("KFZWMN","KFNWEGM","KFTVSA","KFTVSAKAT"):
            ok(f"{n}_PB patched @ 0x{copy[n]:06X}")
        print()
        ok("P&B changes applied ONLY to copied maps.")
        ok("ORI bank remains untouched.")
    else:
        section("PROFILE PATCH")
        print(f"Profile: {profile.name}")
        print()
        changed=patch_maps(data,profile,maps)
        for n in ("KFZWMN","KFNWEGM","KFTVSA","KFTVSAKAT"):
            ok(f"{n} patched @ 0x{maps[n]:06X}")
        print()
        ok("Always Active profile applied to original maps.")

    section("ACTIVATION INPUT")
    if activation=="always":
        print("Activation      : ALWAYS ACTIVE")
        print("Variable        : N/A")
        print("RAM address     : N/A")
        print("Data size       : N/A")
        print("Bit mask        : N/A")
        print("CAN source      : N/A")
        print()
        print("Runtime condition:")
        print()
        print("       ALWAYS")
        print("              │")
        print("              └──> POPS & BANGS ACTIVE")
    else:
        signal_source={
            "rear": "Clima1 CAN (rear-window heater status)",
            "cruise": "Cruise main switch (resolved .ecu input)",
            "ac": "ECU compressor enable condition (B_koe)",
        }[activation]
        print(f"Activation      : {act_short}")
        print(f"Variable        : {trigger.name}")
        print(f"RAM address     : 0x{trigger.address:06X}")
        print(f"Data size       : {trigger.size*8}-bit")
        print(f"Bit mask        : 0x{trigger.mask:04X}")
        print(f"Signal source   : {signal_source}")
        if activation in ACTIVATION_NOTICES:
            print(f"Compatibility   : {ACTIVATION_NOTICES[activation]}")
        print()
        print("Runtime condition:")
        print()
        print(f"       0x{trigger.address:06X} & 0x{trigger.mask:04X} == 0")
        print("              │")
        print("              └──> ORIGINAL MAP BANK")
        print()
        print(f"       0x{trigger.address:06X} & 0x{trigger.mask:04X} != 0")
        print("              │")
        print("              └──> POPS & BANGS MAP BANK")

    suffix=f"POPS_{profile.name}_{activation.upper()}"
    out=inp.with_name(f"{inp.stem}_{suffix}.bin")

    section("RUNTIME SELECTOR")
    runtime_ready = (activation=="always")
    runtime_info=None
    if activation=="always":
        ok("Runtime selector not required.")
    else:
        ok("Searching map access routines...")
        # Work on the already copied/patched bank in `data`.
        runtime_info=install_runtime_selector(data,maps,copy,trigger)
        for n in ("KFZWMN","KFNWEGM","KFTVSA","KFTVSAKAT"):
            ok(f"{n} lookup located")
            print(f"       Hook address   : 0x{runtime_info['hooks'][n]:06X}")
            print()
        ok("Runtime code cave allocated")
        print()
        print(f"       Cave start     : 0x{runtime_info['cave_start']:06X}")
        print(f"       Cave end       : 0x{runtime_info['cave_end']:06X}")
        print(f"       Code size      : {runtime_info['code_size']} bytes")
        print()
        for n in ("KFZWMN","KFNWEGM","KFTVSA","KFTVSAKAT"):
            print(f"       {n:<12} wrapper @ 0x{runtime_info['caves'][n]:06X} "
                  f"({runtime_info['wrapper_sizes'][n]} B)")
        print()
        ok("Runtime selector installed.")
        runtime_ready=True

    section("MAP ROUTING")
    if activation=="always":
        for n in ("KFZWMN","KFNWEGM","KFTVSA","KFTVSAKAT"):
            print(n)
            print(f"       ACTIVE -> P&B  0x{maps[n]:06X}")
            print()
    else:
        for n in ("KFZWMN","KFNWEGM","KFTVSA","KFTVSAKAT"):
            print(n)
            print(f"       OFF -> ORI  0x{maps[n]:06X}")
            print(f"       ON  -> P&B  0x{copy[n]:06X}")
            print()

    section("FINAL RUNTIME LOGIC")
    if activation=="always":
        print("ALWAYS ACTIVE")
        print("        │")
        for i,n in enumerate(("KFZWMN","KFNWEGM","KFTVSA","KFTVSAKAT")):
            branch="└──" if i==3 else "├──"
            print(f"        {branch} {n:<12} -> 0x{maps[n]:06X}")
        print()
        print("                  POPS & BANGS / " + profile.name)
    else:
        off_label=f"{act_short} OFF"
        on_label =f"{act_short} ON"
        print(off_label)
        print("        │")
        for i,n in enumerate(("KFZWMN","KFNWEGM","KFTVSA","KFTVSAKAT")):
            branch="└──" if i==3 else "├──"
            print(f"        {branch} {n:<12} -> 0x{maps[n]:06X}")
        print()
        print("                  ORIGINAL / STOCK")
        print()
        print()
        print(on_label)
        print("        │")
        for i,n in enumerate(("KFZWMN","KFNWEGM","KFTVSA","KFTVSAKAT")):
            branch="└──" if i==3 else "├──"
            print(f"        {branch} {n+'_PB':<15} -> 0x{copy[n]:06X}")
        print()
        print(f"                  POPS & BANGS / {profile.name}")

    section("DASHBOARD")
    print("MIL indication        : DISABLED")
    print("RPM needle indication : DISABLED")
    print("Temperature indication: DISABLED")
    print("Other indication      : NONE")
    print()
    ok("No dashboard indication installed.")

    # Write the fully patched runtime BIN before checksum correction.
    # All runtime validation precedes output creation.
    xdf=generate_xdf(out,maps,copy,binary=original)
    out.write_bytes(data)
    if len(data)!=EXPECTED_SIZE or out.read_bytes()!=bytes(data):
        raise PBError("Output BIN verification failed")

    section("CHECKSUM")
    ok("Running checksum correction...")
    csok_path, cs_detail=_run_me7sum(out)
    if csok_path is not None:
        ok("Checksums corrected.")
        ok("Final BIN validation passed.")
        checksum_status="OK"
        final_out=csok_path
    else:
        warn(f"Checksum tool unavailable/failed: {cs_detail}")
        print("       Runtime BIN     : fully patched / uncorrected checksum")
        print("       Status          : CHECKSUM REQUIRED")
        checksum_status="NOT corrected"
        final_out=out

    write_bin=True
    if final_out != out:
        final_xdf=final_out.with_suffix(".xdf")
        shutil.copy2(xdf,final_xdf)
        xdf=final_xdf

    log=final_out.with_suffix(".log")
    lines=[
        f"{APP_NAME} v{APP_VERSION}",
        f"Input: {inp}",
        f"Output: {final_out}",
        f"Profile: {profile.name}",
        f"Activation: {act_short}",
        *[f"{n} ORI: 0x{maps[n]:06X} size={MAP_SIZES[n]}" for n in maps],
    ]
    if copy:
        lines += [f"{n} P&B: 0x{copy[n]:06X} source=0x{maps[n]:06X}" for n in copy]
    if trigger:
        lines += [f"Trigger: {trigger.name} RAM=0x{trigger.address:06X} mask=0x{trigger.mask:04X} size={trigger.size}"]
    if activation in ACTIVATION_NOTICES:
        lines += [f"Compatibility note: {ACTIVATION_NOTICES[activation]}"]
    if runtime_info:
        for n in ("KFZWMN","KFNWEGM","KFTVSA","KFTVSAKAT"):
            lines += [f"{n} hook: 0x{runtime_info['hooks'][n]:06X} wrapper=0x{runtime_info['caves'][n]:06X} size={runtime_info['wrapper_sizes'][n]}"]
        lines += [f"Runtime cave: 0x{runtime_info['cave_start']:06X}..0x{runtime_info['cave_end']:06X} size={runtime_info['code_size']}"]
    lines += [
        f"Runtime selector: {'NOT REQUIRED' if activation=='always' else 'INSTALLED'}",
        f"Changed bytes: {changed}",
        f"Checksum: {checksum_status}",
        f"XDF: {xdf}",
    ]
    log.write_text("\n".join(lines)+"\n",encoding="utf-8")

    section("OUTPUT")
    print("Output:")
    print(final_out.name)
    print()
    print(f"Profile         : {profile.name}")
    print(f"Activation      : {act_short}")
    print(f"ORI bank        : {'MODIFIED' if activation=='always' else 'PRESERVED'}")
    print(f"P&B bank        : {'DIRECT/ORI' if activation=='always' else 'CREATED'}")
    print(f"Runtime switch  : {'NOT REQUIRED' if activation=='always' else 'INSTALLED'}")
    print("Dashboard       : NONE")
    print(f"Checksum        : {checksum_status}")
    print(f"XDF             : {xdf.name}")
    print(f"Log             : {log.name}")

    print()
    if checksum_status == "OK":
        print(c("BUILD SUCCESSFUL", GREEN))
    else:
        print(c("BUILD COMPLETE - CHECKSUM REQUIRED", GREEN))
    return 0


if __name__=="__main__":
    try:
        raise SystemExit(main())
    except KeyboardInterrupt:
        print("\nCancelled.")
        raise SystemExit(130)
    except PBError as e:
        err(str(e))
        raise SystemExit(1)
