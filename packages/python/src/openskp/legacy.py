"""Legacy (classic MFC) SketchUp ``.skp`` parser — SketchUp 3 to 2020 era.

Pre-2021 ``.skp`` files are not VFF/ZIP containers: after the same UTF-16
header records, the body is **one uncompressed MFC ``CArchive`` object
stream** with a single global 1-based store map.  This module walks that
stream and adapts the result to the same dict shape that
:func:`openskp._core.full_parse` returns for VFF files, so
:class:`openskp.SkpFile` handles both eras transparently.

The decoding below was established by clean-room reverse engineering of
real SketchUp 2016/2017/2018 files, cross-validated against the same
models re-saved as VFF by SketchUp (exact face/edge counts, total area
and bounding box parity).  Where the walk logic matches the public 2017
format notes it follows them; several details were found to differ in
real files and follow the bytes instead:

* ``CEdge``: the two vertex pointers come **before** the curve pointer.
* ``CLoop``: two flag bytes follow the preamble.
* ``CEdgeUse``: has a standard entity preamble.
* ``CFace``: the back-material u16 comes right after the loops, and is
  followed by one redundant edge back-ref word per edge that was
  first-serialized inside this face's loops (push/pulled faces).
* ``CMaterial``: solid tail is ``opacity:f64 + use_opacity:u8`` — the
  trailing byte gates the opacity exactly like VFF's ``useTrans``.
* v2016 (``CEntity`` schema 3) has **no persistent-id mask** in entity
  preambles; 2017+ (schema 5) stores mask + pid bytes.
* The definition-list header's object pointer references the **active**
  layer (usually, but not always, the default layer).

Version-specific byte counts (v16 vs v17/v18) are keyed off the header
version string.
"""

from __future__ import annotations

import logging
import math
import re
import struct
import time
from typing import Any, Dict, Optional

from ._blank_document import (
    AttrByte,
    AttrColor,
    AttrFloat,
    AttrShort,
    Length,
    Point3d,
    Timestamp,
    Vector3d,
)
from .errors import SkpParseError
from ._core import (
    guid_from_windows_bytes as _guid_from_windows_bytes,
    transform_point as _transform_point,
)

logger = logging.getLogger("openskp.legacy")

# Mirrors _core._PROGRESS_INTERVAL - coarse enough to cost nothing on
# files with 100k+ component definitions.
_PROGRESS_INTERVAL = 500
_MAX_LEGACY_DEPTH = 64


class LegacyParseError(ValueError):
    """A structural error while walking the legacy archive."""


_STR_MARKER = b'\xff\xfe\xff'


class _R:
    """Byte cursor."""

    def __init__(self, data: bytes, pos: int = 0):
        self.data = data
        self.pos = pos

    def u8(self) -> int:
        v = self.data[self.pos]
        self.pos += 1
        return v

    def u16(self) -> int:
        v = struct.unpack_from('<H', self.data, self.pos)[0]
        self.pos += 2
        return v

    def u32(self) -> int:
        v = struct.unpack_from('<I', self.data, self.pos)[0]
        self.pos += 4
        return v

    def f64(self) -> float:
        v = struct.unpack_from('<d', self.data, self.pos)[0]
        self.pos += 8
        return v

    def f64s(self, n: int):
        v = struct.unpack_from('<%dd' % n, self.data, self.pos)
        self.pos += 8 * n
        return v

    def raw(self, n: int) -> bytes:
        if n < 0 or self.pos + n > len(self.data):
            raise LegacyParseError(f"unexpected end of data {self.ctx()}")
        v = self.data[self.pos:self.pos + n]
        self.pos += n
        return v

    def peek(self, n: int) -> bytes:
        return self.data[self.pos:self.pos + n]

    def peek_u16(self) -> int:
        return struct.unpack_from('<H', self.data, self.pos)[0]

    def utf16(self) -> str:
        if self.peek(3) != _STR_MARKER:
            raise LegacyParseError(f"expected a string record {self.ctx()}")
        self.pos += 3
        n = self.u8()
        if n == 0xFF:
            n = self.u16()
            if n == 0xFFFF:
                n = self.u32()
        return self.raw(2 * n).decode('utf-16-le', errors='replace')

    def ctx(self, back: int = 16, fwd: int = 32) -> str:
        p = self.pos
        return (f"@{p:#x}: …{self.data[max(0, p - back):p].hex(' ')} | "
                f"{self.data[p:p + fwd].hex(' ')}…")


class _Archive:
    """MFC CArchive store-map bookkeeping and object-graph walk."""

    def __init__(self, data: bytes, ver: int):
        self.data = data
        self.ver = ver                # SketchUp major version (16/17/18…)
        self.has_pid = ver >= 17      # CEntity schema 5 stores pid masks
        self.r = _R(data)
        self.slots: Dict[int, tuple] = {}    # slot -> ('class'|'obj', name, value)
        self.class_slot: Dict[str, int] = {}
        self.first_class_slot: Dict[str, int] = {}   # slot of the class record, as written
        self.class_schema: Dict[str, int] = {}
        self.current_class: Optional[str] = None  # class of the object being read
        self.current_obj_slot: Optional[int] = None
        self.pids: Dict[int, int] = {}
        self.next_slot = 0
        self.walk_base = 0            # slots below this are unwalked pre-model
        self.walk_start = 0           # byte offset where the model walk starts
        self.readers: Dict[str, Any] = {}
        self.current_loop: Optional[int] = None
        self.in_entity_list = False
        self._as_item = False
        self.seen_line_style = False  # a CCustomLineStyle has been read
        self.layer_slots: set = set()  # slots of CLayer records in the layer table
        # Burned store-map indices (see _read_edgeuse): the writer maps an
        # annotation's connection points into the store map WITHOUT writing
        # bytes, so file back-references beyond each burn run ahead of the
        # walker's numbering. Registrations always stay at WALKER indices —
        # no captured slot ever goes stale — and _backref translates file
        # references through the burn bands instead. ``burns`` holds
        # (file_band_start, width) per event; ``cum_delta`` their total;
        # ``annot_watermark`` the walker slot right after the last
        # annotation record — the only place a band can start.
        self.burns: list = []
        self.cum_delta = 0
        self.annot_watermark: Optional[int] = None
        self.burn_stack: list = []    # per-entity-list burned-item credits
        # Set when the root list stopped at a record it couldn't read, and how
        # many of its declared entities that left out (see
        # SkpModel.unread_root_entities).
        self.root_stopped_early: bool = False
        self.unread_root_entities: int = 0
        # per-entity-list instances an annotation's path wrote in full (see
        # _path_ref) that the list has not listed yet, slot -> None in order
        self.inline_stack: list = []
        self.depth: int = 0
        # Lightweight byte-footprint counters for health_report() (#826)
        self.attr_dict_stats = {}
        self.dib_bytes: int = 0
        self._total_def_bytes: int = 0
        self._total_attr_bytes: int = 0
        self.root_bytes: int = 0

    def alloc(self, entry) -> int:
        s = self.next_slot
        self.slots[s] = entry
        self.next_slot += 1
        return s

    def read_object(self, r: _R, expect: Optional[str] = None):
        tag = r.u16()
        if tag == 0:
            return None, None, None
        if tag == 0x7FFF:                      # big-tag escape
            big = r.u32()
            if big & 0x80000000:
                return self._new_of_class(r, big & 0x7FFFFFFF, expect)
            return self._backref(big, r)
        if tag == 0xFFFF:                      # new class
            schema = r.u16()
            namelen = r.u16()
            if namelen > 40:
                raise LegacyParseError(f"implausible class name length {r.ctx()}")
            name = r.raw(namelen).decode('ascii')
            self.alloc(('class', name, schema))
            self.class_slot[name] = self.next_slot - 1
            self.first_class_slot.setdefault(name, self.next_slot - 1)
            self.class_schema[name] = schema
            return self._new_obj(r, name)
        if tag & 0x8000:                       # class ref -> new object
            return self._new_of_class(r, tag & 0x7FFF, expect)
        return self._backref(tag, r)           # object back-ref

    def _new_of_class(self, r, cslot, expect):
        ent = self.slots.get(cslot)
        if ent is None:
            if expect is None:
                raise LegacyParseError(f"class-ref to unknown slot {cslot} {r.ctx()}")
            # a class defined in the unwalked pre-model region: learn it
            # from context
            self.slots[cslot] = ('class', expect, None)
            self.class_slot[expect] = cslot
            ent = self.slots[cslot]
        if ent[0] != 'class':
            raise LegacyParseError(
                f"class-ref to non-class slot {cslot} ({ent[1]}) {r.ctx()}")
        return self._new_obj(r, ent[1])

    def _new_obj(self, r, name):
        if self.depth >= _MAX_LEGACY_DEPTH:
            raise SkpParseError(
                f"legacy archive object nesting exceeds maximum depth ({_MAX_LEGACY_DEPTH})",
                stage="legacy_walk",
                offset=r.pos,
            )
        self._as_item = self.in_entity_list
        self.in_entity_list = False
        slot = self.alloc(('obj', name, None))
        reader = self.readers.get(name)
        if reader is None:
            raise LegacyParseError(f"no reader for class {name} {r.ctx()}")
        prev_class = self.current_class
        prev_slot = self.current_obj_slot
        self.current_class = name
        self.current_obj_slot = slot
        self.depth += 1
        try:
            value = reader(self, r)
        finally:
            self.depth -= 1
            self.current_class = prev_class
            self.current_obj_slot = prev_slot
        self.slots[slot] = ('obj', name, value)
        if name in ('CDimensionLinear', 'CText'):
            self.annot_watermark = self.next_slot
        return slot, name, value

    def _translate_ref(self, slot):
        """Map a FILE store-map index to the walker's numbering through the
        burn bands. Returns the walker slot, or ``None`` when the reference
        points INTO a band (a phantom, never-serialized connection point)."""
        offset = 0
        for start, width in self.burns:
            if slot < start:
                break
            if slot < start + width:
                return None
            offset += width
        return slot - offset

    def resolve_entity_pid(self, file_slot: int) -> Optional[int]:
        walker = (self._translate_ref(file_slot)
                  if self.burns and file_slot >= self.burns[0][0]
                  else file_slot)
        if walker is None:
            return None
        ent = self.slots.get(walker)
        if ent is None or ent[0] != 'obj':
            return None
        pid = self.pids.get(walker, 0)
        return pid if pid else None

    def _backref(self, slot, r):
        if self.burns and slot >= self.burns[0][0]:
            walker = self._translate_ref(slot)
            if walker is None:
                # a phantom (burned) connection-point index — annotation
                # metadata only; nothing was ever serialized for it
                return slot, 'reserved', None
            slot = walker
        ent = self.slots.get(slot)
        if ent is None:
            if slot < self.walk_base:
                # opaque reference into the unwalked pre-model region
                # (style-region entities, image dibs, …)
                return slot, 'premodel', None
            raise LegacyParseError(f"back-ref to unwalked slot {slot} {r.ctx()}")
        if ent[0] == 'class':
            raise LegacyParseError(f"back-ref to class slot {slot} {r.ctx()}")
        return slot, ent[1], ent[2]

    # 0xffff CLayer, a class-ref to a CLayer already in class_slot, or —
    # when ``unmatched_class_ref`` — any short 0x8000 class-ref. The last
    # form is only for the throwaway slot-base probe, which numbers from
    # 1<<20 so the file's 0x8000|real_slot will not match class_slot.
    def _clayer_record_at(self, at: int, unmatched_class_ref: bool = False) -> bool:
        if at + 2 > len(self.data):
            return False
        tag = struct.unpack_from('<H', self.data, at)[0]
        if (tag == 0xFFFF and at + 12 <= len(self.data)
                and struct.unpack_from('<H', self.data, at + 4)[0] == 6
                and self.data[at + 6:at + 12] == b'CLayer'):
            return True
        lay_cs = self.class_slot.get('CLayer')
        if lay_cs is not None and _is_class_ref(self.data, at, lay_cs):
            return True
        if unmatched_class_ref:
            if (tag & 0x8000) != 0 and tag != 0xFFFF:
                return True
            if tag == 0x7FFF and at + 6 <= len(self.data):
                return (struct.unpack_from('<I', self.data, at + 2)[0] & 0x80000000) != 0
        return False

    # A tag may point at a line style right after its 21-byte tail: nothing
    # (u16 0) for a plain tag, the style written in full on first use (a new
    # CCustomLineStyle class record, or a class-ref once the class is known),
    # or a back-ref to the style object a previous tag already wrote. Only
    # these forms are consumed; everything else is left for the callers below.
    #
    # The slot-base probe (single- and no-material files) numbers from 1<<20,
    # so the file's own class-refs and back-refs cannot be looked up there:
    # a class-ref is matched through its distance from the CLayer class-ref
    # (the same in both numberings), and once a style has been read, any
    # other plain object ref at this position is the style's back-ref.
    def _read_clayer_line_style(self, r: _R) -> str:
        if r.pos + 2 > len(self.data):
            return ''
        tag = r.peek_u16()
        cls = 'CCustomLineStyle'
        probing = self.walk_base >= (1 << 20)

        def _matches_cls_slot(ref_slot: int) -> bool:
            cs = self.class_slot.get(cls)
            if cs is None:
                return False
            if probing:
                cs0 = self.first_class_slot.get(cls)
                lay = self.class_slot.get('CLayer')
                lay0 = self.first_class_slot.get('CLayer')
                if cs0 is not None and cs == cs0 and lay is not None and lay0 is not None:
                    cs += lay - lay0
            return cs == ref_slot

        def _matches_obj_slot(obj_slot: int) -> bool:
            if probing:
                return self.seen_line_style
            slot = (self._translate_ref(obj_slot)
                    if self.burns and obj_slot >= self.burns[0][0]
                    else obj_slot)
            if slot is None:
                return False
            ent = self.slots.get(slot)
            return ent is not None and ent[0] == 'obj' and ent[1] == cls

        if tag == 0xFFFF:
            at = r.pos + 4
            if (self.data[at:at + 2] != struct.pack('<H', len(cls))
                    or self.data[at + 2:at + 2 + len(cls)] != cls.encode('ascii')):
                return ''
        elif tag == 0:
            return ''
        elif tag == 0x7FFF:
            if r.pos + 6 > len(self.data):
                return ''
            big = struct.unpack_from('<I', self.data, r.pos + 2)[0]
            if big & 0x80000000:
                if not _matches_cls_slot(big & 0x7FFFFFFF):
                    return ''
            elif not _matches_obj_slot(big):
                return ''
        elif tag & 0x8000:
            if not _matches_cls_slot(tag & 0x7FFF):
                return ''
        elif not _matches_obj_slot(tag):
            return ''
        _, _, val = self.read_object(r, expect=cls)
        return val['name'] if isinstance(val, dict) and val.get('name') else ''

    # Colour CLayer ends in a 21-byte tail. Some v18 zero-material files
    # (custom tag listed first, then Layer0) write 12 zero bytes + u32
    # after that, then another CLayer. Skip those 16 bytes only when they
    # precede a CLayer; leave a definition-list back-ref alone.
    def _skip_clayer_colour_ext(self, r: _R) -> None:
        pad, ext = 12, 16
        if r.pos + ext + 2 > len(self.data):
            return
        if any(self.data[r.pos + i] != 0 for i in range(pad)):
            return
        if self._clayer_record_at(r.pos + ext, True):
            r.pos += ext

    # v18 template Layer0 after a custom tag: <parent u16><active u16><dc
    # u32>. Consume parent only when both u16s are already CLayer objects.
    # A lone back-ref then a definition count (usual layout) stays put.
    def _skip_clayer_parent_ref(self, r: _R, self_slot: Optional[int]) -> None:
        if r.pos + 4 > len(self.data) or self_slot is None:
            return
        a = struct.unpack_from('<H', self.data, r.pos)[0]
        b = struct.unpack_from('<H', self.data, r.pos + 2)[0]
        if not a or (a & 0x8000) or a == 0x7FFF or a == self_slot:
            return
        if not b or (b & 0x8000) or b == 0x7FFF:
            return
        ea = self.slots.get(a)
        eb = self.slots.get(b)
        if ea is None or eb is None:
            return
        if ea[0] == 'class' or eb[0] == 'class':
            return
        if ea[1] != 'CLayer' or eb[1] != 'CLayer':
            return
        # <anchor u16><def_count u32><definition> is already the usual
        # layout: a def_count whose low u16 matches a CLayer slot is not a
        # parent back-ref.
        if r.pos + 6 < len(self.data) and _definition_starts_at(self, r.pos + 6):
            return
        r.pos += 2

    # Extra CLayer records past declared layer_count (v18: count=1 custom
    # tag, then Layer0). Skip null separators; stop at the definition-list
    # anchor. ``unmatched_class_ref`` only on the throwaway probe.
    def _collect_trailing_layers(self, r: _R, slots_out=None, layers_out=None,
                                 unmatched_class_ref: bool = False) -> None:
        while r.pos + 2 <= len(self.data):
            tag = r.peek_u16()
            if tag == 0:
                r.pos += 2
                continue
            if not self._clayer_record_at(r.pos, unmatched_class_ref):
                break
            s, _, v = self.read_object(r, expect='CLayer')
            if v is not None:
                if slots_out is not None:
                    slots_out.append(s)
                if layers_out is not None:
                    layers_out.append((s, v))


def _plausible_list_tag(ar, data, at) -> bool:
    """True when the u16 at ``at`` can legally start an object read: a
    null, an escape, a class definition, a class-ref to a KNOWN class, or
    an object back-ref within the allocated range."""
    if at + 2 > len(data):
        return False
    t = struct.unpack_from('<H', data, at)[0]
    if t in (0x0000, 0x7FFF, 0xFFFF):
        return True
    if t & 0x8000:
        ent = ar.slots.get(t & 0x7FFF)
        return ent is not None and ent[0] == 'class'
    return t < ar.next_slot


def _retry_count_after_v20_filler(r: _R, count_pos: int, limit: int, ar=None) -> Optional[int]:
    """SketchUp 2020 (v20) writes an extra, undocumented record ahead of some
    counts that v17 does not have, which leaves the reader a few bytes early
    and makes it read garbage as the count. The filler is an empty UTF-16
    string record followed by zero padding:

        <ff fe ff> <u8 0>        empty string
        <zero padding>           runs up to the real count

    Rather than hard-code an offset (the number of bytes before the marker
    differs per call site), locate the marker in the short window ahead,
    then take the first non-zero u32 that follows the padding. Only the
    EMPTY-string form counts as filler: a real string here would mean
    genuine data, and moving the cursor past it would corrupt the parse.

    This only ever runs after a count came back implausible (or zero), so
    files that were already parsing (v17, and the VFF path) never reach it.

    *count_pos* is the offset the count was read FROM (i.e. ``r.pos - 4``).

    *limit* is the caller's own plausibility ceiling for whatever count this
    is (e.g. 100,000 for a relationship count, 1,000,000 for a definition
    count) - required, not a shared internal default, since a candidate this
    function accepts is returned directly with no further check at most call
    sites. A single hardcoded ceiling here previously let a byte-garbage
    candidate between a tighter caller's real limit and that hardcoded value
    win the search over a better/correct candidate at a different offset,
    causing the caller's own downstream check to fail on an otherwise-valid
    file (found 2026-08-28, cross-language audit against TypeScript/.NET/
    Dart/C++, which always passed their own caller-specific limit through).

    Returns the corrected count, or ``None`` when this is not the v20 layout.
    """
    data = r.data
    marker_at = -1
    for i in range(count_pos, min(count_pos + 12, len(data) - 3)):
        if data[i:i + 3] == _STR_MARKER:
            marker_at = i
            break
    if marker_at < 0:
        return None
    if data[marker_at + 3] != 0:          # non-empty string: real data
        return None

    # Skip the zero padding that follows the empty string. The count's
    # LOW byte is usually the first non-zero byte after the padding — but
    # a count divisible by 256 (e.g. 4608 entities) has a zero low byte,
    # which the padding run swallows. Try the first non-zero byte and up
    # to three positions before it, taking the first candidate that is
    # plausible AND is followed by a legitimate list tag.
    at = marker_at + 4
    while at < len(data) and data[at] == 0:
        at += 1
    for back in range(0, 4):
        at2 = at - back
        if at2 < marker_at + 4 or at2 + 4 > len(data):
            continue
        count = struct.unpack_from('<I', data, at2)[0]
        if not (0 < count <= limit):
            continue
        if ar is not None and not _plausible_list_tag(ar, data, at2 + 4):
            continue
        r.pos = at2 + 4
        return count
    return None


def _v20_filler_before_empty_root(data: bytes, count_pos: int) -> Optional[int]:
    """The SketchUp 2020 layout of a model with NO component definitions AND no
    root entities. ``_retry_count_after_v20_filler`` cannot see it: behind the
    filler (an empty string record, then 13 bytes of padding) the only count is
    the ROOT entity count, and it is 0, which that search skips as "no count".

    Returns the offset of that root count (so the caller can put the cursor
    there and read the zero), or ``None`` when the bytes are not that layout:
    the empty string record has to sit within 12 bytes of *count_pos*, and the
    13 padding bytes and the count behind it have to be all zero.
    """
    for i in range(count_pos, min(count_pos + 12, len(data) - 3)):
        if data[i:i + 3] == _STR_MARKER:
            break
    else:
        return None
    if data[i + 3] != 0:                  # non-empty string: real data
        return None
    root_count_at = i + 4 + 13
    if root_count_at + 4 > len(data) or any(data[i + 3:root_count_at + 4]):
        return None
    return root_count_at


# ── shared record blocks ─────────────────────────────────────────────────

def _is_class_ref(data: bytes, p: int, slot: int) -> bool:
    """True when the bytes at *p* are an MFC class-ref to class *slot*.

    Mirrors both encodings that ``_Archive.read_object`` decodes: the short
    16-bit form ``0x8000|slot`` and, for slots at or past 0x7FFF, the
    big-tag escape ``0x7FFF`` followed by a u32 of ``0x80000000|slot``.
    ``slot == 0x7FFF`` is deliberately excluded from the short form even
    though it fits in 15 bits: ``0x8000 | 0x7FFF == 0xFFFF``, which
    ``read_object`` checks for "new class declaration" before it ever
    checks the class-ref high bit - a real encoder can never emit the
    short form for exactly that slot, so this predicate must not expect
    it either.
    """
    if slot < 0x7FFF:
        return (p + 2 <= len(data)
                and struct.unpack_from('<H', data, p)[0] == 0x8000 | slot)
    return (p + 6 <= len(data)
            and struct.unpack_from('<H', data, p)[0] == 0x7FFF
            and struct.unpack_from('<I', data, p + 2)[0] == 0x80000000 | slot)


def _preamble(ar, r):
    """Entity preamble: attribute pointer (+ pid mask/bytes on 2017+)."""
    slot, name, attrs = ar.read_object(r, expect='CAttributeContainer')
    pid = 0
    if ar.has_pid:
        mask = r.u8()
        for bit in range(8):
            if mask & (1 << bit):
                pid |= r.u8() << (8 * bit)
    if pid and ar.current_obj_slot is not None and ar.current_obj_slot not in ar.pids:
        ar.pids[ar.current_obj_slot] = pid
    return {'attrs': attrs, 'pid': pid, 'attrs_slot': slot}


# SketchUp 3 (header "{3.0.x}") predates several fields every later file
# carries. The differences below are gated on ``ar.ver < _FIRST_V4`` and were
# calibrated byte-by-byte on one real SketchUp-written V3 file (a synthetic
# model saved down through SketchUp's own version export) - not on a corpus -
# so they are exactly what that file proves and no more. SketchUp 4 needs
# none of them: a real V4 file already parses with the later layout.
_FIRST_V4 = 4

# The texture image became a first-class CDib object (store-map slot, entity
# preamble) in SketchUp 6. SketchUp 3, 4 and 5 write it as a bare inline
# subtype/length/bytes record straight after the material's flag word.
_FIRST_DIB_OBJECT = 6

# A tag's custom line style (CCustomLineStyle) first appears in SketchUp 2019,
# which writes its entity preamble twice; SketchUp 2020 and later write it once.
_FIRST_SINGLE_PREAMBLE_LINE_STYLE = 20

# First version whose instances and groups carry a name string (SketchUp 3 and
# 4 files have none; where the name is optional the reader checks for one).
_FIRST_NAMED_INSTANCE = 5


def _early_preamble(ar, r):
    """``_preamble`` for the entity types that carry NO attribute-container
    pointer in a SketchUp 3 file: vertex, loop, edge-use, curve, arc-curve,
    font, material, layer, thumbnail. (Edge, face, definition and instance
    still open with one.)"""
    if ar.ver < _FIRST_V4:
        return {'attrs': None, 'pid': 0}
    return _preamble(ar, r)


def _drawbase(ar, r):
    # SketchUp 3's draw block is 5 bytes, and they were identical for every
    # entity in the calibration file - painted and unpainted faces, edges,
    # groups - so nothing in them is decodable from what we have. Material
    # comes from the face's own pointer instead (see _read_face); report the
    # rest as unset rather than the meaningless 0x0100 / "hidden" the 8-byte
    # layout would read out of them.
    b = r.raw(5 if ar.ver < _FIRST_V4 else (7 if ar.ver < 5 else 8))
    # The layer field is normally a u16 id, but an entity can carry the
    # layer BY OBJECT instead (seen on real 2018 instances): a full
    # inline CLayer record on first use, an escaped back-ref to it on
    # later siblings. Layer ids never have the 0x8000 bit and never
    # equal 0x7FFF, so both object forms are unambiguous. (A 2-byte
    # back-ref would collide with the id space — not seen in any file;
    # by-object layers have only appeared in >32k-object archives where
    # refs escape anyway.)
    lay_cls = ar.class_slot.get('CLayer')
    tag = r.peek_u16()
    if lay_cls is not None and _is_class_ref(r.data, r.pos, lay_cls):
        ar.read_object(r, expect='CLayer')
        layer = 0                    # by-object layer: keep the default id
    elif tag == 0x7FFF:
        r.u16()
        big = r.u32()
        if big & 0x80000000:
            raise LegacyParseError(f"drawbase layer: unexpected class {r.ctx()}")
        slot = (ar._translate_ref(big)
                if ar.burns and big >= ar.burns[0][0]
                else big)
        # Escaped back-ref to a layer-table CLayer (slots >= 0x7FFF) keeps its
        # slot id so entities stay on their tag; a back-ref to an inline
        # by-object CLayer stays 0 (default layer).
        layer = slot if (slot is not None and slot in ar.layer_slots) else 0
    else:
        layer = r.u16()
    if ar.ver < _FIRST_V4:
        return {'mat': 0, 'hidden': 0, 'casts_shadows': 1, 'receives_shadows': 1, 'soft': 0, 'smooth': 0, 'layer': layer}
    return {'mat': struct.unpack_from('<H', b, 0)[0],
            'hidden': b[2], 'casts_shadows': b[3], 'receives_shadows': b[4],
            'soft': b[5], 'smooth': b[6],
            'layer': layer}


# ── entity readers ───────────────────────────────────────────────────────

def _read_vertex(ar, r):
    _early_preamble(ar, r)
    return {'k': 'vertex', 'xyz': r.f64s(3)}


def _read_edge(ar, r):
    _preamble(ar, r)
    db = _drawbase(ar, r)
    s1, n1, _ = ar.read_object(r, expect='CVertex')
    if n1 != 'CVertex':
        raise LegacyParseError(f"edge vertex pointer resolved to {n1} {r.ctx()}")
    s2, n2, _ = ar.read_object(r, expect='CVertex')
    if n2 != 'CVertex':
        raise LegacyParseError(f"edge vertex pointer resolved to {n2} {r.ctx()}")
    cs, cn, cv = ar.read_object(r)
    if cn not in (None, 'CCurve', 'CArcCurve'):
        raise LegacyParseError(f"edge curve pointer resolved to {cn} {r.ctx()}")
    # Keep the curve object's VALUE, not just its
    # slot. An arc's CArcCurve is serialized on first reference and every
    # later edge back-refs it, so the first edge of an arc carries the only
    # inline copy of the frame -- this third return value was thrown away
    # here, which is why ARC.SKP's arc decoded to a frame that nothing could
    # reach (the definition/root entity lists never contain the CArcCurve
    # itself, only the edges pointing at it).
    return {'k': 'edge', 'db': db, 'curve': cs, 'curve_value': cv,
            'v1': s1, 'v2': s2}


def _read_curve_v3_edges(ar, r):
    """SketchUp 3 ``CCurve`` / ``CArcCurve`` records begin with two ``CEdge``
    object pointers (the curve's first and last edge; the last edge has not
    been seen yet and is serialized inline here, consuming store-map slots)."""
    for _ in range(2):
        _, en, _ = ar.read_object(r, expect='CEdge')
        if en not in (None, 'CEdge'):
            raise LegacyParseError(f"curve edge pointer resolved to {en} {r.ctx()}")


def _read_curve(ar, r):
    _early_preamble(ar, r)
    if ar.ver < _FIRST_V4:
        _read_curve_v3_edges(ar, r)
    r.u8()
    n = r.u32()
    return {'k': 'curve', 'n': n}


def _read_arccurve(ar, r):
    """``CArcCurve`` (schema 3) - a Curve that is one analytic arc.

    The 14 doubles below used to be read and
    thrown away (``r.f64s(14)`` with no binding), so every arc in a classic
    file arrived downstream as its tessellated chords and nothing else.

    Layout, decoded against the COLLADA oracle in
    ``hew3d/openskp``'s ``corpus/2017/arc.skp`` + ``arc.dae`` (SketchUp
    17.3.116's own export of the same file, an independent reading):

        center[3], normal[3], x_axis[3], start_angle, end_angle, y_axis[3]

    with the curve being ``P(t) = center + cos(t)*x_axis + sin(t)*y_axis``
    for ``t`` from ``start_angle`` to ``end_angle``. ``x_axis``/``y_axis``
    are the parameterisation vectors - for a circle they are perpendicular
    and both of length R, but they need not be: a SketchUp arc that has been
    non-uniformly scaled keeps its arc identity and stores an affine image of
    the circle, where ``|x_axis| != |y_axis|`` and the two are not
    perpendicular (measured on ``gondola_v20.skp``: 105.25 vs 56.51 inches at
    106 degrees). ``normal`` is then ``normalize(x_axis cross y_axis)``, not
    the other way round - that relation held to 0.0 on all 17 circular
    records in the corpus and to 1e-17 on the elliptical ones.

    A full circle stores ``start_angle == end_angle`` (circle.skp: 0, 0);
    a semicircle stores (0, pi) (arc.skp), a quarter (0, pi/2)
    (create_reference/arc.skp).

    Same field names as skppy's ``ArcGeometry`` (skppy/parser/entities.py,
    ``_parse_radial_dimensions``), which decodes the identical 14 doubles
    from a radial dimension's inline arc - two implementations, one layout.

    Only schema 3 is decoded; there is no pre-2015 arc in the corpus to
    validate schema 2 against and a changed layout must not be guessed at.
    """
    _early_preamble(ar, r)
    if ar.ver < _FIRST_V4:
        _read_curve_v3_edges(ar, r)
    r.raw(5)
    v = r.f64s(14)
    return {'k': 'arccurve', 'params': {
        'center': tuple(v[0:3]), 'normal': tuple(v[3:6]),
        'x_axis': tuple(v[6:9]),
        'start_angle': v[9], 'end_angle': v[10],
        'y_axis': tuple(v[11:14]),
    }}


def _register_burn(ar, delta):
    """Record that the writer burned ``delta`` store-map indices without
    serializing any bytes for them.

    SketchUp maps an annotation's connection-point objects into the MFC
    store map (CArchive::MapObject) when a dimension or leader text is
    attached to geometry — each mapping consumes an index, but nothing is
    written to the stream, so the file's later back-references run ahead
    of a byte-exact walk. The band starts right after the last annotation
    record (in FILE numbering); registrations never move — _backref
    translates file references through the recorded bands instead, so no
    slot value captured anywhere can go stale."""
    ar.burns.append((ar.annot_watermark + ar.cum_delta, delta))
    ar.cum_delta += delta
    ar.annot_watermark = None
    # each burn event corresponds to ONE phantom top-level entity that the
    # entity list's declared count includes but the stream never carries —
    # credit it so the list doesn't run past its real end
    if ar.burn_stack:
        ar.burn_stack[-1] += 1


def _read_edgeuse(ar, r):
    _early_preamble(ar, r)
    es, _, _ = ar.read_object(r, expect='CEdge')
    sense = r.u8()
    # parent-loop back-ref: the alignment oracle. Read as a RAW file index
    # — after annotations the claimed index can sit AHEAD of the walker's
    # numbering (burned MapObject indices, see _register_burn), which is a
    # correction signal, not a mis-parse.
    p0 = r.pos
    tag = r.u16()
    if tag == 0x7FFF:
        ps = r.u32()
        if ps & 0x80000000:
            raise LegacyParseError(f"edge-use parent is a new object {r.ctx()}")
    elif tag == 0xFFFF or tag & 0x8000:
        raise LegacyParseError(f"edge-use parent is a new object {r.ctx()}")
    else:
        ps = tag if tag else None
    expected = (ar.current_loop + ar.cum_delta
                if ar.current_loop is not None else None)
    if ps != expected:
        delta = (ps - expected
                 if isinstance(ps, int) and expected is not None else 0)
        if 0 < delta <= 4096 and ar.annot_watermark is not None:
            _register_burn(ar, delta)
        else:
            r.pos = p0
            raise LegacyParseError(
                f"edge-use parent slot {ps} != current loop {expected} {r.ctx()}")
    return {'k': 'edgeuse', 'edge': es, 'sense': sense}


def _read_loop(ar, r):
    my_slot = ar.next_slot - 1
    prev = ar.current_loop
    ar.current_loop = my_slot
    _early_preamble(ar, r)
    r.raw(2)                         # 2 flag bytes
    uses = []
    while True:
        if r.peek_u16() == 0:
            r.pos += 2
            break
        _, _, v = ar.read_object(r, expect='CEdgeUse')
        uses.append(v)
    ar.current_loop = prev
    return {'k': 'loop', 'uses': uses}


def _read_face(ar, r):
    pre = _preamble(ar, r)
    db = _drawbase(ar, r)
    attrs = pre['attrs']
    if (ar.ver < _FIRST_V4 and isinstance(attrs, dict)
            and attrs.get('k') == 'material'):
        # SketchUp 3: the pointer that opens a face is its FRONT MATERIAL
        # (null for an unpainted face), not an attribute container.
        db['mat'] = pre['attrs_slot']
        attrs = None
    plane = r.f64s(4)
    nloops = r.u32()
    if nloops > 10000:
        raise LegacyParseError(f"implausible loop count {nloops} {r.ctx()}")
    loops = []
    for _ in range(nloops):
        _, _, v = ar.read_object(r, expect='CLoop')
        loops.append(v)
    # NOTE: edges first inlined inside this face's loops appear right after
    # the back-material word as redundant back-ref LIST ITEMS (they carry
    # the edges' entity-list entries) — the list loop consumes them.
    back_mat = r.u16()
    return {'k': 'face', 'db': db, 'plane': plane, 'loops': loops,
            'back_mat': back_mat, 'attrs': attrs}


def _read_attr_container(ar, r):
    _preamble(ar, r)
    children = []
    while True:
        if r.peek_u16() == 0:
            r.pos += 2
            break
        _, n, v = ar.read_object(r, expect='CAttributeNamed')
        children.append((n, v))
    return {'k': 'attrs', 'children': children}


def _read_attr_named(ar, r):
    start_pos = r.pos
    nested_before = ar._total_attr_bytes
    pre = _preamble(ar, r)
    r.raw(4)
    dictname = r.utf16()

    def read_typed(t, depth=0):
        if t == 0x00:
            return None
        if t == 0x02:
            return AttrByte(r.u8())
        if t == 0x03:
            return AttrShort(struct.unpack('<h', r.raw(2))[0])
        if t == 0x04:
            return struct.unpack('<i', r.raw(4))[0]
        if t == 0x05:
            return AttrFloat(struct.unpack('<f', r.raw(4))[0])
        if t == 0x06:
            return r.f64()
        if t == 0x07:
            return bool(r.u8())
        if t == 0x08:
            return AttrColor(*r.raw(4))
        if t == 0x09:
            return Timestamp(r.u32())  # time_t
        if t == 0x0A:
            return r.utf16()
        if t == 0x0C:
            return Length(r.f64())     # Length (a double, inches)
        if t == 0x0B:
            if depth >= _MAX_LEGACY_DEPTH:
                raise SkpParseError(
                    f"legacy attribute array nesting exceeds maximum depth ({_MAX_LEGACY_DEPTH})",
                    stage="legacy_walk",
                    offset=r.pos,
                )
            n = r.u32()
            if n > 100000:
                raise LegacyParseError(f"implausible attr array count {r.ctx()}")
            return [read_typed(r.u8(), depth + 1) for _ in range(n)]
        if t == 0x11:
            return Point3d(*r.f64s(3))   # 3D point (Geom::Point3d)
        if t == 0x12:
            return Vector3d(*r.f64s(3))  # 3D vector (Geom::Vector3d)
        raise LegacyParseError(f"unknown attribute value type {t:#x} {r.ctx()}")

    entries = {}
    while True:
        key = r.utf16()
        if key == '':
            break
        entries[key] = read_typed(r.u8())
    # CAttributeNamed's own trailing u32 (seen zero on every real file
    # checked) is a v7+ addition - a real SketchUp 6 file ends the record
    # at the empty-key terminator with no trailer at all. Reading it
    # unconditionally eats 4 bytes that belong to the START of whatever
    # follows (a sibling entity's own tag), which doesn't raise here - it
    # just hands a corrupted tag to the walker a few reads later, surfacing
    # as an unrelated "back-ref to unwalked slot" deep in the object graph
    # (openskp#284's V6 signature). CAttributeNamed's class is always
    # learned from the unwalked pre-model region (see _new_of_class), so
    # its own schema is never observed and can't gate this - the file's
    # own version number is the only signal available, same as the
    # instance GUID gate below.
    if ar.ver >= 7:
        r.u32()
    gross = r.pos - start_pos
    nested = ar._total_attr_bytes - nested_before
    exclusive = max(0, gross - nested)
    ar._total_attr_bytes += exclusive
    slot_stats = ar.attr_dict_stats.get(dictname)
    if slot_stats is None:
        ar.attr_dict_stats[dictname] = [1, len(entries), exclusive]
    else:
        slot_stats[0] += 1
        slot_stats[1] += len(entries)
        slot_stats[2] += exclusive
    res_d = {'k': 'dict', 'name': dictname, 'entries': entries}
    if pre.get('attrs') is not None:
        res_d['sub_attrs'] = pre['attrs']
    return res_d


def _read_layer(ar, r):
    pre = _early_preamble(ar, r)
    name = r.utf16()
    mid = bytearray()
    while len(mid) < 8 and r.peek(3) != _STR_MARKER:
        mid.append(r.u8())           # flags: 3 bytes on v16, 4 on v17+
    r.utf16()                        # internal name ("Layer_<name>")
    flags = r.u16()
    if flags & 0x00FF:
        # Colour-by-layer with a TEXTURED material: instead of the flat
        # RGBA, the layer embeds the same texture block a CMaterial
        # carries (SketchUp Pro assigns full materials to layers). Low
        # byte of the flag word set = textured; a plain colour layer has
        # 0 there (its high byte carries an unrelated flag, so the word
        # as a whole is non-zero either way).
        tex = _texture_block(ar, r)
        r.raw(4)                     # trailing u32
        line_style = ar._read_clayer_line_style(r)
        ar._skip_clayer_parent_ref(r, ar.current_obj_slot)
        res_l = {'k': 'layer', 'name': name, 'hidden': mid[0] if mid else 0,
                 'rgba': tex['rgba'], 'line_style': line_style,
                 'tex_file': tex.get('tex_file', ''), 'attrs': pre.get('attrs')}
        if tex.get('tex_attrs') is not None:
            res_l['tex_attrs'] = tex['tex_attrs']
        return res_l
    rgba = r.raw(4)
    r.utf16()
    r.raw(17 if ar.ver < _FIRST_V4 else 21)  # SketchUp 3's tail is 4 bytes shorter
    line_style = ar._read_clayer_line_style(r)
    ar._skip_clayer_colour_ext(r)
    ar._skip_clayer_parent_ref(r, ar.current_obj_slot)
    return {'k': 'layer', 'name': name, 'hidden': mid[0] if mid else 0,
            'rgba': tuple(rgba), 'line_style': line_style,
            'attrs': pre.get('attrs')}


def _read_customlinestyle(ar, r):
    """A tag's line style (SketchUp 2019 and 2020, "Dash", "Solid Basic", ...).

    It is written inline at the point where a tag first uses it, so it is an
    object in the walk like any other and takes a store-map slot. SketchUp
    2020 opens it with one entity preamble; SketchUp 2019 writes the
    preamble twice. After the preamble come the style's name, its dash
    pattern as text ("12.0, -6.0") and three doubles."""
    _early_preamble(ar, r)
    if ar.ver < _FIRST_SINGLE_PREAMBLE_LINE_STYLE:
        _early_preamble(ar, r)
    name = r.utf16()
    pattern = r.utf16()
    values = (r.f64(), r.f64(), r.f64())
    ar.seen_line_style = True
    return {'k': 'linestyle', 'name': name, 'pattern': pattern, 'values': values}


def _texture_block(ar, r):
    """The textured-material payload: an embedded CDib plus applied size,
    source file name, average colour, and opacity. Shared verbatim between
    a CMaterial with a texture and a colour-by-layer CLayer that carries a
    textured material.

    The texture is an entity in its own right, so right after the u8 "has
    texture" flag it opens with the standard entity preamble: an
    attribute-container ref (null unless an extension stored a dictionary
    on the Texture itself, as render plugins do) and, from v17 on, the
    persistent-id mask. Callers read the flag as a u16, so step back over
    its high byte - the first byte of that preamble.

    SketchUp 3 has neither: the image follows the flag directly as a bare
    subtype/length/bytes record - no preamble, no object tag, and so no
    store-map slot (``tex_dib`` is ``None``; the bytes ride along as
    ``tex_data`` instead)."""
    if ar.ver < _FIRST_DIB_OBJECT:
        s = None
        tex_attrs = None
        dib = _read_dib(ar, r)
    else:
        r.pos -= 1
        tpre = _preamble(ar, r)
        tex_attrs = tpre.get('attrs')
        s, n, dib = ar.read_object(r, expect='CDib')
        if not (isinstance(dib, dict) and dib.get('k') == 'dib'):
            raise LegacyParseError(f"texture object is not a dib {r.ctx()}")
    # Defensive check for any trailing u32 before the 2 x f64 applied size
    # (JPEG CDib's trailing quality u32 is now consumed in _read_dib_body).
    marker = r.data.find(_STR_MARKER, r.pos, r.pos + 28)
    if marker - r.pos == 20:
        r.u32()
    elif marker - r.pos != 16:
        raise LegacyParseError(f"texture size block misaligned {r.ctx()}")
    w = r.f64()
    h = r.f64()
    fname = r.utf16()
    avg = r.raw(9)               # image average RGBA + owner_type (0 MaterialManager, 1 Image) + paint RGBA
    r.utf16()
    blob = r.raw(8)              # u32 material type (1 textured, 2 colorized) + u32 colorize mode
    opacity = r.f64()
    use_op = r.u8()
    # Checked against materials written by SketchUp's own library: the first
    # blob u32 is SUMaterialGetType (2 = a colorized texture, which keeps the
    # ORIGINAL image and stores the tint as the paint colour) and the second is
    # SUMaterialGetColorizeType (0 shift, 1 tint). The alpha byte of the image
    # average says nothing about either - it is 0xFF on plain textures too.
    colorized = blob[0] == 2
    res_tb = {'rgba': (avg[5], avg[6], avg[7], 255), 'opacity': opacity, 'use_opacity': use_op,
              'tex_dib': s, 'tex_data': dib['data'] if s is None else None,
              'tex_w': w, 'tex_h': h, 'tex_file': fname,
              'colorized': colorized, 'colorize_type': 1 if blob[4] == 1 else 0,
              'owner_type': avg[4]}
    if tex_attrs is not None:
        res_tb['tex_attrs'] = tex_attrs
    return res_tb


def _read_material(ar, r):
    start_pos = r.pos
    pre = _early_preamble(ar, r)
    name = r.utf16()
    texflag = r.u16()
    out: Dict[str, Any] = {'k': 'material', 'name': name, 'attrs': pre.get('attrs')}
    if texflag == 0:
        rgba = r.raw(4)
        r.utf16()                    # texture path (empty)
        r.raw(8)
        opacity = r.f64()
        use_op = r.u8()
        out.update(rgba=tuple(rgba), opacity=opacity, use_opacity=use_op)
    else:
        out.update(_texture_block(ar, r))
    out['byte_size'] = r.pos - start_pos
    return out


def _read_dib_body(r, ver: int):
    subtype = r.u32()
    length = r.u32()
    if length > len(r.data):
        raise LegacyParseError(f"implausible dib length {length} {r.ctx()}")
    data = r.raw(length)
    # SketchUp 6+ (CDib schema 3, _FIRST_DIB_OBJECT) appends a trailing u32
    # JPEG quality value (e.g. 90 = 0x5a, 70 = 0x46) to JPEG CDib payloads
    # (subtype 1) wherever CDib appears — both textured materials and
    # CThumbnail / CViewPage thumbnails. SketchUp 3-5 omit it, as do PNG (4),
    # TIFF (3) and TGA (7) payloads in every version.
    if subtype == 1 and ver >= _FIRST_DIB_OBJECT:
        r.u32()
    return {'k': 'dib', 'subtype': subtype, 'data': data}


def _read_dib(ar, r):
    dib = _read_dib_body(r, ar.ver)
    ar.dib_bytes += len(dib['data'])
    return dib


def _read_ftc(ar, r):
    """CFaceTextureCoords: texture-mapping matrices + pins. The two trailing
    u32s are per-side flags: bit 0 = side painted/positioned, bit 1 =
    texture PROJECTED (e.g. the Add Location terrain drape — its UVs run in
    the projection plane, not the face frame)."""
    _preamble(ar, r)
    r.u32()
    ks = r.f64s(24)
    front_pins = [r.f64s(4) for _ in range(r.u32())]
    back_pins = [r.f64s(4) for _ in range(r.u32())]
    fflags = r.u32()
    bflags = r.u32()
    front_projected = bool(fflags & 2)
    back_projected = bool(bflags & 2)
    fp_raw = tuple(ks[9:12])
    bp_raw = tuple(ks[21:24])
    front_projection = (
        fp_raw
        if (
            front_projected
            and (fp_raw[0] * fp_raw[0] + fp_raw[1] * fp_raw[1] + fp_raw[2] * fp_raw[2]) > 1e-18
        )
        else None
    )
    back_projection = (
        bp_raw
        if (
            back_projected
            and (bp_raw[0] * bp_raw[0] + bp_raw[1] * bp_raw[1] + bp_raw[2] * bp_raw[2]) > 1e-18
        )
        else None
    )
    return {'k': 'ftc', 'front': ks[0:9], 'back': ks[12:21],
            'front_pins': front_pins, 'back_pins': back_pins,
            'front_projected': front_projected,
            'back_projected': back_projected,
            'front_projection': front_projection,
            'back_projection': back_projection}


def _read_camera(ar, r):
    r.raw(137)
    r.u16()
    r.utf16()
    r.raw(33 if ar.ver >= 6 else 8)
    return {'k': 'camera'}


def _read_thumbnail(ar, r):
    if ar.ver < _FIRST_V4:
        # SketchUp 3: no entity preamble; a fixed 129-byte inline camera
        # block followed by the CDib thumbnail pointer (null or a CDib).
        r.raw(129)
    else:
        _preamble(ar, r)
        ar.read_object(r, expect='CCamera')
    _, _, dib = ar.read_object(r, expect='CDib')
    return {'k': 'thumbnail', 'dib': dib}


def _read_image(ar, r):
    """CImage: an Image entity — instance-shaped: a back-ref to the
    (already walked) CComponentDefinition holding the image's face and
    texture, a 3x4 placement, a constant 1.0, an optional source path
    string (from SketchUp 5 onward), and a 16-byte GUID (from SketchUp
    2014 / ver >= 14 onward, matching CComponentInstance and CGroup;
    #853). It appears as a normal entity-list item inside the definition
    that owns the image (typically a face-me/photo definition) or at the
    model root, whose own tail the ordinary definition reader then
    consumes."""
    _preamble(ar, r)
    db = _drawbase(ar, r)
    ds, dn, _ = ar.read_object(r)             # the image's definition
    xform = r.f64s(12)
    r.f64()                                    # constant 1.0
    src_path = r.utf16() if (ar.ver >= _FIRST_NAMED_INSTANCE or r.peek(3) == _STR_MARKER) else ''
    guid = r.raw(16) if ar.ver >= 14 else b''
    return {'k': 'image', 'db': db, 'def': ds, 'xform': xform,
            'path': src_path,
            'guid': _guid_from_windows_bytes(guid) if len(guid) == 16 else ''}


def _read_relationship(ar, r):
    # two object pointers (small maps: two u16 back-refs — which read like
    # the "u32" of the public notes; big maps escalate them to big-tags).
    # They bind an annotation to the entity it labels, and the annotation
    # side is routinely serialized BEFORE the geometry side — so these can
    # point forward, past the walk cursor; _entity_ref tolerates that
    # where read_object's back-ref path (rightly) does not.
    _preamble(ar, r)
    a = _entity_ref(ar, r)
    b = _entity_ref(ar, r)
    return {'k': 'relationship', 'refs': (a, b)}


def _listed_after_trailer(ar, data, at) -> bool:
    """True when the guide line whose doubles end at ``at`` is followed by
    its usual four-byte field (0, or 0x0000FFFF) and then a back-reference
    to an entity already read, i.e. its list goes on with an edge or the
    like that was written earlier. _strict_next_tag() can't accept a
    back-reference on its own, but this one names what it points at. A build
    that writes no trailer can end a definition here instead (u32 0, u16,
    GUID, name), so the definition tail's name marker rules that out."""
    if data[at:at + 4] not in (b'\x00\x00\x00\x00', b'\xff\xff\x00\x00'):
        return False
    if data[at + 22:at + 25] == _STR_MARKER:
        return False
    tag = data[at + 4:at + 10]
    if len(tag) < 6:
        return False
    slot = struct.unpack_from('<H', tag)[0]
    if slot == 0x7FFF:
        slot = struct.unpack_from('<I', tag, 2)[0]
    # A class tag has its top bit set, so it is never a slot number
    ent = ar.slots.get(slot)
    return ent is not None and ent[0] != 'class' and ent[1] in (
        'CEdge', 'CFace', 'CComponentInstance', 'CGroup', 'CImage', 'CText',
        'CDimensionLinear', 'CConstructionLine', 'CConstructionPoint', 'CSectionPlane',
    )


def _strict_next_tag(ar, data, at, allow_null=True) -> bool:
    """True when the u16 at ``at`` starts an object read in one of the
    UNAMBIGUOUS forms: null, escape, class definition, or a class-ref to a
    class already known. Plain object back-refs are excluded on purpose —
    any 2-byte junk below 0x8000 would qualify, which is exactly the
    ambiguity this check exists to avoid."""
    if at + 2 > len(data):
        return False
    t = struct.unpack_from('<H', data, at)[0]
    if t == 0x0000:
        return allow_null
    if t in (0x7FFF, 0xFFFF):
        return True
    if t & 0x8000:
        ent = ar.slots.get(t & 0x7FFF)
        return ent is not None and ent[0] == 'class'
    return False


def _read_constructionline(ar, r):
    _preamble(ar, r)
    db = _drawbase(ar, r)
    point = r.f64s(3)
    direction = r.f64s(3)
    if ar.ver < _FIRST_V4:
        # SketchUp 3 guide lines are always infinite and end at direction.
        return {'k': 'cline', 'db': db, 'point': tuple(point),
                'direction': tuple(direction), 'start': None, 'end': None}
    # Signed distance along `direction` from `point` marking where the
    # visible segment starts/ends - ground truth (real SketchUp 2025,
    # SDK/Ruby cross-checked, 2026-09): a bounded segment's start/end
    # exactly equal `point`/`direction` scaled by these two parameters
    # (verified against Sketchup::ConstructionLine#start/#end/#direction
    # byte-for-byte, including the segment LENGTH as end_param); an
    # unbounded direction uses a ±1e30 sentinel, matching
    # Sketchup::ConstructionLine#start/#end returning nil for that side.
    start_param, end_param = r.f64s(2)
    # The trailing block varies by the WRITING BUILD, not cleanly by
    # version: 7 bytes on the v17 calibration corpus, 4 on v16 and on a
    # real v18, 0 on another real v17 (also 0 on a real SketchUp 2025
    # build). Self-calibrate on the first guide line of the file — the
    # length that lands on a legitimate next tag (strict forms, or a
    # back-reference behind the four-byte field) — and cache it for the
    # rest of the file. A wrong guess reads the trailer as null list items,
    # which can end a list early without any error.
    k = getattr(ar, '_cline_tail', None)
    if k is None:
        default = 7 if ar.ver == 17 else 4
        order = [default] + [c for c in (0, 4, 7) if c != default]
        # Strong tags first (escape / known class / class definition). A
        # following entity at +4 or +7 is unambiguous. The weak (null) pass
        # is the last-in-list case: a construction line that is the last
        # entity in a CComponentDefinition is followed by nrel=0, which
        # looks like a null tag at every candidate including v17's preferred
        # 7. Preferring 7 there swallows three bytes of the definition tail
        # and then caches that 7 for every later guide in the file - this
        # project's own writer (and real SketchUp 2025) uses a 4-byte
        # trailer, so the weak pass prefers 4.
        k = None
        # Asked before the other lengths: the zeros of a four-byte field pass
        # for null items, and its 0xFFFF for a class definition.
        if (not _strict_next_tag(ar, r.data, r.pos + default, allow_null=False)
                and _listed_after_trailer(ar, r.data, r.pos)):
            k = 4
        else:
            for cand in order:
                if _strict_next_tag(ar, r.data, r.pos + cand, allow_null=False):
                    k = cand
                    break
        if k is None:
            for cand in (4, 0, 7):
                if _strict_next_tag(ar, r.data, r.pos + cand, allow_null=True):
                    k = cand
                    break
        if k is None:
            k = 4
        ar._cline_tail = k
    r.raw(k)
    huge = 1e20  # well below the real ±1e30 sentinel, far above any real geometry extent
    start = None if abs(start_param) >= huge else tuple(
        point[i] + direction[i] * start_param for i in range(3))
    end = None if abs(end_param) >= huge else tuple(
        point[i] + direction[i] * end_param for i in range(3))
    return {'k': 'cline', 'db': db, 'point': tuple(point),
            'direction': tuple(direction), 'start': start, 'end': end}


def _read_constructionpoint(ar, r):
    _preamble(ar, r)
    db = _drawbase(ar, r)
    pos = r.f64s(3)
    r.f64s(3)  # reserved/unused (observed all-zero, real SDK ground truth 2026-09) - no
               # corresponding Sketchup::ConstructionPoint property to name it after
    r.u8()     # reserved/unused (observed 0)
    return {'k': 'cpoint', 'db': db, 'pos': pos}


def _read_sectionplane(ar, r):
    _preamble(ar, r)
    db = _drawbase(ar, r)
    # optional object pointer before the plane; a real plane starts with a
    # unit-normal component (|x| <= 1) — a tag word does not decode as one
    first = struct.unpack_from('<d', r.data, r.pos)[0]
    if not abs(first) <= 1.0001:
        ar.read_object(r)
    plane = list(r.f64s(4))
    name = ""
    label = ""
    if r.peek(3) == _STR_MARKER:     # v18: name + short label
        name = r.utf16()
        label = r.utf16()
    return {'k': 'sectionplane', 'plane': plane, 'name': name, 'label': label, 'db': db}


def _read_skfont(ar, r):
    if ar.ver >= _FIRST_V4:
        ar.read_object(r, expect='CAttributeContainer')
        if ar.has_pid:
            mask = r.u8()
            r.raw(bin(mask).count('1'))  # consume the pid bytes the mask declares
    r.utf16()
    # SketchUp 3 ends at u16 flags + u32 point size (6 bytes); SketchUp 4 adds
    # u8 + f64 world height (15 bytes total).
    r.raw(6 if ar.ver < _FIRST_V4 else 15)
    return {'k': 'font'}


# ── pages (scenes) ──────────────────────────────────────────────────────
#
# The fallback scan: _read_page_list (below) reads whole scene records and
# runs first; this narrow scan only runs when that reader gives up on a
# record. It supports a page whose captured flags are exactly the baseline
# (nothing captured) or baseline + hidden-layers. Ground truth for both was
# captured from real v17-native SketchUp saves; ``_PAGE_ALLOWED_FLAGS`` and
# the 0x20 hidden-layers bit are empirical, not documented by SketchUp.
_PAGE_ALLOWED_FLAGS = (0xc00, 0xc20)
_PAGE_HIDDEN_LAYERS_BIT = 0x20


def _skip_typed_ref(ar, r, cls_name, reader_fn):
    """Consume one reference to an object of *cls_name* — a null tag, a
    back-ref (value unneeded here, so left unresolved), a class-ref to an
    already-declared class, or (rarely, if this is the class's first use
    in the file) a fresh declaration — without relying on the referenced
    object's slot already being known to *ar* the way ``ar.read_object``
    requires. The page scan below runs over a region of the file the main
    walk never visits, so back-refs into that region can't be resolved."""
    tag = r.peek_u16()
    if tag == 0:
        r.u16()
        return
    if tag == 0xFFFF:
        r.u16()
        schema = r.u16()
        namelen = r.u16()
        if namelen > 40:
            raise LegacyParseError("implausible class name length")
        name = r.raw(namelen).decode('ascii')
        if name != cls_name:
            raise LegacyParseError(f"expected {cls_name} decl, got {name}")
        if cls_name not in ar.class_slot:
            ar.class_slot[cls_name] = ar.alloc(('class', cls_name, schema))
        reader_fn(ar, r)
        return
    if tag & 0x8000:
        cslot = tag & 0x7FFF
        ent = ar.slots.get(cslot)
        if ent is None:
            # A class declared in a part of the file this scan never
            # visited (this project's writer references CCamera's class
            # this way, itself declared in the scaffold's own prefix,
            # well before where the main walk even starts) — same
            # "learn it from context" fallback _Archive._new_of_class
            # already uses for the same situation.
            ent = ('class', cls_name, None)
            ar.slots[cslot] = ent
        if not (ent[0] == 'class' and ent[1] == cls_name):
            raise LegacyParseError(f"unexpected {cls_name} class-ref")
        r.u16()
        reader_fn(ar, r)
        return
    r.u16()   # plain back-ref — the referenced value isn't needed here


def _scan_pages(data: bytes, ar) -> list:
    """Best-effort scan for CViewPage (scene) records: name + hidden-layer
    slot ids only, for the narrow flag combinations this reader
    understands (see ``_PAGE_ALLOWED_FLAGS`` above).

    This runs as an independent scan over the file tail (from where the
    main entity walk stops) rather than as a sequential archive read:
    each candidate is validated by its own local structure (a name string
    immediately followed by an empty second string and a recognized flags
    word) and any candidate that doesn't fully validate — an unsupported
    flag combination, or a reference into a part of the file this scan
    never visited — is silently skipped rather than guessed at, so a page
    this reader can't fully understand is just absent from the result
    instead of producing wrong data.
    """
    pages = []
    pos = ar.r.pos
    n = len(data)
    while True:
        idx = data.find(_STR_MARKER, pos)
        if idx == -1:
            break
        pos = idx + 1
        nlen_pos = idx + 3
        if nlen_pos >= n:
            break
        nlen = data[nlen_pos]
        if nlen == 0 or nlen > 40:
            continue
        name_start = nlen_pos + 1
        name_end = name_start + 2 * nlen
        if name_end + 7 > n:
            continue
        if data[name_end:name_end + 3] != _STR_MARKER or data[name_end + 3] != 0:
            continue                                  # second name must be empty
        flags_pos = name_end + 4
        flags = struct.unpack_from('<I', data, flags_pos)[0]
        if flags not in _PAGE_ALLOWED_FLAGS:
            continue
        name = data[name_start:name_end].decode('utf-16-le', errors='replace')
        try:
            r = _R(data, flags_pos + 4)
            _skip_typed_ref(ar, r, 'CCamera', _read_camera)
            _skip_typed_ref(ar, r, 'CDib', lambda a, rr: _read_dib_body(rr, a.ver))
            hidden_ids = []
            if flags & _PAGE_HIDDEN_LAYERS_BIT:
                while True:
                    save = r.pos
                    v = r.u16()
                    ent = ar.slots.get(v)
                    if ent and ent[0] == 'obj' and ent[1] == 'CLayer':
                        hidden_ids.append(v)
                    else:
                        r.pos = save
                        break
                if r.u32() != 1:
                    raise LegacyParseError("unexpected hidden-layers marker")
        except (LegacyParseError, struct.error, IndexError):
            continue
        # The words this scan accepts (0xc00, 0xc20) carry bits above the
        # ones a scene's "Properties to save" use: not capture flags as
        # Page.capture_flags reads them, so they are not passed on as such.
        pages.append({'name': name, 'hidden_layer_ids': hidden_ids,
                      'capture_flags': (None if flags & ~_PAGE_KNOWN_FLAGS
                                        else flags)})
    return pages


# ── full scene records ───────────────────────────────────────────────────
#
# Ground truth, all read byte-exactly by _read_page_list:
# - the gondola_v20.skp fixture (SketchUp 2020, one scene, flags 0x1FF);
# - SketchUp's own 3D Warehouse model "Skill Builder: Creating Section
#   Animations with Scenes" in its SketchUp 2017 format (eight scenes,
#   0x7F) and SketchUp 2015 saves (nine scenes, 0x7F) - not
#   redistributable, so not committed;
# - files written by openskp.create, which SketchUp Free opens with
#   working scenes.
#
# The scene list sits in the document tail as a u32 count right before the
# first record (which declares the CViewPage class), then one record per
# scene, then a ref to the selected scene. A record is: the class tag | a
# null attribute ref | (schema 13+, SketchUp 2017+) a pid | name |
# description | u32 capture flags | the camera (CCamera, or null) | the
# thumbnail (CDib, or null) | (schema 13) a byte | then one section per
# capture flag that is set:
#
#   0x02 style       the rendering options (length by file version, see
#                    _RENDERING_OPTIONS_LEN) + a CSkpStyle ref or object
#   0x04 shadows     2 bytes (2017+: 3) + the shadow info
#   0x08 axes        (2017+: a pid byte +) 108 bytes + a closing byte
#   0x10 hidden      u32 n, n entity refs
#   0x20 layers      u32 n, n refs to the layers (tags) the scene hides
#   0x40 sections    u32 n, n section-plane refs
#
# | 22 bytes (transition and delay time, flags) | u32 n + an n-byte PNG.
# 0x80 and 0x100 (SketchUp 2020's split of "hidden" into geometry and
# objects) add no section.
#
# Files saved through SketchUp's C API (SUModelSaveToFileWithVersion as 2015
# to 2020) declare the class at schema 15; persistent ids on the scene, style
# and inline option blocks start at 2017 (ver >= 17). Measured on those files
# one flag at a time (#661): flag 0x01 is the camera, which is only there when
# it is set, with no CDib tag, no byte after it and no thumbnail; the
# rendering options are 2 bytes longer (3 in 2017+); the style options have
# two more value types (3: 2 bytes, 5: 4 bytes); and the trailer is 21 bytes
# with no PNG after it. SketchUp 2025 saving down to a classic version (e.g.
# VERSION_2017) also sets bit 0x200 (SUSceneSetUseEnvironment, added in 2025)
# with no extra section in classic CViewPage records, and writes schema 15 in
# the full (non-compact) layout with thumbnails (#836).
# SketchUp 2017 itself saves the 2017 layout (pids, the byte after the
# thumbnail, the style's pid) while still declaring schema 12 for CViewPage
# and 1 for CSkpStyle, so those bytes go with the pid, not with the schema.
# An extension can also set every bit of PAGE_USE_ALL (0xFFF); 0x400 and
# 0x800 add no section either.
# A record it can't fully read, or flags outside 0xFFF, make _read_page_list
# give up, and the narrow _scan_pages above takes over.
_PAGE_DECL_RE = re.compile(rb'\xff\xff(\x0c|\x0d|\x0f)\x00\x09\x00CViewPage')
_PAGE_KNOWN_FLAGS = 0x3FF       # what _scan_pages passes on as capture flags
_PAGE_RECORD_FLAGS = 0xFFF      # what a whole record may carry
# The rendering options' length by SketchUp major version, measured on the
# model-level copy of the same block in every fixture from 2014 to 2020
# (and in the 2020 scene); other versions aren't known, so give up there.
_RENDERING_OPTIONS_LEN = {14: 206, 15: 206, 16: 206, 17: 206, 18: 211, 19: 212, 20: 213}
_PAGE_AXES_LEN = 108
_PAGE_TRAILER_LEN = 22
_SHADOW_INFO_FIXED_LEN = 62  # after the city and country strings
# CSkpStyle option values: type tag -> byte size
_STYLE_VALUE_SIZES = {1: 1, 3: 2, 4: 4, 5: 4, 6: 4, 7: 8}


def _read_tag(r):
    """One archive tag, with the 0x7FFF escape to 32 bits resolved:
    ``('null', 0)``, ``('decl', 0)``, ``('class', slot)`` (a new object
    of an already-declared class) or ``('obj', slot)`` (a back-ref)."""
    v = r.u16()
    if v == 0:
        return 'null', 0
    if v == 0xFFFF:
        return 'decl', 0
    if v == 0x7FFF:
        v = r.u32()
        return ('class', v & 0x7FFFFFFF) if v & 0x80000000 else ('obj', v)
    return ('class', v & 0x7FFF) if v & 0x8000 else ('obj', v)


def _skip_pid(r):
    mask = r.u8()
    r.raw(bin(mask).count('1'))


class _PageClasses:
    """The classes the scene records declare or refer to: the schema each
    was declared with and, once seen, the slot its class-refs use - every
    class-ref to one class must carry the same slot, which catches a
    record read from the wrong offset early."""

    def __init__(self):
        # How many archive numbers the list has used so far: one per class
        # declaration and one per object.
        self.used = 0
        # CCamera and CDib are declared in the document prefix; the scene
        # records only refer to them, at the schemas every v6+ file uses.
        self.schema = {'CCamera': 5, 'CDib': 3}
        self.slot = {}

    def object(self, r, kind, slot, name):
        """After a 'decl' or 'class' tag: the declaration's header (if
        any); returns the schema the object was written with."""
        self.used += 2 if kind == 'decl' else 1
        if kind == 'decl':
            schema = r.u16()
            n = r.u16()
            if n != len(name) or r.raw(n) != name.encode('ascii'):
                raise LegacyParseError(f"expected a {name} declaration {r.ctx()}")
            self.schema[name] = schema
        elif self.slot.setdefault(name, slot) != slot:
            raise LegacyParseError(f"{name} class-ref to another slot {r.ctx()}")
        if name not in self.schema:
            raise LegacyParseError(f"{name} object of an unknown schema {r.ctx()}")
        return self.schema[name]


def _read_page_camera(r):
    eye = r.f64s(3)
    target = r.f64s(3)
    up = r.f64s(3)
    r.f64s(2)                     # constants 1.0, 1000.0
    perspective = r.u8()
    fov = r.f64()
    ortho_height = r.f64()
    r.raw(137 - 105)
    r.u16()
    r.utf16()
    r.raw(33)
    return {'eye': eye, 'target': target, 'up': up, 'fov': fov,
            'parallel': perspective == 0, 'ortho_height': ortho_height}


def _skip_style(r, has_pid):
    """A CSkpStyle object's body: no attributes, a pid (2017+),
    GUID, a string, u32, name, description, then its options - each a u32 key
    and a u32 count of (u32 type, value) pairs."""
    if r.u16() != 0:
        raise LegacyParseError(f"style with attributes {r.ctx()}")
    if has_pid:
        _skip_pid(r)
    r.raw(16)
    r.utf16()
    r.u32()
    r.utf16()
    r.utf16()
    for _ in range(r.u32()):
        r.u32()
        for _ in range(r.u32()):
            size = _STYLE_VALUE_SIZES.get(r.u32())
            if size is None:
                raise LegacyParseError(f"unknown style value type {r.ctx()}")
            r.raw(size)


def _read_refs(r, n):
    if n > (len(r.data) - r.pos) // 2:
        raise LegacyParseError(f"implausible ref count {n} {r.ctx()}")
    refs = []
    for _ in range(n):
        kind, v = _read_tag(r)
        if kind != 'obj':
            raise LegacyParseError(f"expected a back-ref {r.ctx()}")
        refs.append(v)
    return refs


def _read_page_record(r, classes, ver, forced=None):
    kind, slot = _read_tag(r)
    if kind not in ('decl', 'class'):
        raise LegacyParseError(f"expected a CViewPage record {r.ctx()}")
    schema = classes.object(r, kind, slot, 'CViewPage')
    if r.u16() != 0:
        raise LegacyParseError(f"scene with attributes {r.ctx()}")
    has_pid, compact = (
        forced if forced is not None
        else (schema >= 13 and ver >= 17, schema >= 15)
    )
    if has_pid:
        _skip_pid(r)
    page = {'name': r.utf16(), 'hidden_layer_ids': [], 'hidden_entity_ids': []}
    r.utf16()                                     # description
    flags = page['capture_flags'] = r.u32()
    if flags & ~_PAGE_RECORD_FLAGS:
        raise LegacyParseError(f"scene capture flags {flags:#x} {r.ctx()}")
    if compact:
        # saved through SketchUp's C API: the camera is there when its flag
        # is, and there is no thumbnail
        if flags & 0x01:
            kind, slot = _read_tag(r)
            if kind not in ('decl', 'class'):
                raise LegacyParseError(f"expected a camera {r.ctx()}")
            classes.object(r, kind, slot, 'CCamera')
            page.update(_read_page_camera(r))
    else:
        kind, slot = _read_tag(r)
        if kind in ('decl', 'class'):
            classes.object(r, kind, slot, 'CCamera')
            page.update(_read_page_camera(r))
        kind, slot = _read_tag(r)
        if kind in ('decl', 'class'):
            classes.object(r, kind, slot, 'CDib')
            _read_dib_body(r, ver)
        if schema >= 13 or has_pid:
            r.u8()
    if flags & 0x02:
        if ver not in _RENDERING_OPTIONS_LEN:
            raise LegacyParseError(f"rendering options of a v{ver} scene")
        r.raw(_RENDERING_OPTIONS_LEN[ver] + ((3 if has_pid else 2) if compact else 0))
        kind, slot = _read_tag(r)
        if kind in ('decl', 'class'):
            classes.object(r, kind, slot, 'CSkpStyle')
            _skip_style(r, has_pid)
    if flags & 0x04:
        r.raw(3 if has_pid else 2)
        page['shadow_info_pos'] = r.pos
        r.u32()                                   # time
        r.u8()
        r.utf16()                                 # city
        r.utf16()                                 # country
        r.raw(_SHADOW_INFO_FIXED_LEN)
    if flags & 0x08:
        r.raw(_PAGE_AXES_LEN + 1 + (1 if has_pid else 0))
    if flags & 0x10:
        page['hidden_entity_ids'] = _read_refs(r, r.u32())
    if flags & 0x20:
        page['hidden_layer_ids'] = _read_refs(r, r.u32())
    if flags & 0x40:
        _read_refs(r, r.u32())
    if compact:
        r.raw(_PAGE_TRAILER_LEN - 1)
        return page
    r.raw(_PAGE_TRAILER_LEN)
    png = r.u32()
    if png > len(r.data) - r.pos:
        raise LegacyParseError(f"implausible thumbnail length {png} {r.ctx()}")
    r.raw(png)
    return page


def _read_page_list(data: bytes, ar):
    """Every scene, with its camera and hidden layers, read as a sequence
    from the scene list in the file tail. ``None`` when there is a scene
    list this reader can't fully read (the caller then falls back to
    _scan_pages); ``[]`` when there is none."""
    m = _PAGE_DECL_RE.search(data, ar.r.pos)
    if m is None:
        # a scene list in a schema this reader doesn't know: let the
        # narrow scan try
        return None if data.find(b'CViewPage', ar.r.pos) >= 0 else []
    start = m.start()
    if start < 4:
        return None
    # the layout the schema and the version stand for, then the others
    layouts = (None, (True, True), (True, False), (False, True), (False, False))
    last_err = None
    for layout in layouts:
        try:
            count = struct.unpack_from('<I', data, start - 4)[0]
            if not 1 <= count <= 10000:
                raise LegacyParseError(f"implausible scene count {count}")
            r = _R(data, start)
            classes = _PageClasses()
            pages = []
            numbers = []
            for i in range(count):
                # a record's own tag comes first: a declaration takes one
                # number before the object's
                numbers.append(classes.used + (1 if i == 0 else 0))
                pages.append(_read_page_record(r, classes, ar.ver, layout))
            # the list ends with a ref to the selected scene (or a null ref)
            sel_kind, sel_v = _read_tag(r)
            if sel_kind not in ('obj', 'null'):
                raise LegacyParseError(
                    f"no selected-scene ref after the scenes {r.ctx()}")
            for page in pages:
                kept = [
                    i for i in page['hidden_layer_ids']
                    if (ar.slots.get(i) or ('',))[0] == 'obj'
                    and ar.slots[i][1] == 'CLayer'
                ]
                # a layout that was guessed has to make sense throughout
                if layout is not None and len(kept) != len(page['hidden_layer_ids']):
                    raise LegacyParseError("hidden layer that is no layer")
                page['hidden_layer_ids'] = kept
                pids = []
                for i in page['hidden_entity_ids']:
                    pid = ar.resolve_entity_pid(i)
                    if pid is not None:
                        pids.append(pid)
                page['hidden_entity_ids'] = pids
                page['selected'] = False
            if sel_kind == 'obj':
                if count == 1:
                    pages[0]['selected'] = True
                elif 'CViewPage' in classes.slot:
                    declared = classes.slot['CViewPage']
                    for i in range(count):
                        pages[i]['selected'] = (declared + numbers[i] == sel_v)
            return pages
        except (LegacyParseError, struct.error, IndexError, ValueError) as e:
            last_err = e
    logger.debug(
        "scene list not fully readable, falling back to the scan: %s", last_err)
    return None


def _entity_ref(ar, r):
    """A reference-to-entity tag: dimension connection points and text
    leader attachments. Unlike ``read_object``'s back-ref path, this
    tolerates a slot the walk has not reached yet — SketchUp serializes a
    label/dimension BEFORE the entity it anchors to when both live in the
    same entity list, so the reference can legitimately point forward.
    Returns the slot number, or ``None`` for a null reference."""
    tag = r.u16()
    if tag == 0:
        return None
    if tag == 0x7FFF:
        big = r.u32()
        if big & 0x80000000:
            raise LegacyParseError(f"entity ref is a new object {r.ctx()}")
        return big
    if tag == 0xFFFF or tag & 0x8000:
        raise LegacyParseError(f"entity ref is a new object {r.ctx()}")
    return tag


def _read_dimlinear(ar, r):
    _preamble(ar, r)
    db = _drawbase(ar, r)
    text = r.utf16()
    if ar.ver >= 6:
        ar.read_object(r, expect='CSkFont')
    # The tail is NOT a fixed 165-byte blob: it embeds two object
    # references (the dimension's connection points into the geometry).
    # Each is a normal MFC tag — 2 bytes in small files, but 6 bytes once
    # the archive holds more than 0x7FFE objects and the 0x7FFF big-tag
    # escape kicks in — so a fixed-size skip walks off the rails exactly
    # on large models (found on a real 17 MB SketchUp 2018 file whose
    # dimension sat past object #517k).
    #
    # Each connection ref is followed by a second entity ref and two ref
    # lists, [ref][u32 n1][n1 refs][u32 n2][n2 refs] — the INSTANCE PATHS of
    # the anchored entity: the groups/components it lives in. A dimension
    # on loose geometry has a null ref and two empty lists (the zeros the
    # fixed 42/82-byte blocks used to skip, i.e. every sample that layout
    # was written from); one anchored to a vertex inside nested groups
    # carries a ref per group, and the fixed-size read slid off the record
    # by exactly those refs — silently truncating the ROOT entity list
    # after it, because the root reader stops at the first unreadable item
    # (a SketchUp 2018 house: 70 of its 72 root entities lost, 948
    # definitions left unplaced). Measured on 42 dimensions in 23 legacy
    # files: every record is 161 fixed bytes plus its refs.
    # SketchUp 4 and 5 write neither the font object above nor the 5 bytes in
    # front of the first connection block; keep the block's later offsets
    # the same by supplying them as zeros.
    if ar.ver >= 6:
        r.raw(5)

    def _connection():
        block = r.raw(32)
        conn_kind = struct.unpack_from('<I', block, 0)[0]
        params = struct.unpack_from('<3d', block, 8)
        ref, ref_new = _path_ref_full(ar, r)
        extra, first, second, first_new = _connection_paths_full(ar, r)
        path = (extra, first, second)
        if extra is not None or second:
            # Multi-entity intersection paths are not resolved yet; consume
            # them cleanly without leaking local coordinates.
            return None, None, None, path
        if conn_kind == 1:
            if first:
                return None, None, None, path
            return params, None, None, path
        if ref is None or any(p is None for p in first):
            return None, None, None, path
        conn = (conn_kind, (ref, ref_new), list(zip(first, first_new)), params)
        # Preserve legacy 'connect' slot only for unnested attachments.
        flat_ref = ref if not first else None
        return None, flat_ref, conn, path

    a, c1, conn1, path1 = _connection()
    b, c2, conn2, path2 = _connection()
    b72 = r.raw(72 if ar.ver >= 6 else 68)   # SketchUp 4 and 5: no trailing u32
    normal = struct.unpack_from('<3d', b72, 0)
    plane_x = struct.unpack_from('<3d', b72, 24)
    axis = struct.unpack_from('<I', b72, 48)[0]
    offset = struct.unpack_from('<d', b72, 52)[0]
    offset_vector = None
    if axis == 1:
        offset_vector = (
            (normal[1] * plane_x[2] - normal[2] * plane_x[1]) * offset + 0.0,
            (normal[2] * plane_x[0] - normal[0] * plane_x[2]) * offset + 0.0,
            (normal[0] * plane_x[1] - normal[1] * plane_x[0]) * offset + 0.0,
        )
    elif axis == 2:
        offset_vector = (
            -plane_x[0] * offset + 0.0,
            -plane_x[1] * offset + 0.0,
            -plane_x[2] * offset + 0.0,
        )
    out = {'k': 'dimension', 'db': db, 'text': text,
           'connect': (c1, c2), 'connections': (conn1, conn2),
           'paths': (path1, path2),
           'offset': offset, 'plane_x': plane_x, 'normal': normal,
           'offset_vector': offset_vector, 'axis': axis}
    if a is not None:
        out['a'] = a
    if b is not None:
        out['b'] = b
    return out


def _connection_paths_full(ar, r):
    """Like ``_connection_paths``, also returning whether each entry in
    ``refs1`` was serialized inline (walker slot) rather than as a file
    store-map reference."""
    extra = _entity_ref(ar, r)
    first = []
    first_new = []
    count1 = r.u32()
    if count1 > 1000:
        raise LegacyParseError(
            f"implausible dimension path length {r.ctx()}")
    for i in range(count1):
        s, is_new = _path_ref_full(ar, r, member=not i)
        first.append(s)
        first_new.append(is_new)
    count2 = r.u32()
    if count2 > 1000:
        raise LegacyParseError(
            f"implausible dimension path length {r.ctx()}")
    second = [_path_ref(ar, r, member=not i) for i in range(count2)]
    return extra, first, second, first_new


def _connection_paths(ar, r):
    """What follows a dimension connection ref (see ``_read_dimlinear``):
    [entity ref][u32 n1][n1 refs][u32 n2][n2 refs]. Returns
    ``(ref, refs1, refs2)``."""
    extra, first, second, _ = _connection_paths_full(ar, r)
    return extra, first, second


def _path_ref_full(ar, r, member=False):
    tag = r.peek_u16()
    new = tag == 0xFFFF or (tag != 0x7FFF and bool(tag & 0x8000))
    if tag == 0x7FFF:
        big = struct.unpack_from('<I', r.data, r.pos + 2)[0]
        new = bool(big & 0x80000000)
    if new:
        slot, _name, _value = ar.read_object(r)
        inline = getattr(ar, 'inline_stack', None)
        if member and inline:
            inline[-1][slot] = None
        return slot, True
    return _entity_ref(ar, r), False


def _path_ref(ar, r, member=False):
    """One instance of a dimension's path. Usually a reference, but MFC
    writes an object IN FULL the first time anything points at it — and a
    dimension serialized before the group it is anchored in carries that
    whole group right here (the root list later holds a back-reference).
    Read it like any object then, so it is registered and the stream stays
    aligned; return its slot either way. A path runs from the outermost
    instance in, so its first one (*member*) is an entity of the list the
    annotation is in; one written here in full is noted for that list
    (see _read_entity_list)."""
    return _path_ref_full(ar, r, member=member)[0]


def _text_delimiter(r):
    """Where a text's string starts: the variable-length variant middle
    ends in an 11-byte block `01 00 00 00 ?? 00 03 00 00 00 <00|01>` right
    before it (`blk[6:10]` is the arrow type 0-8; `blk[10]` is the boolean
    `display_leader` flag, 0 for screen or leaderless text and 1 otherwise)."""
    start = r.pos
    p = start
    while True:
        idx = r.data.find(_STR_MARKER, p, start + 512)
        if idx < 0:
            raise LegacyParseError(f"text delimiter not found {r.ctx()}")
        if idx >= start + 11:
            blk = r.data[idx - 11:idx]
            arrow = struct.unpack_from('<I', blk, 6)[0]
            if (blk[:4] == b'\x01\x00\x00\x00'
                    and arrow <= 8 and blk[10] <= 1):
                return idx
        p = idx + 3


def _anchored_connection(data, pos):
    """Whether the text whose font ends at *pos* is anchored to an entity:
    after the two screen-fraction f64s comes the connection block,
    [u32 type][u32 4][point3d], and a type other than 0 or 1 (2, 4, 5 and 7
    seen; see docs/dimension-record-notes.md) anchors the label."""
    if data[pos + 20:pos + 24] != b'\x04\x00\x00\x00':
        return False
    return 2 <= struct.unpack_from('<I', data, pos + 16)[0] <= 15


def _read_text(ar, r):
    _preamble(ar, r)
    db = _drawbase(ar, r)
    ar.read_object(r, expect='CSkFont')
    font_end = r.pos
    point = None
    label = None
    screen_position = None
    vertex = None
    vertex_path = []
    face_anchor = None
    connect = None
    paths = None
    anchored = _anchored_connection(r.data, r.pos)
    if anchored:
        # An anchored connection block is followed, as a dimension's is
        # (see _read_dimlinear), by the anchored entity's ref and its
        # instance paths — and MFC writes a path instance IN FULL there
        # when nothing has pointed at it before (a label anchored to a
        # component instance serialized after it, its class declaration
        # included when it is the file's first instance). Skipped as
        # bytes, that instance never gets its store-map slots and every
        # later reference is off by them ("class-ref to non-class slot");
        # read it instead.
        screen_position = struct.unpack_from('<2d', r.data, font_end)
        conn_kind = struct.unpack_from('<I', r.data, font_end + 16)[0]
        conn_params = struct.unpack_from('<3d', r.data, font_end + 24)
        r.raw(16 + 32)
        # The anchored entity itself is written in full here too when the
        # label is the first thing to point at it.
        connect, _ = _path_ref_full(ar, r)
        extra, first, second, first_new = _connection_paths_full(ar, r)
        paths = (extra, first, second)
        if conn_kind == 2 and extra is None and not first and not second:
            vertex = connect
        elif (conn_kind == 2 and connect is not None
              and extra is None and not second
              and all(p is not None for p in first)):
            vertex = connect
            vertex_path = list(zip(first, first_new))
        elif (conn_kind == 7 and connect is not None
              and extra is None and not second
              and all(p is not None for p in first)):
            face_anchor = (connect, list(first), conn_params)
    idx = _text_delimiter(r)
    display_leader = r.data[idx - 1] != 0
    leader_type = 2
    arrow_type = 3
    if idx >= r.pos + 63:
        leader_type = struct.unpack_from('<I', r.data, idx - 15)[0]
        arrow_type = struct.unpack_from('<I', r.data, idx - 5)[0]
        label = struct.unpack_from('<3d', r.data, idx - 63)
        if not anchored:
            for q in range(r.pos, idx - 63 - 32 + 1):
                ctype, cfour = struct.unpack_from('<2I', r.data, q)
                if ctype > 2 or cfour != 4:
                    continue
                if q >= r.pos + 16:
                    screen_position = struct.unpack_from('<2d', r.data, q - 16)
                if ctype in (0, 1):
                    point = struct.unpack_from('<3d', r.data, q + 8)
                elif q + 34 <= idx - 63:
                    ref = struct.unpack_from('<H', r.data, q + 32)[0]
                    if 0 < ref < 0x7FFF:
                        vertex = ref
                    elif ref == 0x7FFF and q + 38 <= idx - 63:
                        large = struct.unpack_from('<I', r.data, q + 34)[0]
                        if not (large & 0x80000000):
                            vertex = large
                break
    r.raw(idx - r.pos)
    text = r.utf16()
    r.raw(5)
    # Optional leader-attachment refs follow the fixed tail (a text label
    # anchored to geometry stores the anchored entities here; they can
    # point FORWARD — see _entity_ref). Only the escaped 6-byte form is
    # recognisable without risk: a 2-byte back-ref here would be
    # indistinguishable from the next list item's tag, and every known
    # sample either has no attachments or lives in a >0x7FFE-object file
    # where the escape is mandatory anyway.
    attach = []
    while r.peek(2) == b'\xff\x7f':
        val = struct.unpack_from('<I', r.data, r.pos + 2)[0]
        if val & 0x80000000:
            break                    # new-object tag — the next entity
        r.raw(6)
        attach.append(val)
    return {'k': 'text', 'text': text, 'db': db, 'attach': attach,
            'p': point, 'lp': label, 'screen_position': screen_position,
            'leader_type': leader_type, 'arrow_type': arrow_type,
            'display_leader': display_leader, 'vertex': vertex,
            'vertex_path': vertex_path, 'face_anchor': face_anchor,
            'connect': connect, 'paths': paths}


def _read_entity_list(ar, r, count, owner):
    ents = []
    if owner == 'root':
        ar.root_stopped_early = False
        ar.unread_root_entities = 0
    ar.burn_stack.append(0)
    ar.inline_stack.append({})
    try:
        ents = _read_entity_list_inner(ar, r, count, owner, ents)
        # An instance an annotation wrote in full (see _path_ref) is one of
        # this list's items, and the declared count holds it — but SketchUp
        # does not always list it again with a back-reference (labels
        # anchored to the loudspeakers of an auditorium: of five instances
        # written in a definition's labels, three were listed again, two
        # not). Keep the ones never listed, as the list's own entities.
        for slot in ar.inline_stack[-1]:
            if len(ents) < count:
                _, name, value = ar.slots[slot]
                ents.append((slot, name, value))
        if owner == 'root' and ar.root_stopped_early:
            # Burned indices count phantom entries the stream never carries
            # (see _register_burn); the rest of the shortfall is entities the
            # reader couldn't read and dropped.
            phantoms = max(0, ar.burn_stack[-1])
            missing = max(0, count - len(ents))
            ar.unread_root_entities = max(0, missing - phantoms)
        return ents
    finally:
        ar.burn_stack.pop()
        ar.inline_stack.pop()


def _peek_backref(ar, r):
    """The walker slot of the back-reference at the cursor, without moving
    it; ``None`` when the next tag is anything else."""
    if r.pos + 2 > len(r.data):
        return None
    tag = struct.unpack_from('<H', r.data, r.pos)[0]
    if tag == 0x7FFF:
        if r.pos + 6 > len(r.data):
            return None
        slot = struct.unpack_from('<I', r.data, r.pos + 2)[0]
        if slot & 0x80000000:
            return None
    elif tag == 0 or tag & 0x8000:
        return None
    else:
        slot = tag
    if ar.burns and slot >= ar.burns[0][0]:
        return ar._translate_ref(slot)
    return slot


def _read_entity_list_inner(ar, r, count, owner, ents):
    while len(ents) < count:
        p = r.pos
        inline = ar.inline_stack[-1] if ar.inline_stack else {}
        if (inline and len(ents) + len(inline) >= count
                and _peek_backref(ar, r) not in inline):
            # every item left is an instance an annotation already wrote in
            # full and the list does not list again (see _read_entity_list)
            break
        if (owner == 'def' and ar.burn_stack and ar.burn_stack[-1]
                and struct.unpack_from('<I', r.data, p)[0] == 0
                and r.data[p + 22:p + 25] == _STR_MARKER):
            # burned MapObject indices (see _register_burn) mean the declared
            # count includes phantom entities the stream never carries; the
            # definition tail signature (nrel=0 + pad + 16-byte GUID + name
            # marker at +22) marks the list's REAL end
            break
        prev_flag = ar.in_entity_list
        ar.in_entity_list = True
        try:
            s, n, v = ar.read_object(r)
        except LegacyParseError as exc:
            if owner == 'root':
                if not ents:
                    raise LegacyParseError(
                        f"root entity list unreadable (declared {count}, read 0): {exc}"
                    ) from exc
                # over-declared root counts run into the document tail — stop
                r.pos = p
                ar.root_stopped_early = True
                break
            if owner == 'def' and ar.burn_stack and ar.burn_stack[-1]:
                # this list had burned MapObject indices (see _register_burn):
                # the phantom connection points were also counted as items,
                # so the declared count overshoots the real records. Stop at
                # the failed item — the definition tail that follows (nrel,
                # GUID anchor, thumbnail scan) validates the cut.
                r.pos = p
                break
            raise
        finally:
            ar.in_entity_list = prev_flag
        inline.pop(s, None)
        ents.append((s, n, v))
    return ents


def _reanchor_on_string_marker(data: bytes, pos: int) -> int:
    """`_read_definition`'s GUID+name read assumes a fixed-width prefix: a
    16-byte GUID immediately followed by `_STR_MARKER`. Some files skew
    that width in either direction, leaving `pos` a few bytes off from
    where the GUID actually starts:

    - SketchUp 2020 files can carry two extra bytes ahead of the GUID
      (prefix runs LONGER than assumed - the marker sits after `pos`).
    - A definition imported from DWG in a SketchUp 2018 file has been
      reported (openskp#377) to run the prefix a couple of bytes SHORTER
      than assumed - the marker sits before `pos`. Verified by the
      reporter against the real SketchUp SDK's own output (glTF bounding
      boxes matched on every axis) and their own real-file regression
      corpus, which this is unaffected by since the search only runs when
      `pos` doesn't already land exactly on the GUID.

    Searches both directions within 4 bytes, nearest offset first, and
    returns `pos` unchanged if no match is found there (matching this
    function's own pre-existing forward-only behavior in that case, which
    leaves the subsequent strict read to raise instead of silently
    trusting a wrong offset)."""
    if data[pos + 16:pos + 19] == _STR_MARKER:
        return pos
    for skip in (-1, 1, -2, 2, -3, 3, -4, 4):
        at = pos + skip
        if at >= 0 and data[at + 16:at + 19] == _STR_MARKER:
            return at
    return pos


def _read_definition(ar, r):
    start_pos = r.pos
    nested_defs_before = ar._total_def_bytes
    # The preamble's attribute container is the DEFINITION's own attribute
    # dictionaries (where SketchUp keeps a dynamic component's formulas and
    # options); kept for full_parse_legacy.
    pre = _preamble(ar, r)
    # undecoded base block (13 bytes in SketchUp 3)
    r.raw(22 if ar.ver >= 17 else (20 if ar.ver >= 5 else (19 if ar.ver >= _FIRST_V4 else 13)))
    nlayers = r.u32()
    if nlayers > 10000:
        raise LegacyParseError(f"implausible def layer count {r.ctx()}")
    # like the model-level layer list, the count is REAL layers (new records
    # or back-refs); SketchUp 2020 interleaves null separators between them
    got = 0
    while got < nlayers:
        if r.peek_u16() == 0:
            r.pos += 2
            continue
        ar.read_object(r, expect='CLayer')
        got += 1
    if ar.ver == 19 and nlayers and r.peek_u16() == 0:
        # SketchUp 2019 follows the LAST layer with a separator null too
        # (2020 does as well, but its count recovery already absorbs it).
        r.pos += 2
    decl = r.u16()
    if decl == 0x7FFF:
        decl = r.u32()
    # v20 can drop its undocumented filler right here, swallowing the u32
    # field (and, behind a layer-separator null, even the decl itself): if
    # the empty-string marker sits in the next few bytes, the real count is
    # the first non-zero u32 after its padding.
    count = None
    if ar.ver >= 20:
        count = _retry_count_after_v20_filler(r, r.pos, 5_000_000, ar)
    if count is None:
        r.u32()
        count = r.u32()
    # A zero count is as much a symptom of the v20 filler as an implausibly
    # large one: the reader lands on the leading zero bytes of the filler
    # instead of the count. A genuinely empty definition reads zero with no
    # filler ahead, and _retry_count_after_v20_filler leaves those alone.
    if count > 5_000_000 or count == 0:
        retry = _retry_count_after_v20_filler(r, r.pos - 4, 5_000_000, ar)
        if retry is not None:
            count = retry
    if count > 5_000_000:
        raise LegacyParseError(f"implausible def entity count {r.ctx()}")
    ents = _read_entity_list(ar, r, count, 'def')
    nrel = r.u32()
    if nrel > 100000:
        retry = _retry_count_after_v20_filler(r, r.pos - 4, 100_000, ar)
        if retry is not None:
            nrel = retry
    if nrel > 100000:
        raise LegacyParseError(f"definition list misaligned {r.ctx()}")
    for _ in range(nrel):
        ar.read_object(r, expect='CRelationship')
    r.u16()
    r.pos = _reanchor_on_string_marker(r.data, r.pos)
    guid = r.raw(16)
    name = r.utf16()
    desc = r.utf16()
    src_path = r.utf16()
    load_time = r.u32()                       # timestamp
    # undecoded block (~39-47 bytes), then the CThumbnail object
    tpos = None
    thumb_slot = ar.class_slot.get('CThumbnail')
    for off in range(0, 96):
        p = r.pos + off
        if (r.data[p:p + 2] == b'\xff\xff' and r.data[p + 4:p + 6] == b'\x0a\x00'
                and r.data[p + 6:p + 16] == b'CThumbnail'):
            tpos = p
            break
        if thumb_slot is not None and _is_class_ref(r.data, p, thumb_slot):
            tpos = p
            break
    if tpos is None:
        raise LegacyParseError(f"definition tail: thumbnail not found {r.ctx()}")
    gap = r.raw(tpos - r.pos)
    # component-behavior flags sit 9 bytes before the thumbnail:
    # bit 0 = always-faces-camera, bit 1 = shadows-face-sun
    behavior = gap[-9] if len(gap) >= 9 else 0
    # the last u32 before the thumbnail is 1 for the definition of a group and
    # 0 for a component's (what SketchUp's SUComponentDefinitionGetType
    # reports). Checked against SketchUp 2025's own counts on gondola_v20
    # (14 groups, 6 components) and Untitled (46 groups), and on a model with
    # 144 groups and 1 component saved by SketchUp 3 to 2020; the CGroup
    # record that places a definition is no substitute: openskp's own writer
    # puts one over a component definition, which SketchUp calls a component.
    is_group = len(gap) >= 4 and int.from_bytes(gap[-4:], 'little') == 1
    ar.read_object(r, expect='CThumbnail')
    gross = r.pos - start_pos
    nested = ar._total_def_bytes - nested_defs_before
    exclusive = max(0, gross - nested)
    ar._total_def_bytes += exclusive
    return {'k': 'definition', 'name': name, 'description': desc,
            'path': src_path, 'load_time': load_time,
            'guid': _guid_from_windows_bytes(guid),
            'ents': ents, 'faces_camera': bool(behavior & 1),
            'shadows_face_sun': bool(behavior & 2), 'is_group': is_group,
            'attrs': pre['attrs'], 'byte_size': exclusive}


def _read_instance(ar, r):
    pre = _preamble(ar, r)
    db = _drawbase(ar, r)
    attrs = pre['attrs']
    if (ar.ver < _FIRST_V4 and isinstance(attrs, dict)
            and attrs.get('k') == 'material'):
        # SketchUp 3: as on CFace, CDrawingElement opens with its material
        # pointer rather than an attribute container.
        db['mat'] = pre['attrs_slot']
        attrs = None
    ds, dn, _ = ar.read_object(r, expect='CComponentDefinition')
    if dn != 'CComponentDefinition':
        raise LegacyParseError(f"instance definition ref is {dn} {r.ctx()}")
    xf = r.f64s(13)
    # SketchUp 3 and 4 instances carry no name string (5 is the first to
    # write one); where it is optional, take it only if a string is there.
    name = r.utf16() if (ar.ver >= _FIRST_NAMED_INSTANCE or r.peek(3) == _STR_MARKER) else ''
    # The trailing instance GUID is a pre-2014 (ver < 14) thing, full stop -
    # for BOTH CComponentInstance and CGroup, gated by real file version,
    # not by the class's own schema number.
    #
    # The schema field looked plausible as a gate at first (SketchUp 2013
    # writes CComponentInstance schema 4, which ends at the name - no
    # GUID), but it doesn't generalize: a v7 file's root-level
    # CComponentInstance reports schema 6, and a 2013 file's reports schema
    # 6 as well - both well above the "5 means GUID present" threshold that
    # comment assumed, yet neither actually carries one. Forcing the read
    # anyway silently eats 16 bytes that belong to the START of the next
    # root-level sibling's own tag, which doesn't raise - it just produces
    # garbage from that point on, silently truncating the rest of the
    # root entity list to whatever the corrupted bytes happen to decode as
    # (confirmed on v7/v8/2013: root instance count dropped from the
    # correct 18 to 1). CGroup has the same issue and was root-caused the
    # same way (openskp#284): real files report schema 1 for it on every
    # version tested (v3 through 2025), so schema can't distinguish old-
    # from new-format CGroup there either, but forcing the GUID read on a
    # pre-2014 CGroup eats into the next sibling's class-ref tag, producing
    # "class-ref to non-class slot N (CAttributeNamed)" deep inside a
    # nested definition. Both symptoms, one cause, one fix: gate on ver.
    has_guid = ar.ver >= 14
    if has_guid:
        guid = r.raw(16)
    else:
        guid = b''
    return {'k': 'instance', 'db': db, 'def': ds, 'xf': xf,
            'name': name,
            'guid': _guid_from_windows_bytes(guid) if len(guid) == 16 else '',
            'attrs': attrs}


_READERS = {
    'CVertex': _read_vertex, 'CEdge': _read_edge, 'CCurve': _read_curve,
    'CArcCurve': _read_arccurve, 'CEdgeUse': _read_edgeuse,
    'CLoop': _read_loop, 'CFace': _read_face, 'CLayer': _read_layer,
    'CMaterial': _read_material, 'CDib': _read_dib,
    'CAttributeContainer': _read_attr_container,
    'CAttributeNamed': _read_attr_named, 'CCamera': _read_camera,
    'CThumbnail': _read_thumbnail, 'CRelationship': _read_relationship,
    'CComponentDefinition': _read_definition, 'CImage': _read_image,
    'CComponentInstance': _read_instance, 'CGroup': _read_instance,
    'CFaceTextureCoords': _read_ftc,
    'CConstructionLine': _read_constructionline,
    'CConstructionPoint': _read_constructionpoint,
    'CSectionPlane': _read_sectionplane, 'CSkFont': _read_skfont,
    'CDimensionLinear': _read_dimlinear, 'CText': _read_text,
    'CCustomLineStyle': _read_customlinestyle,
}


# ── walk driver ──────────────────────────────────────────────────────────

def is_legacy(data: bytes) -> bool:
    """True when *data* is a classic (pre-2021) MFC-container ``.skp``."""
    if not data.startswith(b'\xff\xfe\xff\x0e'):
        return False
    if b'PK\x03\x04' in data[:0x100]:
        return False
    return b'CVersionMap' in data[:0x200]


def _walk(data: bytes):
    ver_m = re.search(rb'\{(\d+)\.', data[:0x60].replace(b'\x00', b''))
    if not ver_m:
        raise LegacyParseError("no version string in header")
    ver = int(ver_m.group(1))
    # anchor: the material manager (u32 count right before the first
    # CMaterial new-class record); zero-material files have no CMaterial
    # record anywhere, so fall back to the first CLayer class record and
    # start at the layer-list marker just before it
    m = re.search(re.escape(b'\xff\xff') + b'..'
                  + re.escape(struct.pack('<H', 9) + b'CMaterial'),
                  data, re.DOTALL)
    if m:
        start = m.start()
        mat_count = struct.unpack_from('<I', data, start - 4)[0]
        if mat_count > 100000:
            raise LegacyParseError("implausible material count")
    else:
        lm = re.search(re.escape(b'\xff\xff') + b'..'
                       + re.escape(struct.pack('<H', 6) + b'CLayer'),
                       data, re.DOTALL)
        if not lm:
            raise LegacyParseError("no CMaterial or CLayer class record found")
        mat_count = 0
        start = lm.start() - (9 if ver >= 17 else (4 if ver < _FIRST_V4 else 8))

    if mat_count >= 2:
        bases = [_bootstrap_two_materials(data, ver, start)]
    else:
        # single-material / no-material files: derive the base from the
        # definition-list anchor, a back-ref to the ACTIVE layer object
        bases = _probe_layer_anchor_bases(data, ver, start, mat_count)

    # Every candidate but the right one dies almost immediately (the slot
    # numbers it hands out disagree with the file's own class-refs), while the
    # right one only fails where the file really differs from what we know.
    # So report the failure that got FURTHEST into the file - not the last
    # candidate's, which is the earliest-failing one and says nothing useful.
    best_exc = None
    best_at = -1
    for base in bases:
        try:
            return _walk_model(data, ver, start, mat_count, base)
        except (LegacyParseError, struct.error, IndexError,
                UnicodeDecodeError) as exc:
            m = re.search(r'@0x([0-9a-f]+)', str(exc))
            at = int(m.group(1), 16) if m else -1
            if best_exc is None or at > best_at:
                best_exc, best_at = exc, at
    if best_exc is not None:
        raise best_exc
    raise LegacyParseError("no viable slot base candidate")


def _bootstrap_two_materials(data: bytes, ver: int, mat_hdr: int) -> int:
    """Parse material 1 with a throwaway archive; material 2's class-ref
    tag names CMaterial's true absolute slot."""
    boot = _Archive(data, ver)
    boot.readers.update(_READERS)
    boot.next_slot = 1 << 20
    boot.walk_base = 1 << 20
    boot.r.pos = mat_hdr
    boot.read_object(boot.r, expect='CMaterial')
    tag = boot.r.peek_u16()
    if tag == 0x7FFF:
        boot.r.u16()
        big = boot.r.u32()
        if not (big & 0x80000000):
            raise LegacyParseError("cannot bootstrap the slot base")
        return big & 0x7FFFFFFF
    if tag == 0xFFFF or not (tag & 0x8000):
        raise LegacyParseError("cannot bootstrap the slot base")
    return tag & 0x7FFF


def _probe_layer_anchor_bases(data: bytes, ver: int, start: int,
                              mat_count: int):
    """Slot-base candidates for files where the two-material trick is
    unavailable.

    Parse the model prefix (materials, layer list) with a throwaway base;
    the object right after the layer list is the definition-list anchor —
    an ABSOLUTE back-ref to the active layer, an object we just allocated
    relatively.  Each walked layer yields one candidate base; with a single
    layer (the common case) the answer is exact.
    """
    boot = _Archive(data, ver)
    boot.readers.update(_READERS)
    b0 = 1 << 20
    boot.next_slot = b0
    boot.walk_base = b0
    boot.r.pos = start
    for _ in range(mat_count):
        boot.read_object(boot.r, expect='CMaterial')
    boot.r.u32()
    if ver >= 17:
        boot.r.u8()
    if ver < _FIRST_V4:
        # SketchUp 3 writes no layer count: the layer records simply run
        # until the definition-list anchor, which _collect_trailing_layers
        # (below) already stops at. Reading a count here would consume the
        # first layer record and reject every single-material V3 file.
        layer_count = 0
    else:
        layer_count = boot.r.u32()
        if not 1 <= layer_count <= 100000:
            raise LegacyParseError("implausible layer count in base probe")
    layer_slots = []
    for _ in range(layer_count):
        s, _, _ = boot.read_object(boot.r, expect='CLayer')
        layer_slots.append(s)
    boot._collect_trailing_layers(boot.r, slots_out=layer_slots,
                                  unmatched_class_ref=True)
    s, n, _ = boot.read_object(boot.r)
    if n != 'premodel':
        # under the throwaway base every absolute back-ref classifies as
        # premodel; anything else means the prefix did not parse
        raise LegacyParseError(f"base probe: anchor resolved to {n}")
    # a null entry in the layer list has no slot, so it is no candidate (files
    # saved through SketchUp's C API as 2019 or 2020 have one)
    return [s - (rel - b0) for rel in layer_slots
            if rel is not None and 0 < s - (rel - b0) < b0]


def _definition_starts_at(ar, at: int) -> bool:
    """True when the bytes at *at* begin a CComponentDefinition entry: its
    first-use class declaration, a class-ref to its known slot, or an object
    back-reference to a CComponentDefinition already in the store map."""
    data = ar.data
    if data[at:at + 2] == bytes([0xFF, 0xFF]) and data[at + 6:at + 26] == b'CComponentDefinition':
        return True
    def_cls = ar.class_slot.get('CComponentDefinition')
    if def_cls is not None and _is_class_ref(data, at, def_cls):
        return True
    if at + 2 > len(data):
        return False
    tag = struct.unpack_from('<H', data, at)[0]
    if tag == 0x7FFF:
        if at + 6 > len(data):
            return False
        big = struct.unpack_from('<I', data, at + 2)[0]
        if big & 0x80000000:
            return False
        slot = big
    elif tag == 0 or (tag & 0x8000):
        return False
    else:
        slot = tag
    walker = (ar._translate_ref(slot)
              if ar.burns and slot >= ar.burns[0][0]
              else slot)
    if walker is None:
        return False
    ent = ar.slots.get(walker)
    return ent is not None and ent[0] == 'obj' and ent[1] == 'CComponentDefinition'


def _walk_model(data: bytes, ver: int, start: int, mat_count: int,
                base: int):
    ar = _Archive(data, ver)
    ar.readers.update(_READERS)
    ar.next_slot = base
    ar.walk_base = base
    ar.walk_start = start
    r = ar.r

    # material manager
    r.pos = start
    materials = []
    for _ in range(mat_count):
        s, _, v = ar.read_object(r, expect='CMaterial')
        materials.append((s, v))

    # layer list marker: v16 <u32 X><u32 count>, v17+ <u32 X><u8 0><u32 count>
    r.u32()
    if ver >= 17:
        r.u8()
    if ver < _FIRST_V4:
        # SketchUp 3 writes no layer count: the layer records simply run
        # until the definition-list anchor, which the loop below already
        # stops at (a back-ref, not a layer record).
        layer_count = 1 << 30
    else:
        layer_count = r.u32()
    if layer_count > 100000 and ver >= _FIRST_V4:
        raise LegacyParseError("implausible layer count")
    # ``layer_count`` counts REAL layers. SketchUp 2020 interleaves a null
    # object-ref after each layer record (a separator, not a layer), so
    # counting reads walks off mid-list on files with several layers; count
    # parsed layers instead, skip the separators, and stop early if the
    # next tag is a back-ref (the definition-list anchor) — a v20 variant
    # where the count over-includes separators.
    layers = []
    while len(layers) < layer_count:
        tag = r.peek_u16()
        if tag == 0:
            r.pos += 2
            continue
        if tag != 0xFFFF and not (tag & 0x8000):
            if not (tag == 0x7FFF and r.pos + 6 <= len(data)
                    and (struct.unpack_from('<I', data, r.pos + 2)[0] & 0x80000000)):
                break
        s, _, v = ar.read_object(r, expect='CLayer')
        if v is None:
            continue
        layers.append((s, v))
    # trailing separators (and any layer records past the declared count)
    ar._collect_trailing_layers(r, layers_out=layers)
    ar.layer_slots = {s for s, _ in layers}

    # definition list: object pointer to the ACTIVE layer, then count
    _, dn, _ = ar.read_object(r)
    if dn != 'CLayer':
        raise LegacyParseError(f"definition-list anchor is {dn}, not a layer")
    def_count = r.u32()
    if def_count > 1_000_000:
        retry = _retry_count_after_v20_filler(r, r.pos - 4, 1_000_000, ar)
        if retry is not None:
            def_count = retry
            if not _definition_starts_at(ar, r.pos):
                # A model with NO component definitions has no definition
                # count to find: SketchUp 2020 writes its filler where the
                # count would be, and the first count behind it is the ROOT
                # entity count. The retry cannot tell the two apart, so it
                # handed the root count over as a definition count - and the
                # root entities were then read (and silently dropped) as
                # "definitions". A real definition count is always followed
                # by a definition record; anything else means this is the
                # root count, so put it back.
                def_count = 0
                r.pos -= 4
        else:
            # No count behind the filler at all: an entirely empty model,
            # whose root count is 0 (the retry only accepts counts > 0).
            root_count_at = _v20_filler_before_empty_root(r.data, r.pos - 4)
            if root_count_at is not None:
                def_count = 0
                r.pos = root_count_at
    if def_count > 1_000_000:
        raise LegacyParseError("implausible definition count")
    # Older SketchUp files (e.g. v7) can write a definition count that is
    # higher than the definitions that actually follow, jumping straight to
    # the root entity count (#853). Stop once the cursor no longer points at
    # a CComponentDefinition record so the root count is not misread.
    for _ in range(def_count):
        if not _definition_starts_at(ar, r.pos):
            break
        ar.read_object(r, expect='CComponentDefinition')

    # trailing definitions, back-to-back
    def_cls = ar.class_slot.get('CComponentDefinition')
    while True:
        tag = r.peek_u16()
        is_def = def_cls is not None and tag == (0x8000 | def_cls)
        if not is_def and tag == 0xFFFF \
                and r.peek(26)[6:26] == b'CComponentDefinition':
            is_def = True
        if not is_def:
            break
        ar.read_object(r)

    # root entity list
    root_count = r.u32()
    if root_count > 5_000_000:
        retry = _retry_count_after_v20_filler(r, r.pos - 4, 5_000_000, ar)
        if retry is not None:
            root_count = retry
    if root_count > 5_000_000:
        raise LegacyParseError("implausible root entity count")
    root_start = r.pos
    root_defs_before = ar._total_def_bytes
    root = _read_entity_list(ar, r, root_count, 'root')
    ar.root_bytes = max(0, (r.pos - root_start) - (ar._total_def_bytes - root_defs_before))

    return ar, root, layers, materials


# ── legacy dynamic-component properties ─────────────────────────────────

# SketchUp's Dynamic Components extension stores its data in an attribute
# dictionary literally named "dynamic_attributes" - a stable, publicly
# documented part of the SketchUp Ruby API
# (Entity#attribute_dictionary("dynamic_attributes")). The legacy walker
# already fully decodes an entity's CAttributeContainer into typed
# (dict-name, {key: value}) pairs via _read_attr_container/_read_attr_named
# for other purposes (CFaceTextureCoords lookup) - this just looks up that
# one dictionary by name, mirroring what the VFF path's
# _core.extract_dynamic_properties() does for D007/DC05 TLV data.
_DYNAMIC_ATTRIBUTES_DICT_NAME = 'dynamic_attributes'


def _stringify_attr_value(value):
    """Render an already-typed legacy attribute value (int, float, str,
    list, 3-tuple, or None) as a string, matching the string-valued
    Dict[str, str] contract the VFF path's extract_dynamic_properties()
    produces."""
    if value is None:
        return ''
    if isinstance(value, bool):
        return '1' if value else '0'
    if isinstance(value, (list, tuple)):
        return ','.join(_stringify_attr_value(v) for v in value)
    return str(value)


def _extract_legacy_attribute_dictionaries(attrs):
    """Extract EVERY attribute dictionary attached to a legacy entity's
    already-parsed CAttributeContainer, keyed by the dictionary's own
    declared name - not just the one named _DYNAMIC_ATTRIBUTES_DICT_NAME
    (openskp#254). Real entities routinely carry several at once (a
    SketchUp extension's own dictionary alongside SketchUp's own
    'dynamic_attributes' one, or several of the extension's own, e.g.
    FrameBuilder's 'fbd-einfo'/'fbd-profile'/'fbd-profile-cords') -
    filtering down to one hardcoded name silently discarded the rest.
    Values keep their real, already-typed shape (int/float/str/None/a
    3-tuple/a possibly-nested list) - see _stringify_attr_value for the
    separate, backward-compatible stringified view. Returns {} when the
    entity carries no attribute container at all."""
    if not isinstance(attrs, dict):
        return {}
    out = {}
    for _class_name, value in attrs.get('children', []):
        # _class_name is the entity class name (always 'CAttributeNamed'
        # here, from ar.read_object) - the dictionary's own declared name
        # lives inside the value, as value['name'].
        if not isinstance(value, dict):
            continue
        name = value.get('name')
        if not isinstance(name, str):
            continue
        out[name] = dict(value.get('entries', {}))
    return out


# ── adapter to the full_parse dict shape ────────────────────────────────

class _Builder:
    """Mirror of ``_core._GeometryBuilder`` (kept dependency-free)."""

    def __init__(self):
        self.vertices = {}
        self.edges = {}
        self.edge_flags = {}      # edge id -> display flag byte (VFF D307 bits)
        # edge slot -> raw layer id, mirroring
        # _core._GeometryBuilder.edge_layers. The legacy drawbase already
        # carries 'layer' (it is where face['layer'] comes from), it just was
        # never captured for edges - so a curve-only model, which has no
        # faces, had no layer information anywhere.
        self.edge_layers = {}
        # edge slot -> parent Curve's slot index,
        # mirroring _core._GeometryBuilder.edge_curves (VFF's BB0B). Both
        # parsers carry this; neither stored it. Absent = the edge is not in
        # a curve (SketchUp's ``edge.curve == nil``).
        self.edge_curves = {}
        self.edge_pids = {}
        # Curve slot -> decoded arc frame, for the
        # subset of Curves that are CArcCurve. Keyed by the same slot index
        # that edge_curves stores, so an edge's analytic arc (if any) is one
        # lookup away. The VFF parser has no counterpart: its arc-curve
        # payload (skppy's ARC_SPECIFIC_PAYLOAD 0x4C2D) is not decoded here,
        # and none of the 15 real models in the test corpus contains an
        # ARC_CURVES section at all (checked structurally, see README).
        self.arc_curves = {}
        self.faces = {}
        self.instances = []
        self.section_planes = []
        self.texts = []
        self.dimensions = []
        self.unresolved_dimension_count = 0
        self.construction_lines = []
        self.construction_points = []
        self.used_material_ids = set()


def _face_uv_point(normal, pts, c0, c1, c2):
    if len(pts) < 3:
        return None
    if not (math.isfinite(c0) and math.isfinite(c1) and math.isfinite(c2)):
        return None
    nx, ny, nz = normal
    if not (math.isfinite(nx) and math.isfinite(ny) and math.isfinite(nz)):
        return None
    n_len = math.sqrt(nx * nx + ny * ny + nz * nz)
    if not (math.isfinite(n_len) and n_len >= 1e-12):
        return None
    nhx, nhy, nhz = nx / n_len, ny / n_len, nz / n_len
    p0x, p0y, p0z = pts[0]
    if not (math.isfinite(p0x) and math.isfinite(p0y) and math.isfinite(p0z)):
        return None
    uhx = uhy = uhz = 0.0
    found_u = False
    for px, py, pz in pts[1:]:
        if not (math.isfinite(px) and math.isfinite(py) and math.isfinite(pz)):
            return None
        dx, dy, dz = px - p0x, py - p0y, pz - p0z
        u_len = math.sqrt(dx * dx + dy * dy + dz * dz)
        if math.isfinite(u_len) and u_len >= 1e-12:
            uhx, uhy, uhz = dx / u_len, dy / u_len, dz / u_len
            found_u = True
            break
    if not found_u:
        return None
    vhx = nhy * uhz - nhz * uhy
    vhy = nhz * uhx - nhx * uhz
    vhz = nhx * uhy - nhy * uhx
    u_min = u_max = 0.0
    v_min = v_max = 0.0
    for px, py, pz in pts[1:]:
        if not (math.isfinite(px) and math.isfinite(py) and math.isfinite(pz)):
            return None
        dx, dy, dz = px - p0x, py - p0y, pz - p0z
        du = dx * uhx + dy * uhy + dz * uhz
        dv = dx * vhx + dy * vhy + dz * vhz
        if du < u_min:
            u_min = du
        if du > u_max:
            u_max = du
        if dv < v_min:
            v_min = dv
        if dv > v_max:
            v_max = dv
    su = c0 * (u_max - u_min)
    sv = c1 * (v_max - v_min)
    rx = p0x + su * uhx + sv * vhx + c2 * nhx
    ry = p0y + su * uhy + sv * vhy + c2 * nhy
    rz = p0z + su * uhz + sv * vhz + c2 * nhz
    if not (math.isfinite(rx) and math.isfinite(ry) and math.isfinite(rz)):
        return None
    return (rx, ry, rz)


def _face_anchor_local_point(fval, slots, params):
    plane = fval.get('plane')
    loops = fval.get('loops')
    c0, c1, c2 = params
    if not (plane and len(plane) >= 3 and loops and loops[0].get('uses')
            and math.isfinite(c0) and math.isfinite(c1) and math.isfinite(c2)):
        return None
    pts = []
    for u in loops[0]['uses']:
        es = u.get('edge')
        eent = slots.get(es) if es is not None else None
        if not (eent and eent[0] == 'obj' and isinstance(eent[2], dict) and eent[2].get('k') == 'edge'):
            return None
        eval_ = eent[2]
        vs = eval_.get('v2') if u.get('sense') else eval_.get('v1')
        vent = slots.get(vs) if vs is not None else None
        if not (vent and vent[0] == 'obj' and vent[1] == 'CVertex'
                and isinstance(vent[2], dict) and 'xyz' in vent[2]):
            return None
        xyz = vent[2]['xyz']
        if len(xyz) < 3:
            return None
        pts.append((xyz[0], xyz[1], xyz[2]))
    return _face_uv_point((plane[0], plane[1], plane[2]), pts, c0, c1, c2)


def _resolve_legacy_face_anchor(face_anchor, slots):
    face_slot, path_slots, params = face_anchor
    fent = slots.get(face_slot)
    if not (fent and fent[0] == 'obj' and isinstance(fent[2], dict) and fent[2].get('k') == 'face'):
        return None
    pt = _face_anchor_local_point(fent[2], slots, params)
    if pt is None:
        return None
    for inst_slot in reversed(path_slots):
        ient = slots.get(inst_slot)
        if not (ient and ient[0] == 'obj' and isinstance(ient[2], dict) and ient[2].get('k') == 'instance'):
            return None
        xf = ient[2].get('xf')
        if not xf or len(xf) < 13:
            return None
        pt = _transform_point(pt, xf)
        if not (math.isfinite(pt[0]) and math.isfinite(pt[1]) and math.isfinite(pt[2])):
            return None
    return pt


def _resolve_dimension_endpoint(conn, slots, ar=None):
    """Resolve an attached classic CDimensionLinear connection into the
    dimension's owner coordinates by evaluating the target entity's local point
    and composing the instance transforms along its path (innermost first)."""
    if conn is None:
        return None
    kind, (ref_slot, ref_walker), path, params = conn
    target_slot = (
        ref_slot if ref_walker or ar is None
        else ar._translate_ref(ref_slot)
    )
    if target_slot is None:
        return None
    ent = slots.get(target_slot)
    if not (ent and ent[0] == 'obj' and isinstance(ent[2], dict)):
        return None
    val = ent[2]
    pt = None
    if kind == 2:
        if ent[1] == 'CVertex' and 'xyz' in val and len(val['xyz']) >= 3:
            xyz = val['xyz']
            pt = (xyz[0], xyz[1], xyz[2])
    elif kind == 3:
        if val.get('k') == 'cpoint' and 'pos' in val and len(val['pos']) >= 3:
            pos = val['pos']
            pt = (pos[0], pos[1], pos[2])
    elif kind in (4, 5):
        if val.get('k') == 'edge':
            v1_ent = slots.get(val.get('v1'))
            v2_ent = slots.get(val.get('v2'))
            if (v1_ent and v1_ent[0] == 'obj' and v1_ent[1] == 'CVertex'
                    and isinstance(v1_ent[2], dict) and 'xyz' in v1_ent[2]
                    and v2_ent and v2_ent[0] == 'obj' and v2_ent[1] == 'CVertex'
                    and isinstance(v2_ent[2], dict) and 'xyz' in v2_ent[2]):
                p1 = v1_ent[2]['xyz']
                p2 = v2_ent[2]['xyz']
                t = 0.5 if kind == 4 else params[0]
                if len(p1) >= 3 and len(p2) >= 3 and math.isfinite(t):
                    pt = (
                        p1[0] + t * (p2[0] - p1[0]),
                        p1[1] + t * (p2[1] - p1[1]),
                        p1[2] + t * (p2[2] - p1[2]),
                    )
    elif kind == 6:
        if val.get('k') == 'cline' and 'point' in val and 'direction' in val:
            t = params[0]
            p0 = val['point']
            d = val['direction']
            if math.isfinite(t) and len(p0) >= 3 and len(d) >= 3:
                pt = (p0[0] + t * d[0], p0[1] + t * d[1], p0[2] + t * d[2])
    elif kind == 7:
        if val.get('k') == 'face':
            pt = _face_anchor_local_point(val, slots, params)
    if pt is None or not (math.isfinite(pt[0]) and math.isfinite(pt[1]) and math.isfinite(pt[2])):
        return None
    for inst_slot, is_walker in reversed(path):
        resolved = (
            inst_slot if is_walker or ar is None
            else ar._translate_ref(inst_slot)
        )
        if resolved is None:
            return None
        ient = slots.get(resolved)
        if not (ient and ient[0] == 'obj' and isinstance(ient[2], dict)
                and ient[2].get('k') == 'instance'):
            return None
        xf = ient[2].get('xf')
        if not xf or len(xf) < 13:
            return None
        pt = _transform_point(pt, xf)
        if not (math.isfinite(pt[0]) and math.isfinite(pt[1]) and math.isfinite(pt[2])):
            return None
    return pt


def _attached_text_point(v, slots, ar=None):
    """The point of the vertex a classic text label is attached to, in the
    space of the entity list the label is in: the vertex's own point, taken out
    through the instances of the label's path."""
    vtx = v.get('vertex')
    if vtx is None:
        return None
    ent = slots.get(vtx)
    if not (ent and ent[0] == 'obj' and ent[1] == 'CVertex'
            and isinstance(ent[2], dict) and 'xyz' in ent[2]):
        return None
    xyz = ent[2]['xyz']
    pt = (xyz[0], xyz[1], xyz[2])
    for inst_slot, is_walker in reversed(v.get('vertex_path') or ()):
        resolved = (
            inst_slot if is_walker or ar is None
            else ar._translate_ref(inst_slot)
        )
        if resolved is None:
            return None
        ient = slots.get(resolved)
        if not (ient and ient[0] == 'obj' and isinstance(ient[2], dict)
                and ient[2].get('k') == 'instance'):
            return None
        xf = ient[2].get('xf')
        if not xf or len(xf) < 13:
            return None
        pt = _transform_point(pt, xf)
    return pt


def _fill_builder(builder, ents, slots, pids=None, ar=None):
    for s, n, v in ents:
        if not isinstance(v, dict):
            continue
        k = v.get('k')
        if k == 'edge':
            _add_edge(builder, s, v, slots, pids)
        elif k == 'arccurve':
            # Keep the analytic arc. Edges point at
            # this slot through edge_curves; without this the frame decoded in
            # _read_arccurve would die here, one line later.
            builder.arc_curves[s] = v['params']
        elif k == 'face':
            loops = []
            for lp in v['loops']:
                loop = []
                for u in lp['uses']:
                    es = u['edge']
                    ent = slots.get(es)
                    if ent is None or ent[2] is None:
                        continue
                    _add_edge(builder, es, ent[2], slots, pids)
                    # Normalize to the documented CoEdge contract (+1 = same
                    # direction as the edge, -1 = reversed) - u['sense'] is
                    # the raw SketchUp bit (0 = forward, 1 = reversed).
                    loop.append((es, -1 if u['sense'] else 1))
                loops.append(loop)
            face = {'loops': loops, 'normal': tuple(v['plane'][:3]),
                    'material_id': v['db']['mat'] or None,
                    'back_material_id': v['back_mat'] or None,
                    'hidden': bool(v['db']['hidden']),
                    'persistent_id': pids.get(s, 0) if pids else 0,
                    # drawbase already carries the
                    # face's layer id, but it was dropped here - so downstream
                    # (scene.py -> MeshMetadata.layer -> export/ifc.py's
                    # classifier) saw the inherited default for every face and
                    # semantic typing could never fire on layer names.
                    'layer': v['db'].get('layer')}
            attrs = v.get('attrs')
            face['attribute_dictionaries'] = _extract_legacy_attribute_dictionaries(attrs)
            if isinstance(attrs, dict):
                for cn, cv in attrs.get('children', []):
                    if isinstance(cv, dict) and cv.get('k') == 'ftc':
                        face['uv_transform'] = list(cv['front'])
                        face['uv_transform_back'] = list(cv['back'])
                        face['uv_projected'] = cv.get('front_projected', False)
                        face['uv_projected_back'] = cv.get('back_projected', False)
                        face['uv_projection'] = cv.get('front_projection')
                        face['uv_projection_back'] = cv.get('back_projection')
                        # SketchUp (and our 2021+ reader) uses the first
                        # CFaceTextureCoords record when a face carries more
                        # than one; ignore any trailing duplicates.
                        break
            builder.faces[s] = face
        elif k == 'instance':
            attr_dicts = _extract_legacy_attribute_dictionaries(v.get('attrs'))
            dynamic = attr_dicts.get(_DYNAMIC_ATTRIBUTES_DICT_NAME, {})
            builder.instances.append({
                'id': pids.get(s) if pids else None,
                'name': v['name'], 'ref_idx': v['def'],
                'ref_guid': '', 'matrix': list(v['xf']),
                'material_id': v['db']['mat'] or None,
                'layer_id': v['db']['layer'] or None,
                'hidden': bool(v['db']['hidden']),
                'is_group': n == 'CGroup',
                'children': [],
                'attribute_dictionaries': attr_dicts,
                # Backward-compatible view: the one dictionary SketchUp's
                # own Dynamic Components extension uses, stringified (or
                # {} if this entity carries no dictionary by that exact
                # name) - matching this field's pre-existing contract.
                'properties': {dk: _stringify_attr_value(dv) for dk, dv in dynamic.items()}})
        elif k == 'image':
            # Placed exactly like an ordinary component instance - same
            # transform/definition-reference shape - the only difference is
            # the definition it points at is flagged is_image=True (set
            # above via image_def_ids), matching how the VFF/modern reader
            # already treats an Image entity as "a component placed through
            # the same instance machinery as any other". Previously dropped
            # here entirely: this dict's 'k' matched none of the branches
            # above, so an Image entity parsed without error but never
            # appeared anywhere a caller could see it.
            builder.instances.append({
                'id': pids.get(s) if pids else None,
                'name': '', 'ref_idx': v['def'],
                'ref_guid': v.get('guid', ''), 'matrix': list(v['xform']),
                'material_id': v['db']['mat'] or None,
                'layer_id': v['db']['layer'] or None,
                'hidden': bool(v['db']['hidden']),
                'is_group': n == 'CGroup',
                'children': [], 'properties': {}})
        elif k == 'sectionplane':
            sp_mat = v.get('db', {}).get('mat')
            if sp_mat:
                builder.used_material_ids.add(sp_mat)
            builder.section_planes.append({
                'plane': v.get('plane', [0.0, 0.0, 1.0, 0.0]),
                'name': v.get('name', ''),
                'label': v.get('label', ''),
                'hidden': bool(v.get('db', {}).get('hidden', False)),
                'layer_id': v.get('db', {}).get('layer') or None,
                'id': pids.get(s) if pids else None,
            })
        elif k == 'text':
            pt = v.get('p')
            if pt is None:
                pt = _attached_text_point(v, slots, ar)
            if pt is None and v.get('face_anchor') is not None:
                pt = _resolve_legacy_face_anchor(v['face_anchor'], slots)
            builder.texts.append({
                'text': v.get('text', ''),
                'hidden': bool(v.get('db', {}).get('hidden', False)),
                'layer_id': v.get('db', {}).get('layer') or None,
                'material_id': v.get('db', {}).get('mat') or None,
                'p': pt,
                'lp': v.get('lp'),
                'screen_position': v.get('screen_position'),
                'leader_type': v.get('leader_type', 2),
                'arrow_type': v.get('arrow_type', 3),
                'display_leader': v.get('display_leader', True),
            })
        elif k == 'dimension':
            # endpoints: FREE connections carry them inline; anchored ones
            # resolve their target entity and compose any nested instance path
            # into the dimension's owner coordinates (inches).
            pts = [v.get('a'), v.get('b')]
            conns = v.get('connections')
            if conns:
                for i, conn in enumerate(conns[:2]):
                    if pts[i] is not None:
                        continue
                    pts[i] = _resolve_dimension_endpoint(conn, slots, ar)
            else:
                for i, cs in enumerate(v.get('connect', ())[:2]):
                    if pts[i] is not None:
                        continue
                    ent = slots.get(cs) if cs is not None else None
                    val = ent[2] if ent and ent[0] == 'obj' else None
                    if isinstance(val, dict) and 'xyz' in val:
                        pts[i] = tuple(val['xyz'])
            dim = {
                'text': v.get('text', ''),
                'hidden': bool(v.get('db', {}).get('hidden', False)),
                'layer_id': v.get('db', {}).get('layer') or None,
                'material_id': v.get('db', {}).get('mat') or None,
                'a': pts[0],
                'b': pts[1],
                'offset': v.get('offset', 0.0),
                'plane_x': v.get('plane_x'),
                'normal': v.get('normal'),
                'offset_vector': v.get('offset_vector'),
                'axis': v.get('axis', 0),
            }
            builder.dimensions.append(dim)
            if pts[0] is None or pts[1] is None:
                builder.unresolved_dimension_count += 1
        elif k == 'cline':
            db = v.get('db') or {}
            if db.get('mat'):
                builder.used_material_ids.add(db['mat'])
            builder.construction_lines.append({
                'point': v.get('point', (0.0, 0.0, 0.0)),
                'direction': v.get('direction', (1.0, 0.0, 0.0)),
                'start': v.get('start'),
                'end': v.get('end'),
                'layer_id': db.get('layer') or None,
                'hidden': bool(db.get('hidden', False)),
            })
        elif k == 'cpoint':
            db = v.get('db') or {}
            if db.get('mat'):
                builder.used_material_ids.add(db['mat'])
            builder.construction_points.append({
                'position': v.get('pos', (0.0, 0.0, 0.0)),
                'layer_id': db.get('layer') or None,
                'hidden': bool(db.get('hidden', False)),
            })


def _add_edge(builder, slot, e, slots, pids=None):
    if slot in builder.edges:
        return
    v1, v2 = e['v1'], e['v2']
    for vs in (v1, v2):
        ent = slots.get(vs)
        if (ent is None or ent[0] != 'obj' or ent[1] != 'CVertex'
                or not isinstance(ent[2], dict) or 'xyz' not in ent[2]):
            got = ent[1] if ent is not None else None
            raise LegacyParseError(f"edge {slot} vertex pointer {vs} resolved to {got}")
        if vs not in builder.vertices:
            builder.vertices[vs] = tuple(ent[2]['xyz'])
    builder.edges[slot] = (v1, v2)
    if pids and slot in pids:
        builder.edge_pids[slot] = pids[slot]
    db = e.get('db') or {}
    if db.get('mat'):
        builder.used_material_ids.add(db['mat'])
    flags = ((0x08 if db.get('soft') else 0)
             | (0x10 if db.get('smooth') else 0)
             | (0x02 if db.get('casts_shadows', 1) else 0)
             | (0x04 if db.get('receives_shadows', 1) else 0)
             | (0x01 if db.get('hidden') else 0))
    if flags:
        builder.edge_flags[slot] = flags
    # The edge's own layer, from the same drawbase
    # face['layer'] comes from. See _GeometryBuilder.edge_layers.
    edge_layer = db.get('layer')
    if edge_layer:
        builder.edge_layers[slot] = edge_layer
    # The edge's parent Curve. _read_edge has
    # always returned this ('curve': the CCurve/CArcCurve slot index) and
    # _add_edge has always received it - it was simply never stored, so the
    # only remaining trace of SketchUp's own curve grouping was dropped
    # here. The VFF parser reads the same thing as BB0B (Edge#curve); see
    # _GeometryBuilder.edge_curves.
    curve = e.get('curve')
    if curve is not None:
        builder.edge_curves[slot] = curve

    # If that Curve is an analytic arc, keep the
    # frame. It arrives on the edge that first referenced the CArcCurve
    # (see _read_edge); every later edge on the same arc back-refs it and
    # contributes nothing new here.
    cv = e.get('curve_value')
    if curve is not None and isinstance(cv, dict) and cv.get('k') == 'arccurve':
        builder.arc_curves[curve] = cv['params']


# Where a classic file keeps the model's face colours (openskp#533): the
# rendering options in the model header hold the front face colour and the
# back face colour as two RGBA values side by side, at a fixed distance after
# the end of the file's first CCamera record (the model's own camera). The
# distance by SketchUp major version, measured on files written by SketchUp's
# own library in every version it saves (4 to 2020) with distinctive colours,
# and checked against SketchUp's own FaceFrontColor / FaceBackColor on every
# classic file of the test corpus (74 files, 4 to 2020). SketchUp 3 keeps its
# camera elsewhere (a fixed block in the thumbnail) and is not read.
_FACE_COLORS_AFTER_CAMERA = {4: 50, 5: 61, 17: 64, 18: 64, 19: 65, 20: 66}
_FACE_COLORS_AFTER_CAMERA.update({v: 63 for v in range(6, 17)})
_COLOR_BY_TAG_AFTER_CAMERA = {4: 29, 5: 29, 17: 32, 18: 32, 19: 33, 20: 33}
_COLOR_BY_TAG_AFTER_CAMERA.update({v: 31 for v in range(6, 17)})
_CAMERA_DECL_RE = re.compile(rb'\xff\xff..\x07\x00CCamera', re.DOTALL)


def _read_model_camera(data: bytes, end: int):
    """The view the model was saved on: the document prefix's first CCamera
    ahead of ``end``, or ``None`` when absent or unusable."""
    body_len = 105  # up to ortho_height
    end = min(end, len(data))
    pos = 0
    while True:
        m = _CAMERA_DECL_RE.search(data, pos, end)
        if m is None:
            return None
        if data[m.start() + 3] != 0:
            pos = m.start() + 1
            continue
        at = m.end()
        if at + body_len > end:
            return None
        eye = struct.unpack_from('<3d', data, at)
        target = struct.unpack_from('<3d', data, at + 24)
        up = struct.unpack_from('<3d', data, at + 48)
        parallel = data[at + 88] == 0
        fov = struct.unpack_from('<d', data, at + 89)[0]
        ortho_height = struct.unpack_from('<d', data, at + 97)[0]
        finite = (
            math.isfinite(fov)
            and math.isfinite(ortho_height)
            and all(math.isfinite(x) for x in eye)
            and all(math.isfinite(x) for x in target)
            and all(math.isfinite(x) for x in up)
        )
        sight = sum((target[a] - eye[a]) ** 2 for a in range(3))
        up_sq = sum(up[a] ** 2 for a in range(3))
        if (not finite or not (sight > 0.0) or not (up_sq > 0.0)
                or not (0.0 < fov < 180.0)
                or (parallel and not (ortho_height > 0.0))):
            return None
        return {
            'eye': eye,
            'target': target,
            'up': up,
            'fov': fov,
            'parallel': parallel,
            'ortho_height': ortho_height,
        }


def _camera_end(data: bytes, ver: int) -> Optional[int]:
    m = _CAMERA_DECL_RE.search(data)
    if m is None:
        return None
    r = _R(data, m.end())
    r.raw(137)
    r.u16()
    r.utf16()
    r.raw(33 if ver >= 6 else 10)
    return r.pos


def _model_face_colors(data: bytes, ver: int):
    """``(front, back)`` - the model's face colours as SketchUp shows them on
    an unpainted face's front and back side, each ``(r, g, b)`` - or ``None``
    when this reader does not know where the file keeps them."""
    distance = _FACE_COLORS_AFTER_CAMERA.get(ver)
    if distance is None:
        return None
    cam_end = _camera_end(data, ver)
    if cam_end is None:
        return None
    at = cam_end + distance
    rgba = data[at:at + 8]
    if len(rgba) != 8 or rgba[3] != 0xFF or rgba[7] != 0xFF:
        return None  # not the two opaque colours this layout puts there
    return tuple(rgba[0:3]), tuple(rgba[4:7])


def _model_color_by_tag(data: bytes, ver: int) -> bool:
    """Whether SketchUp's "Color by Tag" (``DisplayColorByLayer``) setting is
    enabled in a classic file's ``CRenderingOptions`` header block (SketchUp 4
    to 2020), or ``False`` when off or absent (openskp#697)."""
    distance = _COLOR_BY_TAG_AFTER_CAMERA.get(ver)
    if distance is None:
        return False
    cam_end = _camera_end(data, ver)
    if cam_end is None:
        return False
    at = cam_end + distance
    if at >= len(data) or data[at] > 1:
        return False
    return data[at] == 1


def _read_classic_header_model_description(data: bytes) -> str:
    """Read the CSketchUpModel header description string right before SUOptionsManager."""
    eovm_marker = 'End-Of-Version-Map'.encode('utf-16-le')
    idx = data.find(eovm_marker, 0, 8192)
    if idx < 0:
        return ''
    start = idx + len(eovm_marker)
    for opt_name in ('NamedOptions', 'UnitsOptions'):
        opt_bytes = opt_name.encode('utf-16-le')
        opt_idx = data.find(opt_bytes, start, start + 16384)
        if opt_idx < 0:
            continue
        hdr_pos = opt_idx - 12
        if hdr_pos <= start or data[opt_idx - 4:opt_idx - 1] != _STR_MARKER:
            continue
        for back in range(4, min(hdr_pos - start, 4100) + 1, 2):
            cand = hdr_pos - back
            if data[cand:cand + 3] == _STR_MARKER:
                try:
                    rr = _R(data, cand)
                    val = rr.utf16()
                    if rr.pos == hdr_pos:
                        return val
                except (LegacyParseError, UnicodeDecodeError, IndexError, struct.error):
                    continue
        break
    return ''


def _premodel_attribute_dictionaries(
    data: bytes, _out_model_props: Optional[Dict[str, Any]] = None,
) -> Dict[str, Dict[str, Any]]:
    """The MODEL's own attribute dictionaries of a classic file.

    They sit in the region before the material manager that ``_walk`` never
    walks (the model header: thumbnail, attribute containers, camera,
    rendering options …). A component saved as its own file keeps there what
    SketchUp's Dynamic Components extension stored on the component's
    definition — ``dynamic_attributes`` with the formulas and options the
    parts refer to as ``Name!Attr`` — so a file of a dynamic component read
    without them loses its top level.

    The region is not walked, so the store-map numbering is learned from the
    bytes: the first CAttributeContainer is a new-class record, followed by
    its first CAttributeNamed new-class record (slots b, b+1, b+2); every
    later dictionary is a class-ref to b+2, which gives b. Later containers
    are the class-refs to b that read as one. Returns ``{name: {key: value}}``
    with the dictionaries of every container found, ``{}`` when none."""
    ver_m = re.search(rb'\{(\d+)\.', data[:0x60].replace(b'\x00', b''))
    if not ver_m:
        return {}
    ver = int(ver_m.group(1))
    end = len(data)
    for name in (b'CMaterial', b'CLayer', b'CComponentDefinition'):
        m = re.search(re.escape(b'\xff\xff') + b'..'
                      + re.escape(struct.pack('<H', len(name)) + name),
                      data, re.DOTALL)
        if m:
            end = min(end, m.start())
    cls = data.find(b'\xff\xff', 0, end)
    while cls >= 0 and data[cls + 4:cls + 25] != b'\x13\x00CAttributeContainer':
        cls = data.find(b'\xff\xff', cls + 1, end)
    if cls < 0:
        return {}

    pid = rb'\x00' if ver >= 17 else b''
    named_refs: Dict[int, int] = {}
    for m in re.finditer(rb'(?=([\x01-\xff][\x80-\xff])\x00\x00' + pid
                         + rb'....\xff\xfe\xff)', data[cls:end], re.DOTALL):
        tag = int.from_bytes(m.group(1), 'little') & 0x7FFF
        named_refs[tag] = named_refs.get(tag, 0) + 1
    named = max(named_refs, key=named_refs.get) if named_refs else 3
    base = max(named - 2, 1)

    ar = _Archive(data, ver)
    ar.readers.update(_READERS)
    ar.next_slot = base
    ar.walk_base = base
    r = ar.r
    containers = []
    r.pos = cls
    _, n, v = ar.read_object(r)
    if n == 'CAttributeContainer' and isinstance(v, dict):
        containers.append(v)
    cslot = ar.class_slot.get('CAttributeContainer')
    if not (containers and containers[0].get('children')):
        m_nd = re.search(rb'\xff\xff..\x0f\x00CAttributeNamed', data[r.pos:end], re.DOTALL)
        if m_nd is not None:
            nd_abs = r.pos + m_nd.start()
            back = 5 if ver >= 17 else 4
            if nd_abs >= back:
                cand_ref = struct.unpack_from('<H', data, nd_abs - back)[0]
                if (cand_ref & 0x8000) != 0 and cand_ref != 0xFFFF:
                    cslot = cand_ref & 0x7FFF
                    ar.class_slot['CAttributeContainer'] = cslot
                    ar.slots[cslot] = ('class', 'CAttributeContainer', 0)
                    if named_refs:
                        ar.next_slot = max(named - 1, cslot + 1)
    if cslot is not None:
        tag = struct.pack('<H', 0x8000 | cslot)
        pos = r.pos
        while True:
            pos = data.find(tag, pos, end)
            if pos < 0:
                break
            saved = ar.next_slot
            try:
                r.pos = pos
                _, n, v = ar.read_object(r)
            except (LegacyParseError, struct.error, IndexError,
                    UnicodeDecodeError, ValueError):
                ar.next_slot = saved
                pos += 1
                continue
            if n == 'CAttributeContainer' and isinstance(v, dict):
                containers.append(v)
            pos = max(r.pos, pos + 1)
    out: Dict[str, Dict[str, Any]] = {}
    for c in containers:
        for name, entries in _extract_legacy_attribute_dictionaries(c).items():
            out.setdefault(name, {}).update(entries)
    # ``ModelProperties`` (Name, Description, IsDynamic, ...) is SketchUp's own
    # model-info record. It is stored in a container, but SketchUp's API does
    # not list it among the model's attribute dictionaries (checked with the
    # SDK on 440 corpus files: absent every time it is stored), so it is not
    # one here either.
    model_props = out.pop('ModelProperties', None)
    if _out_model_props is not None and isinstance(model_props, dict):
        _out_model_props.update(model_props)
    return out


def full_parse_legacy(skp_path: str) -> Dict[str, Any]:
    """Parse a classic MFC ``.skp`` into the ``full_parse`` dict shape."""
    t0 = time.monotonic()
    with open(skp_path, 'rb') as f:
        data = f.read()
    logger.info("Parsing legacy %s (%d bytes)", skp_path, len(data))

    version = 'unknown'
    second = data.find(_STR_MARKER, 4)
    if second > 0:
        text = data[second + 4:second + 100].decode('utf-16-le', errors='ignore')
        if '{' in text and '}' in text:
            version = text[text.find('{'):text.find('}') + 1]
    logger.debug("Detected legacy version %s", version)

    try:
        ar, root, layers, materials = _walk(data)
    except (SkpParseError, RecursionError, MemoryError):
        raise
    except Exception as e:
        raise SkpParseError(
            f"legacy .skp parse failed: {e}", stage="legacy_walk") from e
    logger.debug(
        "Legacy walk complete: %d materials, %d layers", len(materials), len(layers))
    if ar.unread_root_entities:
        logger.warning(
            "Classic .skp root entity list stopped early after %d entities "
            "(%d unread): this file was read only in part",
            len(root),
            ar.unread_root_entities,
        )

    slots = ar.slots

    # Definitions an Image entity (CImage) places - a legacy file encodes
    # "this definition is an Image" purely by which KIND of entity places
    # it (CImage vs CComponentInstance/CGroup), not by a byte on the
    # definition itself (unlike the VFF path's 8315 kind-byte sub-tag).
    # Scanned before the definitions loop below so is_image can be set
    # correctly the first time a definition is built, matching the VFF
    # reader's Definition.is_image field.
    image_def_ids = {
        ent[2]['def'] for ent in slots.values()
        if ent[0] == 'obj' and ent[1] == 'CImage' and ent[2]
    }

    # materials — keyed by name like the VFF path
    mats: Dict[str, Any] = {}
    material_id_to_name: Dict[int, str] = {}
    for s, v in materials:
        rgba = v.get('rgba', (128, 128, 128, 255))
        # the stored f64 is a TRANSPARENCY (0 = opaque), gated by the
        # trailing use-flag byte; expose opacity like the VFF path.
        # SketchUp ignores CMaterial's 4th RGBA byte (it always writes 255
        # and reads opacity solely from the f64 + use_opacity flag, #837),
        # so colour alpha stays 255 here just like VFF and textured CMaterial.
        if v.get('use_opacity'):
            trans = min(max(1.0 - v['opacity'], 0.0), 1.0)
        else:
            trans = 1.0
        colorized = v.get('colorized', False)
        mat_obj: Dict[str, Any] = {
            'name': v['name'],
            'color': {'r': rgba[0], 'g': rgba[1], 'b': rgba[2], 'a': 255},
            'transparency': trans,
            'colorized': colorized, 'colorize_type': v.get('colorize_type', 0),
            'owner_type': v.get('owner_type', 0),
            'slot': s,
            'attribute_dictionaries': _extract_legacy_attribute_dictionaries(v.get('attrs')),
        }
        if 'tex_dib' in v:
            dib = slots.get(v['tex_dib']) if v['tex_dib'] is not None else None
            tex_data = dib[2]['data'] if dib and dib[2] else v.get('tex_data')
            head4 = (tex_data or b'')[:4]
            ext = '.png' if head4 == b'\x89PNG' else ('.tif' if head4 in (b'II*\x00', b'MM\x00*') else '.jpg')
            fname = v.get('tex_file') or (v['name'] + ext)
            mat_obj['texture'] = {'filename': fname,
                                  'x_scale': v['tex_w'], 'y_scale': v['tex_h'],
                                  'data': tex_data}
        mats[v['name']] = mat_obj
        material_id_to_name[s] = v['name']

    # layers
    layer_colors = {}
    layer_hidden = {}
    layer_line_styles = {}
    layer_attribute_dicts = {}
    layer_id_to_name = {}
    for s, v in layers:
        rgba = v.get('rgba', (136, 136, 136, 255))
        layer_colors[v['name']] = (rgba[0], rgba[1], rgba[2])
        layer_hidden[v['name']] = bool(v.get('hidden', 0))
        if v.get('line_style'):
            layer_line_styles[v['name']] = v['line_style']
        ldicts = _extract_legacy_attribute_dictionaries(v.get('attrs'))
        if ldicts:
            layer_attribute_dicts[v['name']] = ldicts
        layer_id_to_name[s] = v['name']
    if 'Layer0' not in layer_colors:
        layer_colors['Layer0'] = (136, 136, 136)
    if 'Layer0' not in layer_hidden:
        layer_hidden['Layer0'] = False

    # definitions
    defs_dict: Dict[Any, Any] = {}
    processed = 0
    current_slot: Optional[int] = None
    try:
        for s, ent in slots.items():
            current_slot = s
            if ent[0] == 'obj' and ent[1] == 'CComponentDefinition' and ent[2]:
                d = ent[2]
                b = _Builder()
                _fill_builder(b, d['ents'], slots, ar.pids, ar)
                defs_dict[s] = {'guid': d['guid'], 'name': d['name'],
                                'description': d.get('description', ''),
                                'is_image': s in image_def_ids,
                                'is_group': d.get('is_group', False),
                                'always_faces_camera': d.get('faces_camera', False),
                                'shadows_face_sun': d.get('shadows_face_sun', False),
                                'attribute_dictionaries':
                                    _extract_legacy_attribute_dictionaries(d.get('attrs')),
                                'builder': b}
                processed += 1
                if processed % _PROGRESS_INTERVAL == 0:
                    logger.debug("Processed %d component definitions", processed)
    except (SkpParseError, RecursionError, MemoryError):
        raise
    except Exception as e:
        raise SkpParseError(
            f"Failed while building component definitions: {e}",
            stage="legacy_defs", definition_id=current_slot,
        ) from e

    root_builder = _Builder()
    try:
        _fill_builder(root_builder, root, slots, ar.pids, ar)
    except (SkpParseError, RecursionError, MemoryError):
        raise
    except Exception as e:
        raise SkpParseError(
            f"Failed while building root entities: {e}",
            stage="legacy_defs", definition_id="ROOT",
        ) from e
    model_props_raw: Dict[str, Any] = {}
    try:
        model_attribute_dicts = _premodel_attribute_dictionaries(data, model_props_raw)
    except (RecursionError, MemoryError):
        raise
    except Exception:  # noqa: BLE001 - the model's dictionaries are optional
        logger.debug("model attribute dictionaries unreadable", exc_info=True)
        model_attribute_dicts = {}
    model_name = model_props_raw.get('Name') if isinstance(model_props_raw.get('Name'), str) else ''
    model_desc = model_props_raw.get('Description') if isinstance(model_props_raw.get('Description'), str) else ''
    if not model_desc:
        model_desc = _read_classic_header_model_description(data)
    defs_dict['ROOT'] = {'guid': 'ROOT', 'name': 'ROOT_MODEL',
                         'builder': root_builder,
                         'attribute_dictionaries': model_attribute_dicts}
    try:
        face_colors = _model_face_colors(data, ar.ver)
    except (LegacyParseError, struct.error, IndexError, UnicodeDecodeError, ValueError):
        logger.debug("model face colours unreadable", exc_info=True)
        face_colors = None
    try:
        color_by_tag = _model_color_by_tag(data, ar.ver)
    except (LegacyParseError, struct.error, IndexError, UnicodeDecodeError, ValueError):
        logger.debug("model color_by_tag unreadable", exc_info=True)
        color_by_tag = False

    try:
        camera = _read_model_camera(data, ar.walk_start)
    except (RecursionError, MemoryError):
        raise
    except Exception:
        camera = None

    tail = ar.r.pos
    try:
        pages = _read_page_list(data, ar)
        if pages is None:
            pages = _scan_pages(data, ar)
    except (RecursionError, MemoryError):
        raise
    except Exception:
        pages = []
    styles = _read_model_styles(data, tail)

    classic_def_byte_sizes: Dict[int, int] = {}
    for s, ent in slots.items():
        if ent[0] == 'obj' and ent[1] == 'CComponentDefinition' and isinstance(ent[2], dict):
            classic_def_byte_sizes[s] = int(ent[2].get('byte_size', 0))
    classic_mat_byte_sizes: Dict[int, int] = {
        s: int(v.get('byte_size', 0)) for s, v in materials
    }
    classic_styles_bytes = sum(int(st.get('byte_size', 0)) for st in styles)
    classic_size_stats = {
        'file_bytes': len(data),
        'root_bytes': ar.root_bytes,
        'def_byte_sizes': classic_def_byte_sizes,
        'mat_byte_sizes': classic_mat_byte_sizes,
        'attr_dict_stats': {k: tuple(v) for k, v in ar.attr_dict_stats.items()},
        'styles_bytes': classic_styles_bytes,
        'total_dib_bytes': ar.dib_bytes,
    }

    logger.info(
        "Parse complete: %s (%d defs, %.2fs)",
        skp_path, len(defs_dict), time.monotonic() - t0,
    )

    return {
        'model_name': model_name,
        'model_description': model_desc,
        'model_attribute_dictionaries': model_attribute_dicts,
        'version': version,
        'dimensions': [d for d in root_builder.dimensions
                       if d.get('a') and d.get('b')],
        'layer_colors': layer_colors,
        'layer_hidden': layer_hidden,
        'layer_line_styles': layer_line_styles,
        'layer_attribute_dictionaries': layer_attribute_dicts,
        'layer_id_to_name': layer_id_to_name,
        'material_id_to_name': material_id_to_name,
        'materials': mats,
        'materials_by_folder': {},
        'defs_dict': defs_dict,
        'elements': [],
        'pages': pages,
        'camera': camera,
        'thumbnail_data': None,
        'styles': styles,
        'face_colors': face_colors,
        'color_by_tag': color_by_tag,
        'unread_root_entities': ar.unread_root_entities,
        # Legacy (pre-2021 MFC) files carry no meta/meta.dat container -
        # that's a VFF/ZIP-only construct - so there is no known source
        # for the model's unit-system string here.
        'units': None,
        'classic_size_stats': classic_size_stats,
    }


# ── Model styles (#739) ──────────────────────────────────────────────────


def _spell_ryu_general(digits: str, exp10: int, neg: bool) -> str:
    digits = digits.rstrip('0') or '0'
    sci_mant = digits if len(digits) == 1 else f"{digits[0]}.{digits[1:]}"
    exp_sign = '+' if exp10 >= 0 else '-'
    sci = f"{sci_mant}e{exp_sign}{abs(exp10):02d}"
    if -10 <= exp10 <= 30:
        dlen = len(digits)
        if exp10 >= dlen - 1:
            fixed = digits + ('0' * (exp10 - dlen + 1))
        elif exp10 >= 0:
            split = exp10 + 1
            fixed = f"{digits[:split]}.{digits[split:]}"
        else:
            fixed = '0.' + ('0' * (-exp10 - 1)) + digits
        chosen = fixed if len(fixed) <= len(sci) else sci
    else:
        chosen = sci
    return f"-{chosen}" if neg else chosen


def _spell_f32(raw4: bytes) -> str:
    bits = struct.unpack('<I', raw4)[0]
    val = struct.unpack('<f', raw4)[0]
    neg = bool(bits >> 31)
    if math.isnan(val):
        return 'nan'
    if math.isinf(val):
        return '-inf' if neg else 'inf'
    aval = abs(val)
    if aval == 0.0:
        return '-0' if neg else '0'
    target = struct.pack('<f', aval)
    for prec in range(1, 10):
        cand = format(aval, f'.{prec - 1}e')
        if struct.pack('<f', float(cand)) == target:
            mant, exp_s = cand.split('e')
            return _spell_ryu_general(mant.replace('.', ''), int(exp_s), neg)
    mant, exp_s = format(aval, '.8e').split('e')
    return _spell_ryu_general(mant.replace('.', ''), int(exp_s), neg)


def _spell_f64(val: float) -> str:
    if math.isnan(val):
        return 'nan'
    neg = math.copysign(1.0, val) < 0
    if math.isinf(val):
        return '-inf' if neg else 'inf'
    aval = abs(val)
    if aval == 0.0:
        return '-0' if neg else '0'
    s = repr(aval)
    if 'e' in s:
        mant, exp_s = s.split('e')
        return _spell_ryu_general(mant.replace('.', ''), int(exp_s), neg)
    int_p, _, frac_p = s.partition('.')
    if int_p != '0':
        exp10 = len(int_p) - 1
        digits = int_p + frac_p
    else:
        stripped = frac_p.lstrip('0')
        exp10 = -(len(frac_p) - len(stripped) + 1)
        digits = stripped
    return _spell_ryu_general(digits, exp10, neg)


def _read_style_value(r: _R, vtype: int) -> Optional[str]:
    if vtype == 1:
        return '1' if r.u8() else '0'
    if vtype == 3:
        return str(struct.unpack('<h', r.raw(2))[0])
    if vtype in (4, 5):
        return str(struct.unpack('<i', r.raw(4))[0])
    if vtype == 6:
        return _spell_f32(r.raw(4))
    if vtype == 7:
        return _spell_f64(r.f64())
    return None


def _style_head_precedes(data: bytes, at: int) -> bool:
    if at < 16:
        return False
    guid = at - 16

    def _tag_ends_at(q: int) -> bool:
        if q < 2:
            return False
        if data[q - 1] & 0x80:
            return data[q - 1] != 0xFF or data[q - 2] != 0xFF
        return q >= 9 and data[q - 9:q] == b'CSkpStyle'

    def _null_attrs_end_at(q: int) -> bool:
        return q >= 2 and data[q - 1] == 0 and data[q - 2] == 0 and _tag_ends_at(q - 2)

    if _null_attrs_end_at(guid):
        return True
    for k in range(9):
        if guid >= k + 1 and data[guid - k - 1].bit_count() == k and _null_attrs_end_at(guid - k - 1):
            return True
    return False


def _read_style_string(r: _R) -> Optional[str]:
    p = r.pos
    d = r.data
    if p + 4 > len(d) or d[p] != 0xFF or d[p + 1] != 0xFE or d[p + 2] != 0xFF:
        return None
    chars = d[p + 3]
    if chars == 255:
        if p + 6 > len(d):
            return None
        chars = struct.unpack_from('<H', d, p + 4)[0]
    if chars > 4096:
        return None
    return r.utf16()


def _read_model_style(data: bytes, at: int):
    if not _style_head_precedes(data, at):
        return None
    try:
        r = _R(data, at)
        if _read_style_string(r) is None:
            return None
        r.u32()
        name = _read_style_string(r)
        if name is None:
            return None
        description = _read_style_string(r)
        if description is None:
            return None
        count = r.u32()
        if count < 8 or count > 512:
            return None
        items: Dict[int, Dict[str, Any]] = {}
        front_color = None
        back_color = None
        last_id = 0
        for _ in range(count):
            oid = r.u32()
            values = r.u32()
            if oid < 1000 or oid > 0xFFFF or oid <= last_id or values > 4:
                return None
            last_id = oid
            for j in range(values):
                vtype = r.u32()
                value_at = r.pos
                val = _read_style_value(r, vtype)
                if val is None:
                    return None
                if j > 0:
                    continue
                if oid in (2002, 2003) and vtype in (4, 5):
                    n = struct.unpack_from('<I', data, value_at)[0]
                    c = (n & 0xFF, (n >> 8) & 0xFF, (n >> 16) & 0xFF)
                    if oid == 2002:
                        front_color = c
                    else:
                        back_color = c
                items[oid] = {'type': vtype, 'value': val}
        return (
            {
                'name': name,
                'description': description,
                'front_color': front_color,
                'back_color': back_color,
                'items': items,
                'folder': '',
                'active': False,
                'working_copy': False,
                'modified': False,
                'byte_size': r.pos - (at - 16),
            },
            r.pos,
        )
    except (LegacyParseError, struct.error, IndexError):
        return None


def _read_model_styles(data: bytes, tail: int) -> list:
    styles = []
    guids = []
    i = max(tail, 16)
    while True:
        idx = data.find(b'\xff\xfe\xff', i)
        if idx < 0:
            break
        res = _read_model_style(data, idx)
        if res is None:
            i = idx + 1
            continue
        style, end = res
        guids.append(data[idx - 16:idx])
        styles.append(style)
        i = end
    if len(styles) < 2:
        if styles:
            styles[0]['active'] = True
        return styles
    copy = len(styles) - 1
    styles[copy]['working_copy'] = True
    current = copy
    for idx in range(copy):
        if guids[idx] == guids[copy]:
            current = idx
            break
    if current == copy:
        for idx in range(copy):
            if styles[idx]['name'] == styles[copy]['name']:
                current = idx
                break
    if current == copy and copy == 1:
        current = 0
    if current == copy:
        return styles
    styles[current]['active'] = True
    styles[current]['modified'] = styles[current]['items'] != styles[copy]['items']
    return styles
