#!/usr/bin/env python3
from __future__ import annotations
import argparse, re, sys, io, contextlib, subprocess, shutil
from dataclasses import dataclass
from pathlib import Path
import xml.etree.ElementTree as ET

APP_NAME = "ME7.5 1.8T Pops & Bangs Switch"
APP_VERSION = "1.4-rear-window-selector-fixed"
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
    title = "ME7.5 1.8T  •  POPS & BANGS  •  REAR WINDOW ACTIVATION"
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

# Definition-derived XDF metadata for the supplied K04 layout.
# The P&B copy reuses these ORIGINAL axes; axes are never copied.
K04_LAYOUT_KEY=(0x174C4,0x199C0,0x199E8,0x19A10)
AXIS_PROFILES = {
    K04_LAYOUT_KEY: {
        "KFZWMN": {
            # Verified against the earlier MapSwitch/TunerPro XDF:
            # X = relative load, 12 points @ 0x174B8, 0.75 %
            # Y = engine speed, 16 points @ 0x174A8, 40 rpm
            "x":(0x174B8,12,"%",0.75,0.0),
            "y":(0x174A8,16,"rpm",40.0,0.0),
            "z":("deg KW",0.75,0.0,True),
            "rows":16,"cols":12,
        },
        "KFNWEGM": {
            # Verified CSV/MapSwitch presentation:
            # X = operating-condition index, 5 points
            # Y = coolant temperature, 8 points
            "x":(0x10060,5,"-",1.0,0.0),
            "y":(0x182C0,8,"deg C",0.75,-48.0),
            "z":("rpm",40.0,0.0,False),
            "rows":8,"cols":5,
        },
        "KFTVSA": {
            # X = engine speed, 8 points
            # Y = coolant temperature, 5 points
            "x":(0x18238,8,"rpm",40.0,0.0),
            "y":(0x182C0,5,"deg C",0.75,-48.0),
            "z":("s",0.01,0.0,False),
            "rows":5,"cols":8,
        },
        "KFTVSAKAT": {
            # X = catalyst temperature, 4 points
            # Y = engine speed, 8 points
            "x":(0x182B6,4,"deg C",5.0,-50.0),
            "y":(0x18238,8,"rpm",40.0,0.0),
            "z":("ms",40.0,0.0,False),
            "rows":8,"cols":4,
        },
    }
}

@dataclass
class EcuEntry:
    name:str
    address:int
    size:int
    mask:int

def parse_ecu(path:Path)->dict[str,EcuEntry]:
    txt=path.read_text(encoding="latin-1")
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
        try:
            name=cols[0].lower()
            addr=int(cols[2],16)
            size=int(cols[3],10)
            mask=int(cols[4],16)
        except Exception:
            continue
        out[name]=EcuEntry(name,addr,size,mask)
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

def contiguous_ff_available(data:bytes|bytearray, start:int) -> int:
    n=0
    for i in range(start, len(data)):
        if data[i] != 0xFF:
            break
        n += 1
    return n

def resolve_ecu(bin_path:Path, explicit:Path|None)->Path:
    if explicit:
        q=explicit.expanduser().resolve()
        if not q.is_file(): raise PBError(f".ecu not found: {q}")
        return q
    candidates=[bin_path.with_suffix(".ecu")]
    candidates += list(bin_path.parent.glob("*.ecu"))
    uniq=[]
    for q in candidates:
        q=q.resolve()
        if q.is_file() and q not in uniq: uniq.append(q)
    if len(uniq)==1: return uniq[0]
    raise PBError("Matching .ecu is required for switched activation. Put one .ecu next to BIN or use --ecu FILE.")

def resolve_trigger(entries, activation):
    if activation == "always":
        return None
    if activation != "rear":
        raise PBError(f"Unsupported activation mode: {activation}")

    name = "b_sksc"
    if name in entries and entries[name].mask:
        return entries[name]

    raise PBError(
        "Rear Window Heater activation variable b_sksc was not found in .ecu"
    )

def find_last(data:bytes, pat:bytes):
    last=None; count=0; start=0
    while True:
        p=data.find(pat,start)
        if p<0: return (None if last is None else last+len(pat),count)
        last=p; count+=1; start=p+1

def detect_kfzwmn(data:bytes):
    selected=None; count=0
    for i in range(max(0,len(data)-193)):
        if data[i]==16 and data[i+1]==12 and 10<data[i+2]<30 and data[i+193]>128:
            selected=i+30; count+=1
    return selected,count

def detect_maps(data:bytes):
    kf,kfc=detect_kfzwmn(data)
    kfn,c1=find_last(data,KFNWEGM_PATTERN_1); alg=1
    if kfn is None:
        kfn,c2=find_last(data,KFNWEGM_PATTERN_2); alg=2
    if kf is None: raise PBError("KFZWMN not found")
    if kfn is None: raise PBError("KFNWEGM not found")
    return {"KFZWMN":kf,"KFNWEGM":kfn,"KFTVSA":kfn+40,"KFTVSAKAT":kfn+80}, kfc, alg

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

def build_bank(data:bytearray, maps:dict[str,int]):
    """Copy only Z-data. Keep the entire P&B bank in KFZWMN's 64 KiB segment.

    KFZWMN's stock code carries a 16-bit near pointer, so its switched Z copy
    must remain in the same 0x10000..0x1FFFF logical segment. The other three
    maps can still use this bank because their wrappers replace R12/R13 DPP.
    """
    total=sum(MAP_SIZES.values())
    seg_start = maps["KFZWMN"] & ~0xFFFF
    seg_end = min(len(data), seg_start + 0x10000)
    base=find_ff_hole(data,total,seg_start,seg_end,alignment=ALIGNMENT)
    if base is None:
        raise PBError(
            f"No {total}-byte FF hole in KFZWMN 64 KiB segment "
            f"0x{seg_start:06X}..0x{seg_end-1:06X}"
        )
    dest={}; cur=base
    for name in ("KFZWMN","KFNWEGM","KFTVSA","KFTVSAKAT"):
        size=MAP_SIZES[name]
        src=maps[name]
        dest[name]=cur
        data[cur:cur+size]=data[src:src+size]
        if bytes(data[cur:cur+size]) != bytes(data[src:src+size]):
            raise PBError(f"Copy verification failed: {name}")
        cur += size
    return dest,base,total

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
    rel=address-0xFD00
    if rel < 0 or rel % 2:
        raise PBError(f"Trigger 0x{address:06X} is not in the C167 FDxx bit window")
    q=rel//2
    if not 0 <= q <= 0xFF:
        raise PBError(f"Trigger bit address outside C167 bit window: 0x{address:06X}")
    return q

def _single_bit(mask:int)->int:
    if mask <= 0 or (mask & (mask-1)):
        raise PBError(f"Activation mask 0x{mask:X} is not a single bit")
    bit=mask.bit_length()-1
    if bit > 15:
        raise PBError(f"Activation bit {bit} exceeds 16-bit trigger word")
    return bit

def _calls_operand(code_cave:int)->bytes:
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
        self.fix.append((pos,label))
    def finish(self):
        for pos,label in self.fix:
            if label not in self.labels: raise PBError(f"Missing runtime label: {label}")
            delta=self.labels[label]-(pos+4)
            if delta % 2: raise PBError(f"Unaligned C167 branch to {label}")
            words=delta//2
            if not -128 <= words <= 127:
                raise PBError(f"C167 branch to {label} out of range")
            self.b[pos+2]=words & 0xFF
        return bytes(self.b)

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
    return (addr + 0x800000) & 0xFFFF

def _build_kfzwmn_wrapper(trigger:EcuEntry, ori:int, pb:int)->bytes:
    # Stock instruction at the hook is MOV R4,#logical_Z. Wrapper reproduces it.
    if (ori & ~0xFFFF) != (pb & ~0xFFFF):
        raise PBError("KFZWMN P&B copy must be in the same 64 KiB segment as ORI")
    bit=_single_bit(trigger.mask)
    a=_C167Builder()
    a.jbit(True,trigger.address,bit,"pb")
    _emit_mov_imm(a,R4,_logical_near(ori))
    _emit_rets(a)
    a.label("pb")
    _emit_mov_imm(a,R4,_logical_near(pb))
    _emit_rets(a)
    return _pad16(a.finish())

def _build_lookup_wrapper(trigger:EcuEntry, pb:int, stock_call:bytes)->bytes:
    # Same selector contract used by the working MultiMap implementation:
    # OFF -> preserve the stock, already-prepared R12/R13 and execute stock CALLS.
    # ON  -> replace only R12/R13 with the copied P&B Z pointer, leaving all
    #        other live interpolation inputs untouched, then execute the SAME
    #        Bosch lookup CALLS.
    bit=_single_bit(trigger.mask)
    a=_C167Builder()
    a.jbit(True,trigger.address,bit,"pb")
    _emit_call_raw(a,stock_call)
    _emit_rets(a)
    a.label("pb")
    _,dpp,op=_flash_operand(pb)
    _emit_mov_imm(a,R12,op)
    _emit_mov_imm(a,R13,dpp)
    _emit_call_raw(a,stock_call)
    _emit_rets(a)
    return _pad16(a.finish())

def _locate_kfzwmn_hook(binary:bytes,z:int):
    header=z-30; y=z-28; x=z-12
    sig=(
        b"\xE6\xF4"+_le16(_logical_near(z))+
        b"\x88\x40"+
        b"\xC2\xFC"+_le16(_logical_near(header))+
        b"\xE6\xFD"+_le16(_logical_near(y))+
        b"\xC2\xFE"+_le16(_logical_near(header+1))+
        b"\xE6\xFF"+_le16(_logical_near(x))
    )
    hits=[]; p=0
    while True:
        q=binary.find(sig,p)
        if q<0: break
        # Require the following stock CALLS + ADD instruction shape.
        if q+len(sig)+6 <= len(binary) and binary[q+len(sig)]==0xDA:
            hits.append(q)
        p=q+1
    if len(hits)!=1:
        raise PBError(f"KFZWMN: expected 1 structural access site, found {len(hits)}")
    hook=hits[0]
    original=bytes(binary[hook:hook+4])
    expected=b"\xE6\xF4"+_le16(_logical_near(z))
    if original!=expected:
        raise PBError(f"KFZWMN hook validation failed at 0x{hook:06X}")
    return hook,original

def _locate_lookup_call(binary:bytes,z:int,name:str):
    """Locate the Bosch lookup call that actually belongs to Z at *z*.

    Do not accept merely "MOV R12,<offset> ... first CALLS nearby".  The
    switched selector relies on the same R12/R13 pointer contract as the
    working MultiMap LDR selectors, therefore both halves of the flash
    pointer must match the detected map before the CALLS is considered valid.
    """
    _,dpp,op=_flash_operand(z)
    mov_r12=b"\xE6\xFC"+_le16(op)
    mov_r13=b"\xE6\xFD"+_le16(dpp)

    valid=[]
    p=0
    while True:
        ref=binary.find(mov_r12,p)
        if ref < 0:
            break
        p=ref+1

        # The normal Bosch setup prepares R12/R13 and additional live lookup
        # inputs before CALLS. Keep the window deliberately short so another
        # unrelated lookup cannot be captured.
        end=min(len(binary),ref+36)
        r13=binary.find(mov_r13,ref+4,end)
        if r13 < 0:
            continue

        cp=binary.find(b"\xDA",r13+4,end)
        if cp < 0 or cp+4 > len(binary):
            continue

        stock=bytes(binary[cp:cp+4])
        # CALLS is four bytes on C167.  Reject obviously malformed candidates.
        if stock[0] != 0xDA:
            continue
        valid.append((ref,cp,stock))

    # De-duplicate candidates in case overlapping scans found the same CALLS.
    uniq=[]
    seen=set()
    for item in valid:
        if item[1] not in seen:
            uniq.append(item)
            seen.add(item[1])

    if len(uniq)!=1:
        details=", ".join(f"0x{x[1]:06X}" for x in uniq) or "none"
        raise PBError(
            f"{name}: expected exactly 1 R12/R13 validated lookup site, "
            f"found {len(uniq)} ({details})"
        )
    return uniq[0]

def _find_code_cave(data:bytes|bytearray,size:int):
    # Prefer known unused upper flash code/calibration area, but verify FF.
    for start,end in ((0xB0000,0xC0000),(0xA0000,0xB0000),(0xC0000,0x100000)):
        p=find_ff_hole(data,size,start,end,alignment=16)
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
    cave=_find_code_cave(data,total)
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


def generate_xdf(output:Path,maps:dict[str,int],copy:dict[str,int]|None):
    """Generate a complete TunerPro XDF 1.80 paired with the actual BIN layout."""
    key=(maps["KFZWMN"],maps["KFNWEGM"],maps["KFTVSA"],maps["KFTVSAKAT"])
    if key not in AXIS_PROFILES:
        raise PBError(
            "No embedded XDF axis profile for detected map layout: " +
            ", ".join(f"0x{x:06X}" for x in key)
        )
    meta=AXIS_PROFILES[key]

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
    wine=shutil.which("wine")
    if not wine:
        return None, "wine not found"
    csok=raw_bin.with_name(raw_bin.stem+"_CSOK.bin")
    if csok.exists():
        csok.unlink()
    cmd=[wine,str(tool),raw_bin.name,csok.name]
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
    print("  [2] Rear Window Heater")
    print()
    while True:
        choice = input("Choice: ").strip()
        a = {"1":"always", "2":"rear"}.get(choice)
        if a:
            label = {"always":"ALWAYS ACTIVE", "rear":"REAR WINDOW HEATER"}[a]
            print()
            ok(f"Activation selected: {label}")
            return a
        err("Invalid activation selection")

def main():
    ap=argparse.ArgumentParser()
    ap.add_argument("input",type=Path)
    ap.add_argument("--ecu",type=Path)
    ap.add_argument("-p","--profile",choices=PROFILES)
    ap.add_argument("-a","--activation",choices=("always","rear"))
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
    if activation not in ("always", "rear"):
        raise PBError(f"Unsupported activation mode: {activation}")
    act_short={"always":"ALWAYS ACTIVE","rear":"REAR WINDOW HEATER"}[activation]
    if args.activation:
        ok(f"Activation selected: {act_short}")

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
        entries=parse_ecu(ecu_path)
        trigger=resolve_trigger(entries,activation)

    data=bytearray(original)
    copy=None
    changed=0
    base=None
    total=0

    if activation!="always":
        section("FREE SPACE SEARCH")
        ok("Searching for safe free flash area...")
        copy,base,total=build_bank(data,maps)
        available=contiguous_ff_available(original,base)
        ok("Free area found.")
        print()
        print(f"       Start          : 0x{base:06X}")
        print(f"       End            : 0x{base+available-1:06X}")
        print(f"       Available      : {available} bytes")
        print()
        ok("Area verified as unused.")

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
        can_source="Clima1"
        print(f"Activation      : {act_short}")
        print(f"Variable        : {trigger.name}")
        print(f"RAM address     : 0x{trigger.address:06X}")
        print(f"Data size       : {trigger.size*8}-bit")
        print(f"Bit mask        : 0x{trigger.mask:04X}")
        print(f"CAN source      : {can_source}")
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

    # Generate XDF silently: it is an output artifact, not a normal console section.
    suffix=f"POPS_{profile.name}_{'REAR' if activation=='rear' else 'ALWAYS'}"
    out=inp.with_name(f"{inp.stem}_{suffix}.bin")
    xdf_base=out
    xdf=generate_xdf(xdf_base,maps,copy)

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
        off_label="REAR WINDOW HEATER OFF"
        on_label ="REAR WINDOW HEATER ON"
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
    out.write_bytes(data)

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
