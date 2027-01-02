"""File provenance report for SketchUp ``.skp`` files (#731).

Extracts what a ``.skp`` file (2021+ VFF or classic MFC SketchUp 3–2020)
records about where it came from — each value paired with the exact binary
record, TLV tag path, or ZIP entry it was read from and the entity it belongs
to — and derives user-folder names, drive letters, network shares, and implied
operating systems from the stored file paths.

The report records only what is stored in the file and never guesses authorship
or history beyond what the bytes state.
"""

from __future__ import annotations

import datetime
import math
import os
import pathlib
import re
import struct
import sys
import uuid
import zipfile
from dataclasses import dataclass
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple
from urllib.parse import unquote

import defusedxml.ElementTree as ET
from defusedxml.common import DefusedXmlException

from ._core import (
    _PROP_CONTAINER_TAGS,
    _extract_raw_material_xml_name,
    _find_tag,
    _validate_zip_entry_size,
    iter_top_level_lazy,
    parse_tlv_recursive,
    parse_var_int,
    read_u32,
)
from .errors import SkpParseError
from .legacy import (
    LegacyParseError,
    _Archive,
    _PAGE_DECL_RE,
    _PageClasses,
    _R,
    _READERS,
    _STR_MARKER,
    _STYLE_VALUE_SIZES,
    _read_page_list,
    _read_page_record,
    _read_tag,
    _scan_pages,
    _skip_pid,
    _walk,
    is_legacy,
)

__all__ = [
    "ProvenanceSource",
    "ProvenanceItem",
    "DerivedPathSummary",
    "ProvenanceReport",
    "provenance_report",
]

# IFC / SketchUp 22-character Base64 alphabet used by SUComponentDefinitionGetGuid.
_IFC_GUID_CHARS = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz_$"

# Attribute dictionaries written by SketchUp's own C++ core rather than third-party
# plugins or extensions. GeoReference, GSU_ContributorsInfo, and 3DWarehouse have
# dedicated provenance kinds; ModelProperties is SketchUp's internal model-info
# record (reported via model_name / model_description).
_SKETCHUP_BUILTIN_DICTS = frozenset(
    {
        "ModelProperties",
        "GeoReference",
        "GSU_ContributorsInfo",
        "3DWarehouse",
        "temp",
        "TempShadowInfo",
        "SU_DefinitionSet",
        "SU_InstanceSet",
        "AppliedSchemaTypes",
    }
)

_PATH_KINDS = frozenset(
    {
        "model_path",
        "texture_path",
        "definition_path",
        "image_path",
        "style_path",
        "classification_path",
    }
)

# Container tags walked eagerly in VFF model.dat for provenance. Heavy geometry
# pools (8913 vertices, 8A13 edges, 8B13 faces, 9113/9213 guides, 9613/9713
# curves) are deliberately left as leaf slices and entered only when needed
# (is_image face material lookup, or rare B436 dictionaries on faces/edges).
_VFF_PROV_CONTAINERS = frozenset(
    {
        "F401",
        "F701",
        "D430",
        "D530",
        "C832",
        "F801",
        "983A",
        "993A",
        "8C3C",
        "F901",
        "7017",
        "7117",
        "7C15",
        "F601",
        "8813",
        "8C13",
        "8D13",
        "4C1D",
        "9013",
        "401F",
        "6419",
        "D007",
        "9313",
        "5C44",
        "9813",
        "F055",
        "9913",
        "CC5B",
        "D859",
        "0402",
        "9065",
        "0502",
        "8467",
        "0602",
        "7869",
        "7969",
        "7B69",
        "6C6B",
        "0702",
        "606D",
        "616D",
        "4871",
        "4E71",
        "546F",
    }
)

_ASSET_EXTENSIONS = frozenset(
    {
        "png",
        "jpg",
        "jpeg",
        "gif",
        "bmp",
        "tif",
        "tiff",
        "webp",
        "svg",
        "hdr",
        "exr",
        "dds",
        "tga",
        "skp",
        "skb",
        "style",
        "layout",
        "dxf",
        "dwg",
        "ifc",
        "glb",
        "gltf",
        "obj",
        "mtl",
        "stl",
        "ply",
        "fbx",
        "3ds",
        "dae",
        "pdf",
        "zip",
    }
)

_URL_RE = re.compile(
    r"(?:https?://[^\s<>\"')\]}]+|(?<![A-Za-z0-9@:/\\])www\.[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+(?:/[^\s<>\"')\]}]*)?)",
    re.IGNORECASE,
)
_EMAIL_LOCAL_CHARS = frozenset(
    "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789._%+-"
)
_EMAIL_DOMAIN_CHARS = frozenset(
    "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789.-"
)

_WIN_USERS_RE = re.compile(r"^[A-Za-z]:[\\/]Users[\\/]([^\\/]+)(?:[\\/]|$)", re.IGNORECASE)
_WIN_DOCSET_RE = re.compile(
    r"^[A-Za-z]:[\\/]Documents and Settings[\\/]([^\\/]+)(?:[\\/]|$)", re.IGNORECASE
)
_MAC_USERS_RE = re.compile(r"^/Users/([^/]+)(?:/|$)")
_LINUX_HOME_RE = re.compile(r"^/home/([^/]+)(?:/|$)")
_DRIVE_RE = re.compile(r"^([A-Za-z]):(?:[\\/]|$)")
_UNC_BACKSLASH_RE = re.compile(r"^\\\\([^\\/\s]+)\\([^\\/\s]+)")
_UNC_SLASH_RE = re.compile(r"^//([^/\s]+)/([^/\s]+)")


def _utc_iso(ts: int) -> str:
    return datetime.datetime.fromtimestamp(ts, tz=datetime.timezone.utc).strftime(
        "%Y-%m-%dT%H:%M:%SZ"
    )


def _win16_to_uuid_str(raw16: bytes) -> str:
    return str(uuid.UUID(bytes_le=raw16))


def _win16_to_ifc_guid(raw16: bytes) -> str:
    big16 = uuid.UUID(bytes_le=raw16).bytes
    num = int.from_bytes(big16, "big")
    return "".join(
        _IFC_GUID_CHARS[(num >> (i * 6)) & (0x3 if i == 21 else 0x3F)]
        for i in range(21, -1, -1)
    )


def _hex32_to_ifc_guid(hex32: str) -> str:
    big16 = bytes.fromhex(hex32)
    num = int.from_bytes(big16, "big")
    return "".join(
        _IFC_GUID_CHARS[(num >> (i * 6)) & (0x3 if i == 21 else 0x3F)]
        for i in range(21, -1, -1)
    )


def _json_safe(value: Any) -> Any:
    if isinstance(value, dict):
        return {str(k): _json_safe(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_safe(v) for v in value]
    if isinstance(value, float) and not math.isfinite(value):
        return None
    return value


@dataclass(frozen=True)
class ProvenanceSource:
    """Where a provenance item was read from (or derived from)."""

    record: str
    entity_type: str
    entity_name: str = ""

    def to_dict(self) -> Dict[str, str]:
        return {
            "record": self.record,
            "entity_type": self.entity_type,
            "entity_name": self.entity_name,
        }

    def format_short(self) -> str:
        if self.entity_name:
            return f"{self.record} | {self.entity_type} {self.entity_name!r}"
        return f"{self.record} | {self.entity_type}"


@dataclass(frozen=True)
class ProvenanceItem:
    """One stored (``derived=False``) or path-derived (``derived=True``) fact."""

    kind: str
    value: Any
    source: ProvenanceSource
    derived: bool = False

    def to_dict(self) -> Dict[str, Any]:
        out: Dict[str, Any] = {
            "kind": self.kind,
            "value": _json_safe(self.value),
            "source": self.source.to_dict(),
            "derived": self.derived,
        }
        if self.kind in ("save_time", "definition_load_time") and isinstance(
            self.value, int
        ):
            out["utc"] = _utc_iso(self.value)
        return out


@dataclass(frozen=True)
class DerivedPathSummary:
    """Facts derived strictly from the file's stored path fields."""

    user_folders: Tuple[str, ...]
    distinct_user_folder_count: int
    drive_letters: Tuple[str, ...]
    distinct_drive_letter_count: int
    network_shares: Tuple[str, ...]
    distinct_network_share_count: int
    operating_systems: Tuple[str, ...]
    distinct_operating_system_count: int
    items: Tuple[ProvenanceItem, ...]
    dictionary_paths: Tuple[Dict[str, Any], ...] = ()

    def to_dict(self) -> Dict[str, Any]:
        return {
            "derived": True,
            "user_folders": list(self.user_folders),
            "distinct_user_folder_count": self.distinct_user_folder_count,
            "drive_letters": list(self.drive_letters),
            "distinct_drive_letter_count": self.distinct_drive_letter_count,
            "network_shares": list(self.network_shares),
            "distinct_network_share_count": self.distinct_network_share_count,
            "operating_systems": list(self.operating_systems),
            "distinct_operating_system_count": self.distinct_operating_system_count,
            "dictionary_paths": list(self.dictionary_paths),
            "items": [item.to_dict() for item in self.items],
        }


@dataclass(frozen=True)
class ProvenanceReport:
    """Complete provenance report for a ``.skp`` file."""

    file: str
    format: str
    sketchup_version: str
    file_guid: str
    model_name: str
    model_description: str
    items: Tuple[ProvenanceItem, ...]
    derived: DerivedPathSummary
    unread_root_entities: int = 0

    def items_of_kind(self, kind: str) -> Tuple[ProvenanceItem, ...]:
        return tuple(item for item in self.items if item.kind == kind)

    @property
    def definition_guids(self) -> Tuple[ProvenanceItem, ...]:
        return self.items_of_kind("definition_guid")

    @property
    def save_times(self) -> Tuple[ProvenanceItem, ...]:
        return tuple(
            item
            for item in self.items
            if item.kind in ("save_time", "definition_load_time")
        )

    @property
    def save_clients(self) -> Tuple[ProvenanceItem, ...]:
        return self.items_of_kind("save_client")

    @property
    def contributor_records(self) -> Tuple[ProvenanceItem, ...]:
        return self.items_of_kind("contributor_record")

    @property
    def paths(self) -> Tuple[ProvenanceItem, ...]:
        return tuple(item for item in self.items if item.kind in _PATH_KINDS)

    @property
    def texture_paths(self) -> Tuple[ProvenanceItem, ...]:
        return self.items_of_kind("texture_path")

    @property
    def definition_paths(self) -> Tuple[ProvenanceItem, ...]:
        return self.items_of_kind("definition_path")

    @property
    def image_paths(self) -> Tuple[ProvenanceItem, ...]:
        return self.items_of_kind("image_path")

    @property
    def model_paths(self) -> Tuple[ProvenanceItem, ...]:
        return self.items_of_kind("model_path")

    @property
    def style_paths(self) -> Tuple[ProvenanceItem, ...]:
        return self.items_of_kind("style_path")

    @property
    def classification_paths(self) -> Tuple[ProvenanceItem, ...]:
        return self.items_of_kind("classification_path")

    @property
    def geolocation(self) -> Tuple[ProvenanceItem, ...]:
        return self.items_of_kind("geolocation")

    @property
    def warehouse_dictionaries(self) -> Tuple[ProvenanceItem, ...]:
        return self.items_of_kind("warehouse_dictionary")

    @property
    def plugin_dictionaries(self) -> Tuple[ProvenanceItem, ...]:
        return self.items_of_kind("plugin_dictionary")

    @property
    def email_addresses(self) -> Tuple[ProvenanceItem, ...]:
        return self.items_of_kind("email_address")

    @property
    def web_addresses(self) -> Tuple[ProvenanceItem, ...]:
        return self.items_of_kind("web_address")

    def to_dict(self) -> Dict[str, Any]:
        return {
            "file": self.file,
            "format": self.format,
            "sketchup_version": self.sketchup_version,
            "file_guid": self.file_guid,
            "model_name": self.model_name,
            "model_description": self.model_description,
            "unread_root_entities": self.unread_root_entities,
            "items": [item.to_dict() for item in self.items],
            "derived": self.derived.to_dict(),
        }

    def format_text(self) -> str:
        lines: List[str] = []
        fmt_items = self.items_of_kind("format")
        ver_items = self.items_of_kind("sketchup_version")
        guid_items = self.items_of_kind("file_guid")
        lines.append(f"File:             {self.file}")
        if fmt_items:
            lines.append(
                f"Format:           {self.format}  [{fmt_items[0].source.format_short()}]"
            )
        else:
            lines.append(f"Format:           {self.format}")
        if ver_items:
            lines.append(
                f"SketchUp version: {self.sketchup_version}  [{ver_items[0].source.format_short()}]"
            )
        else:
            lines.append(f"SketchUp version: {self.sketchup_version}")
        if guid_items:
            lines.append(
                f"File GUID:        {self.file_guid}  [{guid_items[0].source.format_short()}]"
            )
        name_items = self.items_of_kind("model_name")
        if name_items:
            for it in name_items:
                lines.append(
                    f"Model name:       {it.value!r}  [{it.source.format_short()}]"
                )
        else:
            lines.append("Model name:       (empty)")
        desc_items = self.items_of_kind("model_description")
        if desc_items:
            for it in desc_items:
                lines.append(
                    f"Model desc:       {it.value!r}  [{it.source.format_short()}]"
                )
        else:
            lines.append("Model desc:       (empty)")
        if self.unread_root_entities:
            lines.append(
                f"Unread entities:  {self.unread_root_entities} root entities were not read"
            )

        clients = self.save_clients
        if clients:
            lines.append("")
            lines.append(f"Save-history client strings ({len(clients)}):")
            for it in clients:
                lines.append(f"  - {it.value!r}  [{it.source.format_short()}]")

        times = self.save_times
        lines.append("")
        lines.append(f"Stored save/load times ({len(times)}):")
        if times:
            for it in times:
                lines.append(
                    f"  - [{it.kind}] {_utc_iso(it.value)} ({it.value})  [{it.source.format_short()}]"
                )
        else:
            lines.append("  (none)")

        def_guids = self.definition_guids
        lines.append("")
        lines.append(f"Definition GUIDs ({len(def_guids)}):")
        if def_guids:
            for it in def_guids:
                lines.append(f"  - {it.value}  [{it.source.format_short()}]")
        else:
            lines.append("  (none)")

        contribs = self.contributor_records
        lines.append("")
        lines.append(f"Contributor records (GSU_ContributorsInfo) ({len(contribs)}):")
        if contribs:
            for it in contribs:
                lines.append(f"  - {it.value}  [{it.source.format_short()}]")
        else:
            lines.append("  (none)")

        stored_paths = self.paths
        lines.append("")
        lines.append(f"Stored paths ({len(stored_paths)}):")
        if stored_paths:
            for it in stored_paths:
                lines.append(
                    f"  - [{it.kind}] {it.value}  [{it.source.format_short()}]"
                )
        else:
            lines.append("  (none)")

        d = self.derived
        lines.append("")
        lines.append("Derived from stored paths (derived):")
        uf_n = d.distinct_user_folder_count
        if uf_n == 0:
            lines.append("  0 user folders appear in stored paths.")
        elif uf_n == 1:
            lines.append("  1 user folder appears in stored paths:")
        else:
            lines.append(f"  {uf_n} different user folders appear in stored paths:")
        if uf_n > 0:
            for folder in d.user_folders:
                where = [
                    it.source.format_short()
                    for it in d.items
                    if it.kind == "derived_user_folder" and it.value == folder
                ]
                lines.append(f"    - {folder}  ({'; '.join(where)})")
        dl_n = d.distinct_drive_letter_count
        if dl_n == 0:
            lines.append("  0 drive letters appear in stored paths.")
        elif dl_n == 1:
            lines.append(
                f"  1 drive letter appears in stored paths: {d.drive_letters[0]}"
            )
        else:
            lines.append(
                f"  {dl_n} different drive letters appear in stored paths: {', '.join(d.drive_letters)}"
            )
        ns_n = d.distinct_network_share_count
        if ns_n == 0:
            lines.append("  0 network shares appear in stored paths.")
        elif ns_n == 1:
            lines.append(
                f"  1 network share appears in stored paths: {d.network_shares[0]}"
            )
        else:
            lines.append(
                f"  {ns_n} different network shares appear in stored paths: {', '.join(d.network_shares)}"
            )
        os_n = d.distinct_operating_system_count
        if os_n == 0:
            lines.append("  0 operating systems implied by stored paths.")
        elif os_n == 1:
            lines.append(
                f"  1 operating system implied by stored paths: {d.operating_systems[0]}"
            )
        else:
            lines.append(
                f"  {os_n} operating systems implied by stored paths: {', '.join(d.operating_systems)}"
            )
        if d.dictionary_paths:
            lines.append(
                f"  Attribute dictionaries holding folder paths ({len(d.dictionary_paths)}):"
            )
            for dp in d.dictionary_paths:
                owner = (
                    f"{dp['entity_type']} {dp['entity_name']!r}"
                    if dp.get("entity_name")
                    else dp["entity_type"]
                )
                lines.append(
                    f"    - {dp['dictionary']!r} on {owner}: {dp['path_count']} folder path(s)  [{dp['record']}]"
                )

        geos = self.geolocation
        lines.append("")
        lines.append(f"Geo-location ({len(geos)}):")
        if geos:
            for it in geos:
                lines.append(f"  - {it.value}  [{it.source.format_short()}]")
        else:
            lines.append("  (none)")

        wh = self.warehouse_dictionaries
        lines.append("")
        lines.append(f"3D Warehouse dictionaries ({len(wh)}):")
        if wh:
            for it in wh:
                lines.append(f"  - {it.value}  [{it.source.format_short()}]")
        else:
            lines.append("  (none)")

        plugs = self.plugin_dictionaries
        lines.append("")
        lines.append(f"Plugin dictionaries ({len(plugs)}):")
        if plugs:
            for it in plugs:
                val = it.value
                fp_note = (
                    f", {val['folder_path_count']} folder path(s)"
                    if val.get("folder_path_count")
                    else ""
                )
                lines.append(
                    f"  - {val['name']} ({val['entry_count']} entries{fp_note})  [{it.source.format_short()}]"
                )
        else:
            lines.append("  (none)")

        emails = self.email_addresses
        lines.append("")
        lines.append(f"Email addresses in stored strings ({len(emails)}):")
        if emails:
            for it in emails:
                lines.append(f"  - {it.value}  [{it.source.format_short()}]")
        else:
            lines.append("  (none)")

        urls = self.web_addresses
        lines.append("")
        lines.append(f"Web addresses in stored strings ({len(urls)}):")
        if urls:
            for it in urls:
                lines.append(f"  - {it.value}  [{it.source.format_short()}]")
        else:
            lines.append("  (none)")

        return "\n".join(lines)


# ── Path derivation & string contact scanning ────────────────────────────


def _normalize_file_uri(raw_path: str) -> str:
    p = raw_path.strip()
    if p.lower().startswith("file:///"):
        rest = unquote(p[8:])
        if _DRIVE_RE.match(rest):
            return rest
        return "/" + rest
    if p.lower().startswith("file://"):
        rest = unquote(p[7:])
        if _DRIVE_RE.match(rest):
            return rest
        return "//" + rest
    return raw_path


def _derive_from_path(raw_path: str) -> Tuple[Optional[str], Optional[str], Optional[str], Optional[str]]:
    """Return ``(user_folder, drive_letter, network_share, implied_os)`` for *raw_path*."""
    if not raw_path:
        return None, None, None, None
    p = _normalize_file_uri(raw_path)
    if re.match(r"^[A-Za-z][A-Za-z0-9+.-]*://", p):
        return None, None, None, None

    user_folder: Optional[str] = None
    drive_letter: Optional[str] = None
    network_share: Optional[str] = None
    implied_os: Optional[str] = None

    m_drive = _DRIVE_RE.match(p)
    if m_drive:
        drive_letter = f"{m_drive.group(1).upper()}:"
        implied_os = "Windows"
        m_u = _WIN_USERS_RE.match(p) or _WIN_DOCSET_RE.match(p)
        if m_u:
            user_folder = m_u.group(1)
        return user_folder, drive_letter, network_share, implied_os

    m_unc = _UNC_BACKSLASH_RE.match(p) or _UNC_SLASH_RE.match(p)
    if m_unc:
        network_share = f"\\\\{m_unc.group(1)}\\{m_unc.group(2)}"
        implied_os = "Windows"
        return user_folder, drive_letter, network_share, implied_os

    if p.startswith("/"):
        m_mac = _MAC_USERS_RE.match(p)
        if m_mac:
            return m_mac.group(1), None, None, "macOS"
        m_lin = _LINUX_HOME_RE.match(p)
        if m_lin:
            return m_lin.group(1), None, None, "Linux"
        low = p.lower()
        if low.startswith(("/volumes/", "/library/", "/applications/", "/system/", "/private/")):
            return None, None, None, "macOS"
        if low.startswith(("/mnt/", "/media/", "/usr/", "/opt/", "/etc/")):
            return None, None, None, "Linux"
        return None, None, None, "POSIX"

    if "\\" in p:
        return None, None, None, "Windows"

    return None, None, None, None


def _build_derived_summary(all_items: Sequence[ProvenanceItem]) -> DerivedPathSummary:
    user_folders: List[str] = []
    drive_letters: List[str] = []
    network_shares: List[str] = []
    operating_systems: List[str] = []
    dictionary_paths: List[Dict[str, Any]] = []
    derived_items: List[ProvenanceItem] = []

    for p_item in all_items:
        if p_item.kind in _PATH_KINDS and isinstance(p_item.value, str):
            uf, dl, ns, ios = _derive_from_path(p_item.value)
            if uf is not None:
                if uf not in user_folders:
                    user_folders.append(uf)
                derived_items.append(
                    ProvenanceItem("derived_user_folder", uf, p_item.source, derived=True)
                )
            if dl is not None:
                if dl not in drive_letters:
                    drive_letters.append(dl)
                derived_items.append(
                    ProvenanceItem("derived_drive_letter", dl, p_item.source, derived=True)
                )
            if ns is not None:
                if ns not in network_shares:
                    network_shares.append(ns)
                derived_items.append(
                    ProvenanceItem("derived_network_share", ns, p_item.source, derived=True)
                )
            if ios is not None:
                if ios not in operating_systems:
                    operating_systems.append(ios)
                derived_items.append(
                    ProvenanceItem(
                        "derived_operating_system", ios, p_item.source, derived=True
                    )
                )
        elif (
            p_item.kind in ("plugin_dictionary", "warehouse_dictionary", "geolocation")
            and isinstance(p_item.value, dict)
            and p_item.value.get("folder_path_count", 0) > 0
        ):
            dname = str(p_item.value.get("name") or p_item.value.get("kind") or "")
            fpc = int(p_item.value["folder_path_count"])
            summary_val = {
                "dictionary": dname,
                "entity_type": p_item.source.entity_type,
                "entity_name": p_item.source.entity_name,
                "path_count": fpc,
            }
            dictionary_paths.append(
                {**summary_val, "record": p_item.source.record}
            )
            derived_items.append(
                ProvenanceItem(
                    "derived_dictionary_path",
                    summary_val,
                    p_item.source,
                    derived=True,
                )
            )

    return DerivedPathSummary(
        user_folders=tuple(user_folders),
        distinct_user_folder_count=len(user_folders),
        drive_letters=tuple(drive_letters),
        distinct_drive_letter_count=len(drive_letters),
        network_shares=tuple(network_shares),
        distinct_network_share_count=len(network_shares),
        operating_systems=tuple(operating_systems),
        distinct_operating_system_count=len(operating_systems),
        items=tuple(derived_items),
        dictionary_paths=tuple(dictionary_paths),
    )


def _clean_url(raw_url: str) -> str:
    url = raw_url.rstrip(".,;:!?")
    while url.endswith(")") and url.count(")") > url.count("("):
        url = url[:-1].rstrip(".,;:!?")
    return url


def _scan_string_for_contacts(
    text: str,
    source: ProvenanceSource,
    out: List[ProvenanceItem],
    seen: set,
) -> None:
    if not text:
        return
    low = text.lower()
    has_url_hint = "http://" in low or "https://" in low or "www." in low
    has_at = "@" in text
    if not has_url_hint and not has_at:
        return

    url_spans: List[Tuple[int, int]] = []
    if has_url_hint:
        for m in _URL_RE.finditer(text):
            cleaned = _clean_url(m.group(0))
            if cleaned:
                url_spans.append((m.start(), m.start() + len(cleaned)))
                key = ("web_address", cleaned, source)
                if key not in seen:
                    seen.add(key)
                    out.append(ProvenanceItem("web_address", cleaned, source))

    if has_at:
        n = len(text)
        idx = text.find("@")
        while idx >= 0:
            l0 = idx
            while l0 > 0 and text[l0 - 1] in _EMAIL_LOCAL_CHARS:
                l0 -= 1
            r1 = idx + 1
            while r1 < n and text[r1] in _EMAIL_DOMAIN_CHARS:
                r1 += 1
            # Trim trailing dots/hyphens so sentence-ending "a@b.com." resolves cleanly
            r_trim = r1
            while r_trim > idx + 1 and text[r_trim - 1] in ".-":
                r_trim -= 1
            prev_ok = l0 == 0 or text[l0 - 1] not in ":/"
            next_ok = r_trim == n or (
                r_trim < r1 or text[r_trim] not in _EMAIL_LOCAL_CHARS
            )
            if l0 < idx and r_trim > idx + 1 and prev_ok and next_ok:
                if not any(s <= l0 < e for s, e in url_spans):
                    domain = text[idx + 1 : r_trim]
                    labels = domain.split(".")
                    if len(labels) >= 2 and all(
                        lbl and not lbl.startswith("-") and not lbl.endswith("-")
                        for lbl in labels
                    ):
                        tld = labels[-1]
                        if (
                            2 <= len(tld) <= 24
                            and tld.isalpha()
                            and tld.lower() not in _ASSET_EXTENSIONS
                        ):
                            email = text[l0:r_trim]
                            key = ("email_address", email, source)
                            if key not in seen:
                                seen.add(key)
                                out.append(ProvenanceItem("email_address", email, source))
            idx = text.find("@", max(idx + 1, r1))


def _scan_attr_value_for_contacts(
    value: Any,
    source: ProvenanceSource,
    out: List[ProvenanceItem],
    seen: set,
) -> None:
    if isinstance(value, str):
        _scan_string_for_contacts(value, source, out, seen)
    elif isinstance(value, (list, tuple)):
        for elem in value:
            _scan_attr_value_for_contacts(elem, source, out, seen)
    elif isinstance(value, dict):
        for k, v in value.items():
            if isinstance(k, str):
                _scan_string_for_contacts(k, source, out, seen)
            _scan_attr_value_for_contacts(v, source, out, seen)


_DICT_HTTP_URL_STRIP_RE = re.compile(r"(?:https?|ftp)://[^\s<>\"')\]}]+", re.IGNORECASE)
_DICT_FOLDER_PATH_RE = re.compile(
    r"(?:"
    r"(?<![A-Za-z0-9_:])[A-Za-z]:(?:\\\\|[\\/])[^\s\\/\r\n\t\"'<>|][^\r\n\t\"'<>|]*"
    r"|\\\\(?:\\\\)?[A-Za-z0-9_.-]+\\(?:\\)?[A-Za-z0-9_$.-]+(?:[\\/]+[^\r\n\t\"'<>|]*)?"
    r"|file:///(?:[A-Za-z]:[\\/]|(?:Users|home|Volumes|private|var|Library|Applications|System|mnt|media|opt|tmp)/)[^\s\"'<>|]+"
    r"|(?<![A-Za-z0-9_.:/-])/(?:Users|home|Volumes|private/var|var/folders|Library|Applications|System|mnt|media|opt|tmp)/[^\r\n\t\"'<>|]+"
    r")",
    re.IGNORECASE,
)


def _count_value_folder_paths(value: Any) -> int:
    if isinstance(value, str):
        if not value or len(value) < 4 or ("\\" not in value and "/" not in value):
            return 0
        cleaned = (
            _DICT_HTTP_URL_STRIP_RE.sub(" ", value)
            if ("://" in value and not value.lower().startswith("file://"))
            else value
        )
        return sum(1 for _ in _DICT_FOLDER_PATH_RE.finditer(cleaned))
    if isinstance(value, (list, tuple)):
        return sum(_count_value_folder_paths(elem) for elem in value)
    if isinstance(value, dict):
        return sum(
            _count_value_folder_paths(k) + _count_value_folder_paths(v)
            for k, v in value.items()
        )
    return 0


_SUBDICTS_KEY = "\x00__subdicts__"


def _count_dict_folder_paths(entries: Dict[str, Any]) -> int:
    total = 0
    for k, v in entries.items():
        if k == _SUBDICTS_KEY and isinstance(v, dict):
            for sd_name, sd_entries in v.items():
                if isinstance(sd_name, str):
                    total += _count_value_folder_paths(sd_name)
                if isinstance(sd_entries, dict):
                    total += _count_dict_folder_paths(sd_entries)
            continue
        if isinstance(k, str):
            total += _count_value_folder_paths(k)
        total += _count_value_folder_paths(v)
    return total


def _scan_subdicts_for_contacts(
    sub_dicts: Dict[str, Any],
    parent_rec: str,
    entity_type: str,
    entity_name: str,
    contacts: List[ProvenanceItem],
    seen_contacts: set,
) -> None:
    for sd_name, sd_entries in sub_dicts.items():
        sd_rec = f"{parent_rec} > {sd_name!r}"
        sd_src = ProvenanceSource(sd_rec, entity_type, entity_name)
        if isinstance(sd_name, str):
            _scan_string_for_contacts(sd_name, sd_src, contacts, seen_contacts)
        if isinstance(sd_entries, dict):
            nested = sd_entries.get(_SUBDICTS_KEY)
            for k, v in sd_entries.items():
                if k == _SUBDICTS_KEY:
                    continue
                esrc = ProvenanceSource(f"{sd_rec}[{k!r}]", entity_type, entity_name)
                if isinstance(k, str):
                    _scan_string_for_contacts(k, esrc, contacts, seen_contacts)
                _scan_attr_value_for_contacts(v, esrc, contacts, seen_contacts)
            if isinstance(nested, dict):
                _scan_subdicts_for_contacts(
                    nested, sd_rec, entity_type, entity_name, contacts, seen_contacts
                )


def _record_attribute_dictionaries(
    dicts: Dict[str, Any],
    record_fmt: str,
    entity_type: str,
    entity_name: str,
    items: List[ProvenanceItem],
    contacts: List[ProvenanceItem],
    seen_contacts: set,
) -> None:
    for dict_name, entries in dicts.items():
        if dict_name == "ModelProperties":
            continue
        rec = record_fmt.format(name=dict_name)
        src = ProvenanceSource(rec, entity_type, entity_name)
        if isinstance(entries, int):
            if dict_name not in _SKETCHUP_BUILTIN_DICTS:
                items.append(
                    ProvenanceItem(
                        "plugin_dictionary",
                        {"name": dict_name, "entry_count": entries},
                        src,
                    )
                )
            continue
        sub_dicts = entries.get(_SUBDICTS_KEY)
        direct_entries = (
            {k: v for k, v in entries.items() if k != _SUBDICTS_KEY}
            if sub_dicts is not None
            else entries
        )
        fp_count = (
            0
            if dict_name == "GSU_ContributorsInfo"
            else _count_dict_folder_paths(entries)
        )
        if dict_name == "GSU_ContributorsInfo":
            items.append(ProvenanceItem("contributor_record", dict(direct_entries), src))
        elif dict_name == "GeoReference":
            geo_val: Dict[str, Any] = {
                "kind": "GeoReference",
                "entries": dict(direct_entries),
            }
            if fp_count > 0:
                geo_val["folder_path_count"] = fp_count
            items.append(ProvenanceItem("geolocation", geo_val, src))
        elif dict_name.lower() == "3dwarehouse":
            wh_val: Dict[str, Any] = {
                "name": dict_name,
                "entry_count": len(direct_entries),
                "entries": dict(direct_entries),
            }
            if fp_count > 0:
                wh_val["folder_path_count"] = fp_count
            items.append(ProvenanceItem("warehouse_dictionary", wh_val, src))
        elif dict_name not in _SKETCHUP_BUILTIN_DICTS:
            plug_val: Dict[str, Any] = {
                "name": dict_name,
                "entry_count": len(direct_entries),
            }
            if fp_count > 0:
                plug_val["folder_path_count"] = fp_count
            items.append(ProvenanceItem("plugin_dictionary", plug_val, src))

        _scan_string_for_contacts(dict_name, src, contacts, seen_contacts)
        for k, v in direct_entries.items():
            entry_src = ProvenanceSource(f"{rec}[{k!r}]", entity_type, entity_name)
            _scan_string_for_contacts(k, entry_src, contacts, seen_contacts)
            _scan_attr_value_for_contacts(v, entry_src, contacts, seen_contacts)
        if isinstance(sub_dicts, dict):
            _scan_subdicts_for_contacts(
                sub_dicts, rec, entity_type, entity_name, contacts, seen_contacts
            )


# ── VFF (2021+) provenance extraction ───────────────────────────────────


def _iter_flat_tlv(buf: bytes, start: int = 0, end: Optional[int] = None) -> Iterable[Tuple[str, bytes]]:
    if end is None:
        end = len(buf)
    pos = start
    while pos + 6 <= end:
        tag = buf[pos : pos + 2].hex().upper()
        sz = read_u32(buf, pos + 2)
        if pos + 6 + sz > end:
            break
        yield tag, buf[pos + 6 : pos + 6 + sz]
        pos += 6 + sz


def _entity_id_from_dc05(dc05_payload: bytes) -> Optional[int]:
    if not dc05_payload:
        return None
    if dc05_payload.startswith(b"\xde\x05") and len(dc05_payload) >= 6:
        id_len = read_u32(dc05_payload, 2)
        if 6 + id_len <= len(dc05_payload):
            return parse_var_int(dc05_payload, 6, id_len)
        return None
    return parse_var_int(dc05_payload, 0, len(dc05_payload))


_RAW_FULL_DICT_HINT_RE = re.compile(
    rb"@|https?://|www\.|file://|[A-Za-z]:[\\/]|\\\\[A-Za-z0-9_.-]+\\|/(?:Users|home|Volumes|private|var|Library|Applications|System|mnt|media|opt|tmp)/|GSU_ContributorsInfo|GeoReference|3DWarehouse|ModelProperties",
    re.IGNORECASE,
)


def _decode_a438_bytes(pl: bytes, a0: int, a1: int) -> Any:
    if a0 + 6 > a1:
        return None
    ct = pl[a0 : a0 + 2]
    csz = read_u32(pl, a0 + 2)
    cb0 = a0 + 6
    cb1 = cb0 + csz
    if cb1 > a1:
        return None
    if ct == b"\xad\x38":
        return pl[cb0:cb1].decode("utf-8", errors="replace")
    if ct == b"\xaa\x38" and csz == 1:
        return pl[cb0] != 0
    if ct in (b"\xaf\x38", b"\xa9\x38") and csz == 8:
        return struct.unpack_from("<d", pl, cb0)[0]
    if ct == b"\xa7\x38" and csz == 4:
        return struct.unpack_from("<i", pl, cb0)[0]
    if ct == b"\xac\x38" and csz == 4:
        return struct.unpack_from("<I", pl, cb0)[0]
    if ct in (b"\xb4\x38", b"\xb5\x38") and csz == 24:
        return struct.unpack_from("<3d", pl, cb0)
    if ct == b"\xae\x38":
        arr: List[Any] = []
        ep = cb0
        while ep + 6 <= cb1:
            et = pl[ep : ep + 2]
            esz = read_u32(pl, ep + 2)
            eb0 = ep + 6
            eb1 = eb0 + esz
            if eb1 > cb1:
                break
            if et == b"\xa4\x38":
                arr.append(_decode_a438_bytes(pl, eb0, eb1))
            ep = eb1
        return arr
    return None


def _parse_dc05_dicts_bytes(pl: bytes, start: int, end: int) -> Dict[str, Dict[str, Any]]:
    """Zero-``_TlvNode`` decoder for a ``DC05`` slice, including nested ``B336`` sub-dictionaries."""
    pos = start
    if end - start >= 6 and pl[start : start + 2] == b"\xde\x05":
        id_len = read_u32(pl, start + 2)
        if start + 6 + id_len <= end:
            pos = start + 6 + id_len

    out: Dict[str, Dict[str, Any]] = {}
    stack: List[Tuple[int, int]] = [(pos, end)]
    while stack:
        cur, lim = stack.pop()
        prev_stack_len = len(stack)
        while cur + 6 <= lim:
            t2 = pl[cur : cur + 2]
            sz = read_u32(pl, cur + 2)
            body = cur + 6
            nxt = body + sz
            if nxt > lim:
                break
            if t2 in (b"\xdd\x05", b"\xb1\x36", b"\xb2\x36"):
                stack.append((body, nxt))
            elif t2 == b"\xb3\x36":
                bpos = body
                dname: Optional[str] = None
                entries: Dict[str, Any] = {}
                sub_dicts: Dict[str, Dict[str, Any]] = {}
                while bpos + 6 <= nxt:
                    bt = pl[bpos : bpos + 2]
                    bsz = read_u32(pl, bpos + 2)
                    bbody = bpos + 6
                    bnxt = bbody + bsz
                    if bnxt > nxt:
                        break
                    if bt == b"\xb4\x36":
                        dname = pl[bbody:bnxt].decode("utf-8", errors="replace")
                    elif bt == b"\xb5\x36":
                        epos = bbody
                        pending_key: Optional[str] = None
                        while epos + 6 <= bnxt:
                            et = pl[epos : epos + 2]
                            esz = read_u32(pl, epos + 2)
                            ebody = epos + 6
                            enxt = ebody + esz
                            if enxt > bnxt:
                                break
                            if et == b"\xb6\x36":
                                pending_key = pl[ebody:enxt].decode("utf-8", errors="replace")
                            elif et == b"\xa4\x38" and pending_key is not None:
                                entries[pending_key] = _decode_a438_bytes(pl, ebody, enxt)
                                pending_key = None
                            epos = enxt
                    elif bt == b"\xb0\x36" and bsz > 0:
                        if pl.find(b"\xb3\x36", bbody, bnxt) >= 0:
                            # B036 may wrap DC05 or DD05 directly for nested sub-dictionaries
                            spos = bbody
                            while spos + 6 <= bnxt:
                                st = pl[spos : spos + 2]
                                ssz = read_u32(pl, spos + 2)
                                sb0, sb1 = spos + 6, spos + 6 + ssz
                                if sb1 > bnxt:
                                    break
                                if st in (b"\xdc\x05", b"\xdd\x05", b"\xb1\x36", b"\xb2\x36"):
                                    sub_dicts.update(_parse_dc05_dicts_bytes(pl, sb0 if st == b"\xdc\x05" else spos, sb1))
                                spos = sb1
                    elif bt == b"\xdc\x05" and bsz > 0:
                        if pl.find(b"\xb3\x36", bbody, bnxt) >= 0:
                            sub_dicts.update(_parse_dc05_dicts_bytes(pl, bbody, bnxt))
                    bpos = bnxt
                if dname is not None:
                    if sub_dicts:
                        entries[_SUBDICTS_KEY] = sub_dicts
                    out[dname] = entries
            cur = nxt
        if len(stack) > prev_stack_len + 1:
            stack[prev_stack_len:] = reversed(stack[prev_stack_len:])
    return out


def _fast_count_b336_dicts(pl: bytes) -> Optional[Dict[str, int]]:
    """Zero-allocation key counter for contact-free, path-free, non-special VFF B336 blocks."""
    pos = 0
    end = len(pl)
    if pl.startswith(b"\xde\x05") and end >= 6:
        id_len = read_u32(pl, 2)
        if 6 + id_len > end:
            return None
        pos = 6 + id_len

    counts: Dict[str, int] = {}
    stack: List[Tuple[int, int]] = [(pos, end)]
    while stack:
        cur, lim = stack.pop()
        prev_len = len(stack)
        while cur + 6 <= lim:
            t2 = pl[cur : cur + 2]
            sz = read_u32(pl, cur + 2)
            body = cur + 6
            nxt = body + sz
            if nxt > lim:
                return None
            if t2 in (b"\xdd\x05", b"\xb1\x36", b"\xb2\x36"):
                stack.append((body, nxt))
            elif t2 == b"\xb3\x36":
                bpos = body
                dname: Optional[str] = None
                seen_keys: set = set()
                has_b536 = False
                while bpos + 6 <= nxt:
                    bt = pl[bpos : bpos + 2]
                    bsz = read_u32(pl, bpos + 2)
                    bbody = bpos + 6
                    bnxt = bbody + bsz
                    if bnxt > nxt:
                        return None
                    if bt == b"\xb4\x36":
                        dname = pl[bbody:bnxt].decode("utf-8", errors="replace")
                    elif bt == b"\xb5\x36":
                        has_b536 = True
                        epos = bbody
                        pending_key: Optional[bytes] = None
                        while epos + 6 <= bnxt:
                            et = pl[epos : epos + 2]
                            esz = read_u32(pl, epos + 2)
                            ebody = epos + 6
                            enxt = ebody + esz
                            if enxt > bnxt:
                                return None
                            if et == b"\xb6\x36":
                                pending_key = pl[ebody:enxt]
                            elif et == b"\xa4\x38":
                                if pending_key is not None:
                                    seen_keys.add(pending_key)
                                    pending_key = None
                            else:
                                return None
                            epos = enxt
                    elif bt not in (b"\xb0\x36", b"\xb7\x36", b"\xdc\x05"):
                        return None
                    bpos = bnxt
                if dname is None or not has_b536:
                    return None
                counts[dname] = len(seen_keys)
            cur = nxt
        if len(stack) > prev_len + 1:
            stack[prev_len:] = reversed(stack[prev_len:])
    return counts


def _extract_d007_dicts_fast(d007: Any) -> Dict[str, Any]:
    for ch in d007.children:
        if ch.tag == "DC05":
            pl = ch.payload
            if b"\xb3\x36" not in pl or b"\xb4\x36" not in pl:
                return {}
            if not _RAW_FULL_DICT_HINT_RE.search(pl):
                fast = _fast_count_b336_dicts(pl)
                if fast is not None:
                    return fast
            return _parse_dc05_dicts_bytes(pl, 0, len(pl))
    return {}


def _parse_b336_dicts_from_b136(payload: bytes) -> Dict[str, Dict[str, Any]]:
    nodes = parse_tlv_recursive(payload, 0, len(payload), _PROP_CONTAINER_TAGS)
    dictionaries: Dict[str, Dict[str, Any]] = {}

    def extract_entries(children, entries):
        current_key = None
        for n in children:
            if n.tag == "B636":
                current_key = n.payload.decode("utf-8", errors="replace")
            elif n.tag == "A438" and current_key is not None:
                from ._core import _decode_vff_attr_value

                entries[current_key] = _decode_vff_attr_value(n)
                current_key = None
            elif n.children:
                extract_entries(n.children, entries)

    def walk(children):
        for idx, n in enumerate(children):
            if n.tag == "B436":
                name = n.payload.decode("utf-8", errors="replace")
                entries: Dict[str, Any] = {}
                if idx + 1 < len(children):
                    extract_entries(children[idx + 1].children, entries)
                dictionaries[name] = entries
            elif n.children:
                walk(n.children)

    walk(nodes)
    return dictionaries


def _is_scrubbed_shadow_info(sh: Dict[str, Any], is_georef: bool) -> bool:
    """True when ShadowInfo has been cleared to all-empty/zero values."""
    return (
        not is_georef
        and sh.get("city", "") == ""
        and sh.get("country", "") == ""
        and sh.get("latitude", 0.0) == 0.0
        and sh.get("longitude", 0.0) == 0.0
        and sh.get("tz_offset", 0.0) == 0.0
    )


def _record_shadow_info(
    info: Optional[Dict[str, Any]],
    is_georef: bool,
    records: Tuple[str, str, str],
    entity_type: str,
    entity_name: str,
    items: List[ProvenanceItem],
    contacts: List[ProvenanceItem],
    seen_contacts: set,
) -> None:
    """Report the place in the ShadowInfo of the model or of a scene.

    *records* names the record itself, its city and its country.
    """
    if info is None or _is_scrubbed_shadow_info(info, is_georef):
        return
    record, city_record, country_record = records
    fields = ("city", "country", "latitude", "longitude", "tz_offset")
    value = {"kind": "ShadowInfo", **{k: info[k] for k in fields}, "is_georeferenced": is_georef}
    items.append(
        ProvenanceItem("geolocation", value, ProvenanceSource(record, entity_type, entity_name))
    )
    for text, text_record in ((info["city"], city_record), (info["country"], country_record)):
        _scan_string_for_contacts(
            text,
            ProvenanceSource(text_record, entity_type, entity_name),
            contacts,
            seen_contacts,
        )


def _read_vff_meta_dat(zf: zipfile.ZipFile) -> Dict[str, Any]:
    """Parse ``meta/meta.dat`` header fields and chronological save history."""
    _validate_zip_entry_size(zf, "meta/meta.dat")
    meta_bytes = zf.read("meta/meta.dat")
    out: Dict[str, Any] = {
        "file_guid": "",
        "meta_name": None,
        "meta_desc": None,
        "meta_path": None,
        "meta_version": None,
        "save_clients": [],
        "save_times": [],
    }
    outer = list(_iter_flat_tlv(meta_bytes))
    if not outer or outer[0][0] != "6400":
        return out
    for tag, pl in _iter_flat_tlv(outer[0][1]):
        if tag == "7500" and pl:
            out["meta_version"] = pl.decode("utf-8", errors="replace")
        elif tag == "6600" and len(pl) == 16:
            out["file_guid"] = _win16_to_uuid_str(pl)
        elif tag == "6A00":
            out["meta_name"] = pl.decode("utf-8", errors="replace")
        elif tag == "6B00":
            out["meta_desc"] = pl.decode("utf-8", errors="replace")
        elif tag == "6F00" and pl:
            out["meta_path"] = pl.decode("utf-8", errors="replace")
        elif tag == "7800":
            for t1, p1 in _iter_flat_tlv(pl):
                if t1 != "C800":
                    continue
                for t2, p2 in _iter_flat_tlv(p1):
                    if t2 != "C900":
                        continue
                    ca_idx = 0
                    for t3, p3 in _iter_flat_tlv(p2):
                        if t3 != "CA00":
                            continue
                        for t4, p4 in _iter_flat_tlv(p3):
                            if t4 == "CB00" and p4:
                                out["save_clients"].append(
                                    (ca_idx, p4.decode("utf-8", errors="replace"))
                                )
                            elif t4 == "CC00" and len(p4) == 4:
                                ts = read_u32(p4, 0)
                                if ts > 0:
                                    out["save_times"].append((ca_idx, ts))
                        ca_idx += 1
    return out


def _decode_xml_attr_value(el: Any) -> Any:
    vtype = el.get("type") or ""
    if vtype == "11":
        return [_decode_xml_attr_value(ch) for ch in el]
    txt = el.text or ""
    if vtype == "10" or not vtype:
        return txt
    if vtype in ("1", "2", "3", "4", "9"):
        try:
            return int(txt.strip())
        except ValueError:
            return txt
    if vtype in ("5", "6", "7"):
        try:
            return float(txt.strip())
        except ValueError:
            return txt
    if vtype == "8":
        return txt.strip() not in ("0", "false", "False", "")
    return txt


def _parse_xml_attribute_dictionaries(parent_el: Any) -> Dict[str, Dict[str, Any]]:
    out: Dict[str, Dict[str, Any]] = {}
    for ch in parent_el:
        if ch.tag.split("}", 1)[-1] != "AttributeDictionaries":
            continue
        for ad in ch:
            if ad.tag.split("}", 1)[-1] != "AttributeDictionary":
                continue
            dname = ad.get("name")
            if dname is None:
                continue
            entries: Dict[str, Any] = {}
            for attr_el in ad:
                if attr_el.tag.split("}", 1)[-1] != "Attribute":
                    continue
                akey = attr_el.get("key")
                if akey is None:
                    continue
                entries[akey] = _decode_xml_attr_value(attr_el)
            sub_dicts = _parse_xml_attribute_dictionaries(ad)
            if sub_dicts:
                entries[_SUBDICTS_KEY] = sub_dicts
            out[dname] = entries
    return out


def _read_vff_xml_entries(
    zf: zipfile.ZipFile, names: Sequence[str]
) -> Tuple[
    Dict[str, Dict[str, Any]],
    List[Tuple[str, str, str]],
    List[Tuple[str, str, str, str, str]],
]:
    """Read ``materials/*/material.xml`` and ``styles/*/style.xml`` archive entries."""
    mat_xml_info: Dict[str, Dict[str, Any]] = {}
    style_xml_texts: List[Tuple[str, str, str]] = []
    style_xml_paths: List[Tuple[str, str, str, str, str]] = []
    mat_ns = {"mat": "http://sketchup.google.com/schemas/sketchup/1.0/material"}
    sty_ns = "{http://sketchup.google.com/schemas/sketchup/1.0/style}"
    for entry_name in names:
        if entry_name.startswith("materials/") and entry_name.endswith("/material.xml"):
            _validate_zip_entry_size(zf, entry_name)
            xml_bytes = zf.read(entry_name)
            parts = entry_name.split("/")
            folder = parts[1] if len(parts) > 2 else ""
            try:
                root = ET.fromstring(xml_bytes)
            except (ET.ParseError, DefusedXmlException):
                continue
            mat_el = root.find(".//mat:material", mat_ns)
            if mat_el is None:
                continue
            raw_name = _extract_raw_material_xml_name(xml_bytes)
            mat_name = (
                raw_name if raw_name is not None else (mat_el.get("name") or "unknown")
            )
            tex_el = mat_el.find("mat:texture", mat_ns)
            tex_fn = (tex_el.get("textureFilename") or "") if tex_el is not None else ""
            xml_dicts = _parse_xml_attribute_dictionaries(mat_el)
            if tex_el is not None:
                for td_k, td_v in _parse_xml_attribute_dictionaries(tex_el).items():
                    xml_dicts.setdefault(td_k, td_v)
            mat_xml_info[folder] = {
                "entry": entry_name,
                "name": mat_name,
                "texture_filename": tex_fn,
                "has_texture": mat_el.get("hasTexture") == "1" or tex_el is not None,
                "dicts": xml_dicts,
            }
        elif entry_name.startswith("styles/") and entry_name.endswith("/style.xml"):
            _validate_zip_entry_size(zf, entry_name)
            try:
                sroot = ET.fromstring(zf.read(entry_name))
            except (ET.ParseError, DefusedXmlException):
                continue
            sel = sroot.find(f"{sty_ns}style")
            sx_name = (sel.get("name") or "") if sel is not None else ""
            if sel is not None:
                style_xml_texts.append(
                    (entry_name, sx_name, sel.get("desc") or "")
                )
            for el in sroot.iter():
                elem_local = el.tag.split("}", 1)[-1]
                for ak, av in el.attrib.items():
                    attr_local = ak.split("}", 1)[-1]
                    if attr_local in ("info_filename", "filename") and av:
                        style_xml_paths.append(
                            (entry_name, sx_name, elem_local, attr_local, av)
                        )
    return mat_xml_info, style_xml_texts, style_xml_paths


def _scan_vff_container_entities(
    model_dat: bytes,
    container_children: Sequence[Any],
    owner_prefix: str,
    owner_type: str,
    items: List[ProvenanceItem],
    contacts: List[ProvenanceItem],
    seen_contacts: set,
    placed_images: List[Tuple[str, int]],
) -> Optional[int]:
    """Scan an ``8813`` entity container's pools for dictionaries and annotation strings."""
    first_face_mat: Optional[int] = None
    for ch in container_children:
        ctag = ch.tag
        if ctag == "8B13" and ch.size > 0:
            start = ch._payload_start
            end = ch._payload_end
            has_dict_bytes = (
                model_dat.find(b"\xb3\x36", start, end) >= 0
                and model_dat.find(b"\xb4\x36", start, end) >= 0
            )
            if owner_type == "image_definition" or has_dict_bytes:
                pos = start
                while pos + 6 <= end:
                    ftag = model_dat[pos : pos + 2]
                    fsz = read_u32(model_dat, pos + 2)
                    f_body = pos + 6
                    f_end = f_body + fsz
                    if f_end > end:
                        break
                    if ftag == b"\xac\x0d":
                        need_mat = (
                            owner_type == "image_definition" and first_face_mat is None
                        )
                        need_dict = (
                            owner_type != "image_definition"
                            and has_dict_bytes
                            and model_dat.find(b"\xb3\x36", f_body, f_end) >= 0
                            and model_dat.find(b"\xb4\x36", f_body, f_end) >= 0
                        )
                        if need_mat or need_dict:
                            fn_children = parse_tlv_recursive(
                                model_dat, f_body, f_end, {"D007"}
                            )
                            d007 = _find_tag(fn_children, "D007")
                            if d007 is not None:
                                if need_mat:
                                    d107 = _find_tag(d007.children, "D107")
                                    if d107 is not None and d107.payload:
                                        first_face_mat = parse_var_int(
                                            d107.payload, 0, len(d107.payload)
                                        )
                                if need_dict:
                                    fdicts = _extract_d007_dicts_fast(d007)
                                    if fdicts:
                                        _record_attribute_dictionaries(
                                            fdicts,
                                            f"{owner_prefix} > 8B13 > AC0D > D007 > DC05 > DD05 > B336({{name!r}})",
                                            "face",
                                            "",
                                            items,
                                            contacts,
                                            seen_contacts,
                                        )
                            if (
                                owner_type == "image_definition"
                                and first_face_mat is not None
                                and not need_dict
                            ):
                                break
                    pos = f_end
        elif ctag == "8A13" and ch.size > 0:
            start = ch._payload_start
            end = ch._payload_end
            if (
                model_dat.find(b"\xb3\x36", start, end) >= 0
                and model_dat.find(b"\xb4\x36", start, end) >= 0
            ):
                pos = start
                while pos + 6 <= end:
                    etag = model_dat[pos : pos + 2]
                    esz = read_u32(model_dat, pos + 2)
                    e_body = pos + 6
                    e_end = e_body + esz
                    if e_end > end:
                        break
                    if (
                        etag == b"\xb8\x0b"
                        and model_dat.find(b"\xb3\x36", e_body, e_end) >= 0
                        and model_dat.find(b"\xb4\x36", e_body, e_end) >= 0
                    ):
                        en_children = parse_tlv_recursive(
                            model_dat, e_body, e_end, {"D007"}
                        )
                        d007 = _find_tag(en_children, "D007")
                        if d007 is not None:
                            edicts = _extract_d007_dicts_fast(d007)
                            if edicts:
                                _record_attribute_dictionaries(
                                    edicts,
                                    f"{owner_prefix} > 8A13 > B80B > D007 > DC05 > DD05 > B336({{name!r}})",
                                    "edge",
                                    "",
                                    items,
                                    contacts,
                                    seen_contacts,
                                )
                    pos = e_end
        elif ctag in ("8C13", "8D13", "9013"):
            for item_node in ch.children:
                inst_node = item_node
                inst_etype = "instance"
                rec_mid = "8C13 > 6419"
                if item_node.tag == "4C1D":
                    inst_node = _find_tag(item_node.children, "6419")
                    inst_etype = "group"
                    rec_mid = "8D13 > 4C1D > 6419"
                elif item_node.tag == "401F":
                    inst_node = _find_tag(item_node.children, "6419")
                    inst_etype = "image"
                    rec_mid = "9013 > 401F > 6419"
                if inst_node is None or inst_node.tag != "6419":
                    continue
                n6519 = _find_tag(inst_node.children, "6519")
                iname = (
                    n6519.payload.decode("utf-8", errors="replace")
                    if n6519 is not None and n6519.payload
                    else ""
                )
                if iname:
                    _scan_string_for_contacts(
                        iname,
                        ProvenanceSource(
                            f"{owner_prefix} > {rec_mid} > 6519", inst_etype, iname
                        ),
                        contacts,
                        seen_contacts,
                    )
                if inst_etype == "image":
                    n6719 = _find_tag(inst_node.children, "6719")
                    if n6719 is not None and n6719.payload:
                        ref_def = parse_var_int(n6719.payload, 0, len(n6719.payload))
                        placed_images.append((iname, ref_def))
                d007 = _find_tag(inst_node.children, "D007")
                if d007 is not None:
                    idicts = _extract_d007_dicts_fast(d007)
                    if idicts:
                        _record_attribute_dictionaries(
                            idicts,
                            f"{owner_prefix} > {rec_mid} > D007 > DC05 > DD05 > B336({{name!r}})",
                            inst_etype,
                            iname,
                            items,
                            contacts,
                            seen_contacts,
                        )
        elif ctag == "9813":
            for tn in ch.children:
                if tn.tag != "F055":
                    continue
                f155 = _find_tag(tn.children, "F155")
                if f155 is not None and f155.payload:
                    tstr = f155.payload.decode("utf-8", errors="replace")
                    _scan_string_for_contacts(
                        tstr,
                        ProvenanceSource(f"{owner_prefix} > 9813 > F055 > F155", "text"),
                        contacts,
                        seen_contacts,
                    )
                d007 = _find_tag(tn.children, "D007")
                if d007 is not None:
                    tdicts = _extract_d007_dicts_fast(d007)
                    if tdicts:
                        _record_attribute_dictionaries(
                            tdicts,
                            f"{owner_prefix} > 9813 > F055 > D007 > DC05 > DD05 > B336({{name!r}})",
                            "text",
                            "",
                            items,
                            contacts,
                            seen_contacts,
                        )
        elif ctag == "9913":
            for dn in ch.children:
                if dn.tag != "CC5B":
                    continue
                d859 = _find_tag(dn.children, "D859")
                if d859 is not None:
                    d959 = _find_tag(d859.children, "D959")
                    if d959 is not None and d959.payload:
                        dstr = d959.payload.decode("utf-8", errors="replace")
                        _scan_string_for_contacts(
                            dstr,
                            ProvenanceSource(
                                f"{owner_prefix} > 9913 > CC5B > D859 > D959",
                                "dimension",
                            ),
                            contacts,
                            seen_contacts,
                        )
                    d007 = _find_tag(d859.children, "D007")
                    if d007 is not None:
                        ddicts = _extract_d007_dicts_fast(d007)
                        if ddicts:
                            _record_attribute_dictionaries(
                                ddicts,
                                f"{owner_prefix} > 9913 > CC5B > D859 > D007 > DC05 > DD05 > B336({{name!r}})",
                                "dimension",
                                "",
                                items,
                                contacts,
                                seen_contacts,
                            )
        elif ctag == "9313":
            for sp in ch.children:
                if sp.tag != "5C44":
                    continue
                n5e = _find_tag(sp.children, "5E44")
                n5f = _find_tag(sp.children, "5F44")
                sp_name = (
                    n5e.payload.decode("utf-8", errors="replace")
                    if n5e is not None and n5e.payload
                    else ""
                )
                if sp_name:
                    _scan_string_for_contacts(
                        sp_name,
                        ProvenanceSource(
                            f"{owner_prefix} > 9313 > 5C44 > 5E44",
                            "section_plane",
                            sp_name,
                        ),
                        contacts,
                        seen_contacts,
                    )
                if n5f is not None and n5f.payload:
                    _scan_string_for_contacts(
                        n5f.payload.decode("utf-8", errors="replace"),
                        ProvenanceSource(
                            f"{owner_prefix} > 9313 > 5C44 > 5F44",
                            "section_plane",
                            sp_name,
                        ),
                        contacts,
                        seen_contacts,
                    )
                d007 = _find_tag(sp.children, "D007")
                if d007 is not None:
                    sdicts = _extract_d007_dicts_fast(d007)
                    if sdicts:
                        _record_attribute_dictionaries(
                            sdicts,
                            f"{owner_prefix} > 9313 > 5C44 > D007 > DC05 > DD05 > B336({{name!r}})",
                            "section_plane",
                            sp_name,
                            items,
                            contacts,
                            seen_contacts,
                        )
    return first_face_mat


def _read_vff_shadow_section(el: Any) -> Optional[Dict[str, Any]]:
    """Parse the ``9065`` shadow and solar-location record in ``0402`` or a scene's ``4E71``."""
    n9065 = _find_tag(el.children, "9065")
    if n9065 is None:
        return None
    city = ""
    country = ""
    lon = 0.0
    lat = 0.0
    tz = 0.0
    for sub in n9065.children:
        if sub.tag == "9365":
            city = sub.payload.decode("utf-8", errors="replace")
        elif sub.tag == "9465":
            country = sub.payload.decode("utf-8", errors="replace")
        elif sub.tag == "9565" and len(sub.payload) == 8:
            lon = struct.unpack_from("<d", sub.payload, 0)[0]
        elif sub.tag == "9665" and len(sub.payload) == 8:
            lat = struct.unpack_from("<d", sub.payload, 0)[0]
        elif sub.tag == "9765" and len(sub.payload) == 8:
            tz = struct.unpack_from("<d", sub.payload, 0)[0]
    return {
        "city": city,
        "country": country,
        "latitude": lat,
        "longitude": lon,
        "tz_offset": tz,
    }


def _read_vff_classifications_section(el: Any) -> List[Tuple[str, str]]:
    """Parse ``0502 > 8467 > (8567, 8667, 8767)`` loaded classification schema records."""
    out: List[Tuple[str, str]] = []
    for sch in el.children:
        if sch.tag != "8467":
            continue
        p_node = _find_tag(sch.children, "8567")
        n_node = _find_tag(sch.children, "8667")
        c_path = (
            p_node.payload.decode("utf-8", errors="replace")
            if p_node is not None and p_node.payload
            else ""
        )
        c_name = (
            n_node.payload.decode("utf-8", errors="replace")
            if n_node is not None and n_node.payload
            else ""
        )
        out.append((c_path, c_name))
    return out


def _read_vff_styles_section(el: Any) -> List[Tuple[str, str, str, str]]:
    """Parse ``0602 > 7869 > 7969|7B69 > 6C6B`` style records."""
    out: List[Tuple[str, str, str, str]] = []
    n7869 = _find_tag(el.children, "7869")
    if n7869 is None:
        return out
    for pool in n7869.children:
        if pool.tag not in ("7969", "7B69"):
            continue
        for st_node in pool.children:
            if st_node.tag != "6C6B":
                continue
            p_node = _find_tag(st_node.children, "6E6B")
            n_node = _find_tag(st_node.children, "6F6B")
            d_node = _find_tag(st_node.children, "706B")
            st_path = (
                p_node.payload.decode("utf-8", errors="replace")
                if p_node is not None and p_node.payload
                else ""
            )
            st_name = (
                n_node.payload.decode("utf-8", errors="replace")
                if n_node is not None and n_node.payload
                else ""
            )
            st_desc = (
                d_node.payload.decode("utf-8", errors="replace")
                if d_node is not None and d_node.payload
                else ""
            )
            out.append((pool.tag, st_name, st_desc, st_path))
    return out


def _read_vff_scenes_section(
    el: Any,
) -> List[Tuple[str, str, Dict[str, Any], Optional[Dict[str, Any]]]]:
    """Parse ``0702 > 606D > 616D > 4871`` scene records."""
    out: List[Tuple[str, str, Dict[str, Any], Optional[Dict[str, Any]]]] = []
    n606d = _find_tag(el.children, "606D")
    n616d = _find_tag(n606d.children, "616D") if n606d is not None else None
    if n616d is None:
        return out
    for pg in n616d.children:
        if pg.tag != "4871":
            continue
        b546f = _find_tag(pg.children, "546F")
        n556f = _find_tag(b546f.children, "556F") if b546f is not None else None
        n5371 = _find_tag(pg.children, "5371")
        pg_name = (
            n556f.payload.decode("utf-8", errors="replace")
            if n556f is not None and n556f.payload
            else ""
        )
        pg_disp = (
            n5371.payload.decode("utf-8", errors="replace")
            if n5371 is not None and n5371.payload
            else ""
        )
        pg_dicts: Dict[str, Any] = {}
        if b546f is not None:
            pg_dicts = _extract_d007_dicts_fast(b546f)
        n4e71 = _find_tag(pg.children, "4E71")
        pg_shadow = _read_vff_shadow_section(n4e71) if n4e71 is not None else None
        out.append((pg_name, pg_disp, pg_dicts, pg_shadow))
    return out


def _read_vff_materials_section(
    el: Any, mat_id_to_folder: Dict[int, Tuple[str, int, Dict[str, Any]]]
) -> None:
    """Parse ``F701 > D430 > D530 > C832`` material records."""
    d430 = _find_tag(el.children, "D430")
    d530 = _find_tag(d430.children, "D530") if d430 is not None else None
    if d530 is None:
        return
    for c832 in d530.children:
        if c832.tag != "C832":
            continue
        dc05 = _find_tag(c832.children, "DC05")
        cc32 = _find_tag(c832.children, "CC32")
        ca32 = _find_tag(c832.children, "CA32")
        if dc05 is not None and cc32 is not None:
            mid = _entity_id_from_dc05(dc05.payload)
            folder = cc32.payload.decode("utf-8", errors="replace")
            owner_b = ca32.payload[0] if ca32 is not None and ca32.payload else 0
            mdicts = _extract_d007_dicts_fast(c832)
            if mid is not None:
                mat_id_to_folder[mid] = (folder, owner_b, mdicts)


def _read_vff_layers_section(
    el: Any,
    layer_folder_to_name: Dict[str, str],
    layer_records: List[Tuple[str, Dict[str, Any]]],
) -> None:
    """Parse ``F801 > 983A > 993A > 8C3C`` layer/tag records."""
    n983a = _find_tag(el.children, "983A")
    n993a = _find_tag(n983a.children, "993A") if n983a is not None else None
    if n993a is None:
        return
    for lyr in n993a.children:
        if lyr.tag != "8C3C":
            continue
        n8d = _find_tag(lyr.children, "8D3C")
        lname = (
            n8d.payload.decode("utf-8", errors="replace")
            if n8d is not None
            else ""
        )
        n8f = _find_tag(lyr.children, "8F3C")
        if n8f is not None and len(n8f.payload) >= 6:
            for st, sp in _iter_flat_tlv(n8f.payload):
                if st == "C832":
                    for it, ip in _iter_flat_tlv(sp):
                        if it == "CC32":
                            layer_folder_to_name[
                                ip.decode("utf-8", errors="replace")
                            ] = lname
        ldicts = _extract_d007_dicts_fast(lyr)
        layer_records.append((lname, ldicts))


def _read_vff_definitions_section(
    model_dat: bytes,
    el: Any,
    def_records: List[Dict[str, Any]],
    items: List[ProvenanceItem],
    contacts: List[ProvenanceItem],
    seen_contacts: set,
    placed_images: List[Tuple[str, int]],
) -> None:
    """Parse ``F901 > 7017 > 7117 > 7C15`` (or top-level ``7C15``) definition records."""
    def_nodes = (
        [el]
        if el.tag == "7C15"
        else [
            n
            for n70 in el.children
            if n70.tag == "7017"
            for n71 in n70.children
            if n71.tag == "7117"
            for n in n71.children
            if n.tag == "7C15"
        ]
    )
    for def_el in def_nodes:
        d_guid = ""
        d_name = ""
        d_desc = ""
        d_path = ""
        d_time = 0
        d_kind = 0
        c8813 = None
        for ch in def_el.children:
            ct = ch.tag
            if ct == "7D15" and len(ch.payload) == 16:
                d_guid = _win16_to_ifc_guid(ch.payload)
            elif ct == "7E15":
                d_name = ch.payload.decode("utf-8", errors="replace")
            elif ct == "7F15":
                d_desc = ch.payload.decode("utf-8", errors="replace")
            elif ct == "8015":
                d_path = ch.payload.decode("utf-8", errors="replace")
            elif ct == "8115" and len(ch.payload) == 4:
                d_time = read_u32(ch.payload, 0)
            elif ct == "8315" and ch.payload:
                d_kind = parse_var_int(ch.payload, 0, len(ch.payload))
            elif ct == "8813":
                c8813 = ch
        d_etype = (
            "image_definition"
            if d_kind == 2
            else ("group_definition" if d_kind == 1 else "definition")
        )
        def_id = None
        ddicts: Dict[str, Any] = {}
        face_mat_id: Optional[int] = None
        if c8813 is not None:
            d007 = _find_tag(c8813.children, "D007")
            if d007 is not None:
                dc05 = _find_tag(d007.children, "DC05")
                if dc05 is not None:
                    def_id = _entity_id_from_dc05(dc05.payload)
                ddicts = _extract_d007_dicts_fast(d007)
            face_mat_id = _scan_vff_container_entities(
                model_dat,
                c8813.children,
                "model.dat > F901 > 7017 > 7117 > 7C15 > 8813",
                d_etype,
                items,
                contacts,
                seen_contacts,
                placed_images,
            )
        def_records.append(
            {
                "id": def_id,
                "etype": d_etype,
                "name": d_name,
                "desc": d_desc,
                "path": d_path,
                "load_time": d_time,
                "guid": d_guid,
                "dicts": ddicts,
                "face_mat_id": face_mat_id,
            }
        )


def _provenance_vff(skp_path: pathlib.Path, header: bytes) -> ProvenanceReport:
    version = "unknown"
    second_marker = header.find(b"\xff\xfe\xff", 4)
    if second_marker > 0:
        ver_text = header[second_marker + 4 :].decode("utf-16-le", errors="ignore")
        b0 = ver_text.find("{")
        b1 = ver_text.find("}")
        if 0 <= b0 < b1:
            version = ver_text[b0 + 1 : b1]

    pk_pos = header.find(b"PK\x03\x04")
    if pk_pos < 0:
        with skp_path.open("rb") as f:
            pk_pos = f.read(4096).find(b"PK\x03\x04")
    if pk_pos < 0:
        raise SkpParseError("No ZIP container found", stage="zip_extract")

    items: List[ProvenanceItem] = []
    contacts: List[ProvenanceItem] = []
    seen_contacts: set = set()

    hdr_src = ProvenanceSource("VFF file header", "file")
    items.append(ProvenanceItem("format", "vff", hdr_src))
    if version != "unknown":
        items.append(ProvenanceItem("sketchup_version", version, hdr_src))

    meta_info: Dict[str, Any] = {
        "file_guid": "",
        "meta_name": None,
        "meta_desc": None,
        "meta_path": None,
        "meta_version": None,
        "save_clients": [],
        "save_times": [],
    }
    try:
        with zipfile.ZipFile(skp_path, "r") as zf:
            names = zf.namelist()
            if "meta/meta.dat" in names:
                meta_info = _read_vff_meta_dat(zf)
            mat_xml_info, style_xml_texts, style_xml_paths = _read_vff_xml_entries(
                zf, names
            )
            if "model.dat" not in names:
                raise SkpParseError(
                    "Invalid ZIP container: missing model.dat", stage="zip_extract"
                )
            _validate_zip_entry_size(zf, "model.dat")
            model_dat = zf.read("model.dat")
    except (
        SkpParseError,
        FileNotFoundError,
        PermissionError,
        IsADirectoryError,
        RecursionError,
        MemoryError,
    ):
        raise
    except Exception as exc:
        raise SkpParseError(
            f"Invalid or damaged ZIP container: {exc}", stage="zip_extract"
        ) from exc

    file_guid = meta_info["file_guid"]
    meta_name = meta_info["meta_name"]
    meta_desc = meta_info["meta_desc"]
    meta_path = meta_info["meta_path"]
    meta_version = meta_info["meta_version"]

    if version == "unknown" and meta_version:
        version = meta_version
        items.append(
            ProvenanceItem(
                "sketchup_version",
                version,
                ProvenanceSource("meta/meta.dat > 6400 > 7500", "file"),
            )
        )
    elif meta_version and meta_version != version:
        items.append(
            ProvenanceItem(
                "sketchup_version",
                meta_version,
                ProvenanceSource("meta/meta.dat > 6400 > 7500", "file"),
            )
        )

    if file_guid:
        items.append(
            ProvenanceItem(
                "file_guid",
                file_guid,
                ProvenanceSource("meta/meta.dat > 6400 > 6600", "file"),
            )
        )

    for ca_idx, client in meta_info["save_clients"]:
        src = ProvenanceSource(
            f"meta/meta.dat > 6400 > 7800 > C800 > C900 > CA00[{ca_idx}] > CB00",
            "file",
        )
        items.append(ProvenanceItem("save_client", client, src))
        _scan_string_for_contacts(client, src, contacts, seen_contacts)

    for ca_idx, ts in meta_info["save_times"]:
        items.append(
            ProvenanceItem(
                "save_time",
                ts,
                ProvenanceSource(
                    f"meta/meta.dat > 6400 > 7800 > C800 > C900 > CA00[{ca_idx}] > CC00",
                    "file",
                ),
            )
        )

    if meta_path:
        items.append(
            ProvenanceItem(
                "model_path",
                meta_path,
                ProvenanceSource("meta/meta.dat > 6400 > 6F00", "file"),
            )
        )

    model_props_0902: Dict[str, Any] = {}
    shadow_info: Optional[Dict[str, Any]] = None
    classification_records: List[Tuple[str, str]] = []
    style_records: List[Tuple[str, str, str, str]] = []
    scene_records: List[Tuple[str, str, Dict[str, Any], Optional[Dict[str, Any]]]] = []
    mat_id_to_folder: Dict[int, Tuple[str, int, Dict[str, Any]]] = {}
    layer_folder_to_name: Dict[str, str] = {}
    layer_records: List[Tuple[str, Dict[str, Any]]] = []
    def_records: List[Dict[str, Any]] = []
    root_dicts: Dict[str, Any] = {}
    placed_images: List[Tuple[str, int]] = []

    for index, total, el in iter_top_level_lazy(
        model_dat, 0, len(model_dat), _VFF_PROV_CONTAINERS
    ):
        try:
            tag = el.tag
            if tag == "0902" and el.size > 0:
                dicts = _parse_b336_dicts_from_b136(el.payload)
                model_props_0902.update(dicts.get("ModelProperties", {}))
            elif tag == "0402":
                shadow_info = _read_vff_shadow_section(el)
            elif tag == "0502":
                classification_records.extend(_read_vff_classifications_section(el))
            elif tag == "0602":
                style_records.extend(_read_vff_styles_section(el))
            elif tag == "0702":
                scene_records.extend(_read_vff_scenes_section(el))
            elif tag == "F701":
                _read_vff_materials_section(el, mat_id_to_folder)
            elif tag == "F801":
                _read_vff_layers_section(el, layer_folder_to_name, layer_records)
            elif tag in ("7C15", "F901"):
                _read_vff_definitions_section(
                    model_dat,
                    el,
                    def_records,
                    items,
                    contacts,
                    seen_contacts,
                    placed_images,
                )
            elif tag == "F601":
                c8813 = _find_tag(el.children, "8813")
                if c8813 is not None:
                    d007 = _find_tag(c8813.children, "D007")
                    if d007 is not None:
                        root_dicts = _extract_d007_dicts_fast(d007)
                    _scan_vff_container_entities(
                        model_dat,
                        c8813.children,
                        "model.dat > F601 > 8813",
                        "model",
                        items,
                        contacts,
                        seen_contacts,
                        placed_images,
                    )
        except (SkpParseError, RecursionError, MemoryError):
            raise
        except Exception as exc:
            raise SkpParseError(
                f"Failed while processing top-level record: {exc}",
                stage="tlv_walk",
                record_index=index,
                total_records=total,
                tag=el.tag,
            ) from exc
        del el

    # Model name & description
    prop_name = model_props_0902.get("Name")
    prop_desc = model_props_0902.get("Description")
    model_name = (
        meta_name
        if meta_name is not None
        else (prop_name if isinstance(prop_name, str) else "")
    )
    model_desc = (
        meta_desc
        if meta_desc is not None
        else (prop_desc if isinstance(prop_desc, str) else "")
    )

    if model_name:
        src = ProvenanceSource(
            "meta/meta.dat > 6400 > 6A00"
            if meta_name
            else "model.dat > 0902 > B136 > B236 > B336('ModelProperties')['Name']",
            "model",
        )
        items.append(ProvenanceItem("model_name", model_name, src))
        _scan_string_for_contacts(model_name, src, contacts, seen_contacts)
    if isinstance(prop_name, str) and prop_name and meta_name and prop_name != meta_name:
        src2 = ProvenanceSource(
            "model.dat > 0902 > B136 > B236 > B336('ModelProperties')['Name']",
            "model",
        )
        items.append(ProvenanceItem("model_name", prop_name, src2))
        _scan_string_for_contacts(prop_name, src2, contacts, seen_contacts)

    if model_desc:
        src = ProvenanceSource(
            "meta/meta.dat > 6400 > 6B00"
            if meta_desc
            else "model.dat > 0902 > B136 > B236 > B336('ModelProperties')['Description']",
            "model",
        )
        items.append(ProvenanceItem("model_description", model_desc, src))
        _scan_string_for_contacts(model_desc, src, contacts, seen_contacts)
    if isinstance(prop_desc, str) and prop_desc and meta_desc and prop_desc != meta_desc:
        src2 = ProvenanceSource(
            "model.dat > 0902 > B136 > B236 > B336('ModelProperties')['Description']",
            "model",
        )
        items.append(ProvenanceItem("model_description", prop_desc, src2))
        _scan_string_for_contacts(prop_desc, src2, contacts, seen_contacts)

    # Identify image-backed material folders so user texture materials and
    # imported Image entities match SUModelGetMaterials vs SUEntitiesGetImages.
    image_mat_folders: Dict[str, str] = {}
    for drec in def_records:
        if drec["etype"] == "image_definition" and drec["face_mat_id"] is not None:
            m_entry = mat_id_to_folder.get(drec["face_mat_id"])
            if m_entry is not None:
                image_mat_folders[m_entry[0]] = drec["name"]

    # Definitions: GUIDs, paths, load times, descriptions, dictionaries
    for drec in def_records:
        dname = drec["name"]
        detype = drec["etype"]
        if dname:
            _scan_string_for_contacts(
                dname,
                ProvenanceSource(
                    "model.dat > F901 > 7017 > 7117 > 7C15 > 7E15", detype, dname
                ),
                contacts,
                seen_contacts,
            )
        if drec["desc"]:
            _scan_string_for_contacts(
                drec["desc"],
                ProvenanceSource(
                    "model.dat > F901 > 7017 > 7117 > 7C15 > 7F15", detype, dname
                ),
                contacts,
                seen_contacts,
            )
        if drec["guid"]:
            items.append(
                ProvenanceItem(
                    "definition_guid",
                    drec["guid"],
                    ProvenanceSource(
                        "model.dat > F901 > 7017 > 7117 > 7C15 > 7D15", detype, dname
                    ),
                )
            )
        if drec["load_time"] > 0:
            items.append(
                ProvenanceItem(
                    "definition_load_time",
                    drec["load_time"],
                    ProvenanceSource(
                        "model.dat > F901 > 7017 > 7117 > 7C15 > 8115", detype, dname
                    ),
                )
            )
        if drec["path"]:
            p_kind = "image_path" if detype == "image_definition" else "definition_path"
            items.append(
                ProvenanceItem(
                    p_kind,
                    drec["path"],
                    ProvenanceSource(
                        "model.dat > F901 > 7017 > 7117 > 7C15 > 8015", detype, dname
                    ),
                )
            )
        if drec["dicts"]:
            _record_attribute_dictionaries(
                drec["dicts"],
                "model.dat > F901 > 7017 > 7117 > 7C15 > 8813 > D007 > DC05 > DD05 > B336({name!r})",
                detype,
                dname,
                items,
                contacts,
                seen_contacts,
            )

    # Materials & imported images from materials/<folder>/material.xml
    real_mat_folders = {f for f, _, _ in mat_id_to_folder.values()}
    for folder, minfo in mat_xml_info.items():
        mname = minfo["name"]
        entry_path = minfo["entry"]
        tex_fn = minfo["texture_filename"]
        is_layer_mat = (
            folder in layer_folder_to_name or mname.startswith("Layer_")
        ) and folder not in real_mat_folders

        if not is_layer_mat and folder not in image_mat_folders and mname:
            _scan_string_for_contacts(
                mname,
                ProvenanceSource(f"{entry_path} (mat:material/@name)", "material", mname),
                contacts,
                seen_contacts,
            )

        if tex_fn:
            if folder in image_mat_folders:
                img_def_name = image_mat_folders[folder]
                items.append(
                    ProvenanceItem(
                        "image_path",
                        tex_fn,
                        ProvenanceSource(
                            f"{entry_path} (mat:texture/@textureFilename)",
                            "image",
                            img_def_name,
                        ),
                    )
                )
            elif is_layer_mat:
                tag_name = layer_folder_to_name.get(folder, mname[6:])
                items.append(
                    ProvenanceItem(
                        "texture_path",
                        tex_fn,
                        ProvenanceSource(
                            f"{entry_path} (mat:texture/@textureFilename)",
                            "layer",
                            tag_name,
                        ),
                    )
                )
            else:
                items.append(
                    ProvenanceItem(
                        "texture_path",
                        tex_fn,
                        ProvenanceSource(
                            f"{entry_path} (mat:texture/@textureFilename)",
                            "material",
                            mname,
                        ),
                    )
                )

        xml_dicts = minfo.get("dicts") or {}
        if xml_dicts:
            mat_etype = (
                "image"
                if folder in image_mat_folders
                else ("layer" if is_layer_mat else "material")
            )
            mat_ename = (
                image_mat_folders[folder]
                if folder in image_mat_folders
                else (
                    layer_folder_to_name.get(folder, mname[6:])
                    if is_layer_mat
                    else mname
                )
            )
            _record_attribute_dictionaries(
                xml_dicts,
                f"{entry_path} (AttributeDictionary {{name!r}})",
                mat_etype,
                mat_ename,
                items,
                contacts,
                seen_contacts,
            )

    for _mid, (folder, _owner_b, mdicts) in mat_id_to_folder.items():
        if mdicts:
            mname = mat_xml_info.get(folder, {}).get("name", folder)
            _record_attribute_dictionaries(
                mdicts,
                "model.dat > F701 > D430 > D530 > C832 > DC05 > DD05 > B336({name!r})",
                "material",
                mname,
                items,
                contacts,
                seen_contacts,
            )

    for lname, ldicts in layer_records:
        if lname:
            _scan_string_for_contacts(
                lname,
                ProvenanceSource(
                    "model.dat > F801 > 983A > 993A > 8C3C > 8D3C", "layer", lname
                ),
                contacts,
                seen_contacts,
            )
        if ldicts:
            _record_attribute_dictionaries(
                ldicts,
                "model.dat > F801 > 983A > 993A > 8C3C > DC05 > DD05 > B336({name!r})",
                "layer",
                lname,
                items,
                contacts,
                seen_contacts,
            )

    # Styles
    seen_style_paths: set = set()
    for pool_tag, st_name, st_desc, st_path in style_records:
        if st_name:
            _scan_string_for_contacts(
                st_name,
                ProvenanceSource(
                    f"model.dat > 0602 > 7869 > {pool_tag} > 6C6B > 6F6B",
                    "style",
                    st_name,
                ),
                contacts,
                seen_contacts,
            )
        if st_desc:
            _scan_string_for_contacts(
                st_desc,
                ProvenanceSource(
                    f"model.dat > 0602 > 7869 > {pool_tag} > 6C6B > 706B",
                    "style",
                    st_name,
                ),
                contacts,
                seen_contacts,
            )
        if st_path and st_path not in seen_style_paths:
            seen_style_paths.add(st_path)
            items.append(
                ProvenanceItem(
                    "style_path",
                    st_path,
                    ProvenanceSource(
                        f"model.dat > 0602 > 7869 > {pool_tag} > 6C6B > 6E6B",
                        "style",
                        st_name,
                    ),
                )
            )
    for entry_name, sx_name, sx_desc in style_xml_texts:
        if sx_name:
            _scan_string_for_contacts(
                sx_name,
                ProvenanceSource(f"{entry_name} (sty:style/@name)", "style", sx_name),
                contacts,
                seen_contacts,
            )
        if sx_desc:
            _scan_string_for_contacts(
                sx_desc,
                ProvenanceSource(f"{entry_name} (sty:style/@desc)", "style", sx_name),
                contacts,
                seen_contacts,
            )
    for entry_name, sx_name, elem_local, attr_local, sx_path in style_xml_paths:
        items.append(
            ProvenanceItem(
                "style_path",
                sx_path,
                ProvenanceSource(
                    f"{entry_name} ({elem_local}/@{attr_local})",
                    "style",
                    sx_name,
                ),
            )
        )

    # Classification schemas (model.dat > 0502 > 8467 > 8567)
    for c_path, c_name in classification_records:
        if c_name:
            _scan_string_for_contacts(
                c_name,
                ProvenanceSource(
                    "model.dat > 0502 > 8467 > 8667",
                    "classification",
                    c_name,
                ),
                contacts,
                seen_contacts,
            )
        if c_path:
            items.append(
                ProvenanceItem(
                    "classification_path",
                    c_path,
                    ProvenanceSource(
                        "model.dat > 0502 > 8467 > 8567",
                        "classification",
                        c_name,
                    ),
                )
            )

    # Scenes
    for pg_name, pg_disp, pg_dicts, _pg_shadow in scene_records:
        if pg_name:
            _scan_string_for_contacts(
                pg_name,
                ProvenanceSource(
                    "model.dat > 0702 > 606D > 616D > 4871 > 546F > 556F",
                    "scene",
                    pg_name,
                ),
                contacts,
                seen_contacts,
            )
        if pg_disp and pg_disp != pg_name:
            _scan_string_for_contacts(
                pg_disp,
                ProvenanceSource(
                    "model.dat > 0702 > 606D > 616D > 4871 > 5371",
                    "scene",
                    pg_name,
                ),
                contacts,
                seen_contacts,
            )
        if pg_dicts:
            _record_attribute_dictionaries(
                pg_dicts,
                "model.dat > 0702 > 606D > 616D > 4871 > 546F > DC05 > DD05 > B336({name!r})",
                "scene",
                pg_name,
                items,
                contacts,
                seen_contacts,
            )

    # ShadowInfo + root model dictionaries (GeoReference, GSU_ContributorsInfo, 3DWarehouse, plugins)
    georef_dict = root_dicts.get("GeoReference")
    is_georef = bool(georef_dict.get("UsesGeoReferencing")) if isinstance(georef_dict, dict) else False
    places = [("model.dat > 0402 > 9065", "model", "", shadow_info)]
    places += [
        ("model.dat > 0702 > 606D > 616D > 4871 > 4E71 > 9065", "scene", pg_name, pg_shadow)
        for pg_name, _pg_disp, _pg_dicts, pg_shadow in scene_records
    ]
    for record, etype, ename, info in places:
        _record_shadow_info(
            info,
            is_georef,
            (record, f"{record} > 9365", f"{record} > 9465"),
            etype,
            ename,
            items,
            contacts,
            seen_contacts,
        )

    if root_dicts:
        _record_attribute_dictionaries(
            root_dicts,
            "model.dat > F601 > 8813 > D007 > DC05 > DD05 > B336({name!r})",
            "model",
            "",
            items,
            contacts,
            seen_contacts,
        )

    items.extend(contacts)
    derived = _build_derived_summary(items)

    return ProvenanceReport(
        file=str(skp_path),
        format="vff",
        sketchup_version=version,
        file_guid=file_guid,
        model_name=model_name,
        model_description=model_desc,
        items=tuple(items),
        derived=derived,
        unread_root_entities=0,
    )


# ── Classic MFC (SketchUp 3–2020) provenance extraction ──────────────────


def _extract_legacy_dicts_with_nested(raw_attrs: Any) -> Dict[str, Dict[str, Any]]:
    """Extract classic ``CAttributeNamed`` dictionaries, including nested ``sub_attrs``."""
    if not isinstance(raw_attrs, dict):
        return {}
    out: Dict[str, Dict[str, Any]] = {}
    for _class_name, value in raw_attrs.get("children", ()):
        if not isinstance(value, dict) or value.get("k") != "dict":
            continue
        name = value.get("name")
        if not isinstance(name, str):
            continue
        entries: Dict[str, Any] = dict(value.get("entries") or {})
        sub = _extract_legacy_dicts_with_nested(value.get("sub_attrs"))
        if sub:
            entries[_SUBDICTS_KEY] = sub
        if name in out:
            prev_sub = out[name].get(_SUBDICTS_KEY)
            out[name].update(entries)
            if isinstance(prev_sub, dict) and sub:
                merged_sub = dict(prev_sub)
                merged_sub.update(sub)
                out[name][_SUBDICTS_KEY] = merged_sub
        else:
            out[name] = entries
    return out


def _read_classic_premodel_dicts_with_props(data: bytes) -> Dict[str, Dict[str, Any]]:
    ver_m = re.search(rb"\{(\d+)\.", data[:0x60].replace(b"\x00", b""))
    if not ver_m:
        return {}
    ver = int(ver_m.group(1))
    end = len(data)
    for cname in (b"CMaterial", b"CLayer", b"CComponentDefinition"):
        needle = struct.pack("<H", len(cname)) + cname
        pos_c = 0
        while True:
            idx_c = data.find(needle, pos_c, end)
            if idx_c < 0:
                break
            if idx_c >= 4 and data[idx_c - 4 : idx_c - 2] == b"\xff\xff":
                end = idx_c - 4
                break
            pos_c = idx_c + 1
    cls = data.find(b"\xff\xff", 0, end)
    while cls >= 0 and data[cls + 4 : cls + 25] != b"\x13\x00CAttributeContainer":
        cls = data.find(b"\xff\xff", cls + 1, end)
    if cls < 0:
        return {}

    pid = rb"\x00" if ver >= 17 else b""
    named_refs: Dict[int, int] = {}
    for m in re.finditer(
        rb"(?=([\x01-\xff][\x80-\xff])\x00\x00" + pid + rb"....\xff\xfe\xff)",
        data[cls:end],
        re.DOTALL,
    ):
        tag = int.from_bytes(m.group(1), "little") & 0x7FFF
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
    try:
        _, n, v = ar.read_object(r)
        if n == "CAttributeContainer" and isinstance(v, dict):
            containers.append(v)
    except (LegacyParseError, struct.error, IndexError, UnicodeDecodeError, ValueError):
        pass
    cslot = ar.class_slot.get("CAttributeContainer")
    if cslot is not None:
        tag_bytes = struct.pack("<H", 0x8000 | cslot)
        pos = r.pos
        while True:
            pos = data.find(tag_bytes, pos, end)
            if pos < 0:
                break
            saved = ar.next_slot
            try:
                r.pos = pos
                _, n, v = ar.read_object(r)
            except (LegacyParseError, struct.error, IndexError, UnicodeDecodeError, ValueError):
                ar.next_slot = saved
                pos += 1
                continue
            if n == "CAttributeContainer" and isinstance(v, dict):
                containers.append(v)
            pos = max(r.pos, pos + 1)

    out: Dict[str, Dict[str, Any]] = {}
    for c in containers:
        for dname, entries in _extract_legacy_dicts_with_nested(c).items():
            prev = out.setdefault(dname, {})
            prev_sub = prev.get(_SUBDICTS_KEY)
            new_sub = entries.get(_SUBDICTS_KEY)
            prev.update(entries)
            if isinstance(prev_sub, dict) and isinstance(new_sub, dict):
                merged_sub = dict(prev_sub)
                merged_sub.update(new_sub)
                prev[_SUBDICTS_KEY] = merged_sub
    return out


def _read_classic_header_description(data: bytes) -> Tuple[Optional[int], str]:
    """Read the CSketchUpModel header description string right before SUOptionsManager."""
    eovm_marker = "End-Of-Version-Map".encode("utf-16-le")
    idx = data.find(eovm_marker, 0, 8192)
    if idx < 0:
        return None, ""
    start = idx + len(eovm_marker)
    # SUOptionsManager starts with u32(3) + u32(provider_count 1..16) + UTF-16 string
    # ('NamedOptions' or 'UnitsOptions'). The description UTF-16 string sits immediately
    # before that u32(3).
    for opt_name in ("NamedOptions", "UnitsOptions"):
        opt_bytes = opt_name.encode("utf-16-le")
        opt_idx = data.find(opt_bytes, start, start + 16384)
        if opt_idx < 0:
            continue
        # Back up over UTF-16 marker (4B for <255 len) and two u32s (8B)
        hdr_pos = opt_idx - 12
        if hdr_pos <= start or data[opt_idx - 4 : opt_idx - 1] != _STR_MARKER:
            continue
        ver_word, cnt_word = struct.unpack_from("<2I", data, hdr_pos)
        if ver_word not in (1, 2, 3) or not (1 <= cnt_word <= 20):
            continue
        # Scan from start..hdr_pos for the UTF-16 string that ends exactly at hdr_pos
        pos = start
        while True:
            s_idx = data.find(_STR_MARKER, pos, hdr_pos)
            if s_idx < 0:
                break
            try:
                rr = _R(data, s_idx)
                desc = rr.utf16()
                if rr.pos == hdr_pos:
                    return s_idx, desc
            except (LegacyParseError, struct.error, IndexError):
                pass
            pos = s_idx + 1
    return None, ""


def _parse_classic_shadow_at(data: bytes, pos: int) -> Optional[Dict[str, Any]]:
    try:
        r = _R(data, pos)
        sh_time = r.u32()
        dst_b = r.u8()
        if dst_b not in (0, 1):
            return None
        city = r.utf16()
        country = r.utf16()
        if len(city) > 256 or len(country) > 256:
            return None
        lon, lat, tz = r.f64s(3)
        if not (
            math.isfinite(lon)
            and math.isfinite(lat)
            and math.isfinite(tz)
            and -180.5 <= lon <= 180.5
            and -90.5 <= lat <= 90.5
            and -25.0 <= tz <= 25.0
        ):
            return None
        # Other bytes read as numbers, such as the axes of a scene.
        if any(0.0 < abs(v) < sys.float_info.min for v in (lon, lat, tz)):
            return None
        # North is one unit vector, (sin a, cos a, 0). Any direction is accepted: files
        # scrubbed with openskp 1.11.0 or older hold (0, 0, 1).
        nx, ny, nz = r.f64s(3)
        if not abs(math.hypot(nx, ny, nz) - 1.0) < 1e-3:
            return None
        return {
            "offset": pos,
            "end": r.pos,
            "city": city,
            "country": country,
            "latitude": lat,
            "longitude": lon,
            "tz_offset": tz,
            "shadow_time": sh_time,
        }
    except (LegacyParseError, struct.error, IndexError):
        return None


def _read_classic_shadow_info(data: bytes, ar: _Archive) -> Optional[Dict[str, Any]]:
    if not ar.root_stopped_early:
        try:
            r = _R(data, ar.r.pos)
            nrel = r.u32()
            if nrel <= 100000:
                for _ in range(nrel):
                    ar.read_object(r, expect="CRelationship")
                r.u16()
                if ar.ver >= 4:
                    ar.read_object(r, expect="CAttributeContainer")
                    if ar.has_pid:
                        _skip_pid(r)
                parsed = _parse_classic_shadow_at(data, r.pos)
                if parsed is not None:
                    return parsed
        except (LegacyParseError, struct.error, IndexError):
            pass

    # Fallback scan in the document tail when root_stopped_early is True:
    # locate two consecutive UTF-16 strings (city, country) preceded by u32+u8
    # and followed by valid (lon, lat, tz, unit north vector).
    pos = ar.r.pos
    end = len(data) - 64
    while True:
        idx = data.find(_STR_MARKER, pos, end)
        if idx < 0:
            break
        if idx >= ar.r.pos + 5:
            cand = _parse_classic_shadow_at(data, idx - 5)
            if cand is not None:
                return cand
        pos = idx + 1
    return None


def _read_classic_scene_shadow_infos(
    data: bytes, ar: _Archive
) -> List[Tuple[str, Dict[str, Any]]]:
    """``(scene name, shadow info)`` of each scene that saves its shadows.

    When the scene list is not readable, the shadow records in it are found by
    their own structure, and the names are empty.
    """
    pages = _read_page_list(data, ar)
    if pages is not None:
        found = [
            (pg["name"], _parse_classic_shadow_at(data, pg["shadow_info_pos"]))
            for pg in pages
            if "shadow_info_pos" in pg
        ]
    else:
        start = data.find(b"CViewPage", ar.r.pos)
        found = [
            ("", _parse_classic_shadow_at(data, m.start() - 5))
            for m in re.compile(re.escape(_STR_MARKER)).finditer(data, start)
        ]
    return [(name, info) for name, info in found if info is not None]


def _scan_classic_styles_and_watermarks(
    data: bytes, start_pos: int, ver: int
) -> Tuple[
    List[Tuple[int, int, int, str, str, str]],
    List[Tuple[int, int, int, str, str]],
]:
    """Scan saved and working ``CSkpStyle`` records plus ``CWatermark`` entries in the classic tail."""
    styles: List[Tuple[int, int, int, str, str, str]] = []
    watermarks: List[Tuple[int, int, int, str, str]] = []
    m0 = re.search(rb"\xff\xff([\x01-\x04])\x00\x09\x00CSkpStyle", data[start_pos:])
    if m0 is None:
        return styles, watermarks
    schema = m0.group(1)[0]
    tail_s = start_pos + m0.start()

    def _try_style_at(
        hdr_off: int, after_cls: int, *, require_prop: bool
    ) -> Optional[Tuple[int, int, int, str, str, str]]:
        try:
            r = _R(data, after_cls)
            if r.u16() != 0:
                return None
            if schema >= 2 and ver >= 17:
                _skip_pid(r)
            r.raw(16)
            if data[r.pos : r.pos + 3] != _STR_MARKER:
                return None
            sp0 = r.pos
            st_path = r.utf16()
            sp1 = r.pos
            fmt_ver = r.u32()
            if fmt_ver not in (1, 2, 3, 4):
                return None
            if data[r.pos : r.pos + 3] != _STR_MARKER:
                return None
            st_name = r.utf16()
            if data[r.pos : r.pos + 3] != _STR_MARKER:
                return None
            st_desc = r.utf16()
            prop_cnt = r.u32()
            if prop_cnt > 500 or (require_prop and prop_cnt == 0):
                return None
            if prop_cnt > 0:
                pid0 = r.u32()
                vcnt0 = r.u32()
                if vcnt0 == 0 or vcnt0 > 32 or (require_prop and not (1000 <= pid0 <= 6000)):
                    return None
                for _ in range(vcnt0):
                    sz0 = _STYLE_VALUE_SIZES.get(r.u32())
                    if sz0 is None:
                        return None
                    r.raw(sz0)
            return (hdr_off, sp0, sp1, st_name, st_desc, st_path)
        except (LegacyParseError, struct.error, IndexError):
            return None

    first_st = _try_style_at(tail_s, start_pos + m0.end(), require_prop=False)
    if first_st is not None:
        styles.append(first_st)

    pos = start_pos + m0.end()
    while True:
        idx = data.find(b"\x00\x00", pos)
        if idx < 0 or idx + 36 > len(data):
            break
        matched = None
        if idx >= tail_s + 2:
            t2 = struct.unpack_from("<H", data, idx - 2)[0]
            if (t2 & 0x8000) and t2 not in (0xFFFF, 0x7FFF):
                matched = _try_style_at(idx - 2, idx, require_prop=True)
        if matched is None and idx >= tail_s + 6:
            t2, big = struct.unpack_from("<HI", data, idx - 6)
            if t2 == 0x7FFF and (big & 0x80000000):
                matched = _try_style_at(idx - 6, idx, require_prop=True)
        if matched is not None:
            styles.append(matched)
            pos = matched[2]
        else:
            pos = idx + 1

    wpos = tail_s
    while True:
        wi = data.find(b"\x89\x13\x00\x00", wpos)
        if wi < 0 or wi + 10 > len(data):
            break
        vcnt = struct.unpack_from("<I", data, wi + 4)[0]
        if 1 <= vcnt <= 32:
            try:
                rw = _R(data, wi + 8)
                cur_wms: List[Tuple[int, int, int, str, str]] = []
                ok = True
                for _ in range(vcnt):
                    w_off = rw.pos
                    wtag = rw.u16()
                    if wtag == 0:
                        continue
                    if wtag == 0x7FFF:
                        wbig = rw.u32()
                        if not (wbig & 0x80000000):
                            continue
                    elif wtag == 0xFFFF:
                        wsch = rw.u16()
                        wcl = rw.u16()
                        if wsch not in (1, 2, 3, 4) or rw.raw(wcl) != b"CWatermark":
                            ok = False
                            break
                    elif not (wtag & 0x8000):
                        continue
                    if rw.u16() != 0:
                        ok = False
                        break
                    if ver >= 17:
                        _skip_pid(rw)
                    inf_f = rw.u8()
                    if inf_f not in (0, 1) or data[rw.pos : rw.pos + 3] != _STR_MARKER:
                        ok = False
                        break
                    fp0 = rw.pos
                    inf_fn = rw.utf16()
                    fp1 = rw.pos
                    rw.raw(29)
                    if data[rw.pos : rw.pos + 3] != _STR_MARKER:
                        ok = False
                        break
                    wname = rw.utf16()
                    dtag = rw.u16()
                    if dtag == 0:
                        pass
                    elif dtag == 0xFFFF:
                        _ds = rw.u16()
                        dcl = rw.u16()
                        if rw.raw(dcl) != b"CDib":
                            ok = False
                            break
                        rw.u32()
                        rw.raw(rw.u32())
                    elif dtag == 0x7FFF:
                        dbig = rw.u32()
                        if dbig & 0x80000000:
                            rw.u32()
                            rw.raw(rw.u32())
                    elif dtag & 0x8000:
                        rw.u32()
                        rw.raw(rw.u32())
                    cur_wms.append((w_off, fp0, fp1, wname, inf_fn))
                if ok and cur_wms:
                    watermarks.extend(cur_wms)
                    wpos = rw.pos
                    continue
            except (LegacyParseError, struct.error, IndexError):
                pass
        wpos = wi + 4
    return styles, watermarks


def _read_classic_classifications_in_tail(
    data: bytes, start_pos: int
) -> List[Tuple[int, str, str, str]]:
    """Scan ``CSchemaZipFile`` (and ``CSchemaFile``) classification records in the classic document tail."""
    out: List[Tuple[int, str, str, str]] = []
    schema_decl = re.compile(
        rb"\xff\xff[\x00-\x05]\x00(?:\x0e\x00CSchemaZipFile|\x0b\x00CSchemaFile)"
    )
    for m in schema_decl.finditer(data, start_pos):
        if m.start() < start_pos + 4:
            continue
        cls_name = (
            "CSchemaZipFile"
            if data[m.start() + 6 : m.end()] == b"CSchemaZipFile"
            else "CSchemaFile"
        )
        is_zip = cls_name == "CSchemaZipFile"
        count = struct.unpack_from("<I", data, m.start() - 4)[0]
        if not (1 <= count <= 1000):
            continue
        try:
            r = _R(data, m.end())
            c_path = r.utf16()
            c_name = r.utf16()
            blob_len = r.u32()
            if r.pos + blob_len > len(data):
                continue
            if is_zip and blob_len >= 4 and data[r.pos : r.pos + 4] != b"PK\x03\x04":
                continue
            r.pos += blob_len
            out.append((m.start(), cls_name, c_name, c_path))
            for _ in range(count - 1):
                entry_off = r.pos
                tag = r.u16()
                if tag == 0x7FFF:
                    big = r.u32()
                    if not (big & 0x80000000):
                        break
                elif not (tag & 0x8000) or tag == 0xFFFF:
                    break
                sp = r.utf16()
                sn = r.utf16()
                blen = r.u32()
                if r.pos + blen > len(data):
                    break
                if is_zip and blen >= 4 and data[r.pos : r.pos + 4] != b"PK\x03\x04":
                    break
                r.pos += blen
                out.append((entry_off, cls_name, sn, sp))
        except (LegacyParseError, struct.error, IndexError):
            continue
    return out


def _read_classic_scene_texts(data: bytes, ar: _Archive) -> List[Tuple[str, str]]:
    m = _PAGE_DECL_RE.search(data, ar.r.pos)
    if m is not None:
        try:
            count = struct.unpack_from("<I", data, m.start() - 4)[0]
            if 1 <= count <= 10000:
                r = _R(data, m.start())
                classes = _PageClasses()
                scenes: List[Tuple[str, str]] = []
                for _ in range(count):
                    p0 = r.pos
                    kind, slot = _read_tag(r)
                    schema = classes.object(r, kind, slot, "CViewPage")
                    if r.u16() != 0:
                        raise LegacyParseError("scene attrs")
                    if schema >= 13 and ar.ver >= 17:
                        _skip_pid(r)
                    sname = r.utf16()
                    sdesc = r.utf16()
                    # Advance r over the full record via _read_page_record
                    r.pos = p0
                    _read_page_record(r, _PageClasses() if len(scenes) == 0 else classes, ar.ver)
                    scenes.append((sname, sdesc))
                return scenes
        except (LegacyParseError, struct.error, IndexError, ValueError):
            pass
    try:
        return [(pg.get("name", ""), "") for pg in _scan_pages(data, ar)]
    except Exception:
        return []


def _provenance_classic(
    skp_path: pathlib.Path,
    *,
    data_override: Optional[bytes] = None,
    walked: Optional[Tuple[_Archive, list, list, list]] = None,
) -> ProvenanceReport:
    data = data_override if data_override is not None else skp_path.read_bytes()
    if not data.startswith(b"\xff\xfe\xff\x0e"):
        raise SkpParseError("Not a valid SketchUp file (bad header magic)", stage="header")

    items: List[ProvenanceItem] = []
    contacts: List[ProvenanceItem] = []
    seen_contacts: set = set()

    r_hdr = _R(data, 0)
    try:
        magic = r_hdr.utf16()
        if magic != "SketchUp Model":
            raise SkpParseError("Not a valid SketchUp file (bad header magic)", stage="header")
        ver_pos = r_hdr.pos
        ver_raw = r_hdr.utf16()
        version = ver_raw.strip("{}") or "unknown"
        guid_pos = r_hdr.pos
        guid_bytes = r_hdr.raw(16)
        file_guid = _win16_to_uuid_str(guid_bytes)
        path_pos = r_hdr.pos
        hdr_path = r_hdr.utf16()
        ts_pos = r_hdr.pos
        hdr_ts = r_hdr.u32()
    except SkpParseError:
        raise
    except Exception as exc:
        raise SkpParseError(f"Malformed classic .skp header: {exc}", stage="header") from exc

    items.append(
        ProvenanceItem("format", "classic", ProvenanceSource("file header @0x0000", "file"))
    )
    items.append(
        ProvenanceItem(
            "sketchup_version",
            version,
            ProvenanceSource(f"file header @{ver_pos:#06x}", "file"),
        )
    )
    items.append(
        ProvenanceItem(
            "file_guid",
            file_guid,
            ProvenanceSource(f"file header @{guid_pos:#06x}", "file"),
        )
    )
    if hdr_path:
        items.append(
            ProvenanceItem(
                "model_path",
                hdr_path,
                ProvenanceSource(f"file header @{path_pos:#06x}", "file"),
            )
        )
    if hdr_ts > 0:
        items.append(
            ProvenanceItem(
                "save_time",
                hdr_ts,
                ProvenanceSource(f"file header @{ts_pos:#06x}", "file"),
            )
        )

    if walked is not None:
        ar, root_ents, layers, materials = walked
    else:
        try:
            ar, root_ents, layers, materials = _walk(data)
        except (SkpParseError, RecursionError, MemoryError):
            raise
        except Exception as exc:
            raise SkpParseError(f"legacy .skp parse failed: {exc}", stage="legacy_walk") from exc

    premodel_dicts = _read_classic_premodel_dicts_with_props(data)
    model_props = premodel_dicts.pop("ModelProperties", {})
    hdr_desc_pos, hdr_desc = _read_classic_header_description(data)

    prop_name = model_props.get("Name")
    prop_desc = model_props.get("Description")
    model_name = prop_name if isinstance(prop_name, str) else ""
    model_desc = (
        prop_desc
        if isinstance(prop_desc, str) and prop_desc
        else (hdr_desc or (prop_desc if isinstance(prop_desc, str) else ""))
    )

    if model_name:
        src = ProvenanceSource("CAttributeNamed 'ModelProperties'['Name']", "model")
        items.append(ProvenanceItem("model_name", model_name, src))
        _scan_string_for_contacts(model_name, src, contacts, seen_contacts)

    if model_desc:
        if isinstance(prop_desc, str) and prop_desc == model_desc:
            src = ProvenanceSource(
                "CAttributeNamed 'ModelProperties'['Description']", "model"
            )
        else:
            loc = f" @{hdr_desc_pos:#06x}" if hdr_desc_pos is not None else ""
            src = ProvenanceSource(f"CSketchUpModel description{loc}", "model")
        items.append(ProvenanceItem("model_description", model_desc, src))
        _scan_string_for_contacts(model_desc, src, contacts, seen_contacts)
        if (
            hdr_desc
            and isinstance(prop_desc, str)
            and prop_desc
            and hdr_desc != prop_desc
        ):
            loc = f" @{hdr_desc_pos:#06x}" if hdr_desc_pos is not None else ""
            src2 = ProvenanceSource(f"CSketchUpModel description{loc}", "model")
            items.append(ProvenanceItem("model_description", hdr_desc, src2))
            _scan_string_for_contacts(hdr_desc, src2, contacts, seen_contacts)

    slots = ar.slots

    # Map CImage entities -> image definition slots -> backing <auto> material slots
    image_def_slots: Dict[int, List[Dict[str, Any]]] = {}
    for _s, ent in slots.items():
        if ent[0] == "obj" and ent[1] == "CImage" and isinstance(ent[2], dict):
            image_def_slots.setdefault(ent[2]["def"], []).append(ent[2])

    image_mat_slots: Dict[int, str] = {}
    for def_slot in image_def_slots:
        dent = slots.get(def_slot)
        if dent and dent[0] == "obj" and isinstance(dent[2], dict):
            dname = dent[2].get("name", "")
            for _es, _en, ev in dent[2].get("ents", ()):
                if isinstance(ev, dict) and ev.get("k") == "face":
                    fmat = (ev.get("db") or {}).get("mat")
                    if fmat:
                        image_mat_slots[fmat] = dname

    def scan_classic_entity_list(ents, owner_prefix: str) -> None:
        for _es, en, ev in ents:
            if not isinstance(ev, dict):
                continue
            k = ev.get("k")
            if k == "instance":
                iname = ev.get("name", "")
                ietype = "group" if en == "CGroup" else "instance"
                cls_name = "CGroup" if en == "CGroup" else "CComponentInstance"
                if iname:
                    _scan_string_for_contacts(
                        iname,
                        ProvenanceSource(f"{owner_prefix}{cls_name}.name", ietype, iname),
                        contacts,
                        seen_contacts,
                    )
                raw_ia = ev.get("attrs")
                idicts = _extract_legacy_dicts_with_nested(raw_ia) if raw_ia else {}
                if idicts:
                    _record_attribute_dictionaries(
                        idicts,
                        f"{owner_prefix}{cls_name} > CAttributeNamed {{name!r}}",
                        ietype,
                        iname,
                        items,
                        contacts,
                        seen_contacts,
                    )
            elif k == "image":
                img_path = ev.get("path", "")
                def_ent = slots.get(ev.get("def"))
                img_name = (
                    def_ent[2].get("name", "")
                    if def_ent and isinstance(def_ent[2], dict)
                    else ""
                )
                if img_path:
                    items.append(
                        ProvenanceItem(
                            "image_path",
                            img_path,
                            ProvenanceSource(
                                f"{owner_prefix}CImage.path", "image", img_name
                            ),
                        )
                    )
            elif k == "face":
                raw_fa = ev.get("attrs")
                fdicts = _extract_legacy_dicts_with_nested(raw_fa) if raw_fa else {}
                if fdicts:
                    _record_attribute_dictionaries(
                        fdicts,
                        f"{owner_prefix}CFace > CAttributeNamed {{name!r}}",
                        "face",
                        "",
                        items,
                        contacts,
                        seen_contacts,
                    )
            elif k == "text":
                tstr = ev.get("text", "")
                if tstr:
                    _scan_string_for_contacts(
                        tstr,
                        ProvenanceSource(f"{owner_prefix}CText.text", "text"),
                        contacts,
                        seen_contacts,
                    )
            elif k == "dimension":
                dstr = ev.get("text", "")
                if dstr:
                    _scan_string_for_contacts(
                        dstr,
                        ProvenanceSource(
                            f"{owner_prefix}CDimensionLinear.text", "dimension"
                        ),
                        contacts,
                        seen_contacts,
                    )
            elif k == "sectionplane":
                sp_name = ev.get("name", "")
                sp_lbl = ev.get("label", "")
                if sp_name:
                    _scan_string_for_contacts(
                        sp_name,
                        ProvenanceSource(
                            f"{owner_prefix}CSectionPlane.name",
                            "section_plane",
                            sp_name,
                        ),
                        contacts,
                        seen_contacts,
                    )
                if sp_lbl:
                    _scan_string_for_contacts(
                        sp_lbl,
                        ProvenanceSource(
                            f"{owner_prefix}CSectionPlane.label",
                            "section_plane",
                            sp_name,
                        ),
                        contacts,
                        seen_contacts,
                    )

    # Definitions
    for s, ent in slots.items():
        if ent[0] == "obj" and ent[1] == "CComponentDefinition" and isinstance(ent[2], dict):
            d = ent[2]
            dname = d.get("name", "")
            ddesc = d.get("description", "")
            dpath = d.get("path", "")
            dtime = d.get("load_time", 0)
            dguid_hex = d.get("guid", "")
            detype = (
                "image_definition"
                if s in image_def_slots
                else ("group_definition" if d.get("is_group") else "definition")
            )
            if dname:
                _scan_string_for_contacts(
                    dname,
                    ProvenanceSource("CComponentDefinition.name", detype, dname),
                    contacts,
                    seen_contacts,
                )
            if ddesc:
                _scan_string_for_contacts(
                    ddesc,
                    ProvenanceSource("CComponentDefinition.description", detype, dname),
                    contacts,
                    seen_contacts,
                )
            if len(dguid_hex) == 32:
                items.append(
                    ProvenanceItem(
                        "definition_guid",
                        _hex32_to_ifc_guid(dguid_hex),
                        ProvenanceSource("CComponentDefinition.guid", detype, dname),
                    )
                )
            if isinstance(dtime, int) and dtime > 0:
                items.append(
                    ProvenanceItem(
                        "definition_load_time",
                        dtime,
                        ProvenanceSource(
                            "CComponentDefinition.load_time", detype, dname
                        ),
                    )
                )
            if dpath:
                pkind = "image_path" if detype == "image_definition" else "definition_path"
                items.append(
                    ProvenanceItem(
                        pkind,
                        dpath,
                        ProvenanceSource("CComponentDefinition.path", detype, dname),
                    )
                )
            ddicts = _extract_legacy_dicts_with_nested(d.get("attrs"))
            if ddicts:
                _record_attribute_dictionaries(
                    ddicts,
                    "CComponentDefinition > CAttributeNamed {name!r}",
                    detype,
                    dname,
                    items,
                    contacts,
                    seen_contacts,
                )
            scan_classic_entity_list(
                d.get("ents", ()), f"CComponentDefinition({dname!r}) > "
            )

    # Root entities
    scan_classic_entity_list(root_ents, "root > ")

    # Materials & image backing <auto> materials
    for s, mv in materials:
        mname = mv.get("name", "")
        tex_file = mv.get("tex_file", "")
        if s in image_mat_slots:
            if tex_file:
                items.append(
                    ProvenanceItem(
                        "image_path",
                        tex_file,
                        ProvenanceSource(
                            "CMaterial.tex_file (CImage)",
                            "image",
                            image_mat_slots[s],
                        ),
                    )
                )
        else:
            if mname:
                _scan_string_for_contacts(
                    mname,
                    ProvenanceSource("CMaterial.name", "material", mname),
                    contacts,
                    seen_contacts,
                )
            if tex_file:
                items.append(
                    ProvenanceItem(
                        "texture_path",
                        tex_file,
                        ProvenanceSource("CMaterial.tex_file", "material", mname),
                    )
                )
        mdicts = _extract_legacy_dicts_with_nested(mv.get("attrs"))
        if mdicts:
            _record_attribute_dictionaries(
                mdicts,
                "CMaterial > CAttributeNamed {name!r}",
                "material",
                mname,
                items,
                contacts,
                seen_contacts,
            )
        mtdicts = _extract_legacy_dicts_with_nested(mv.get("tex_attrs"))
        if mtdicts:
            _record_attribute_dictionaries(
                mtdicts,
                "CMaterial.texture > CAttributeNamed {name!r}",
                "material",
                mname,
                items,
                contacts,
                seen_contacts,
            )

    # Layers
    for _s, lv in layers:
        lname = lv.get("name", "")
        if lname:
            _scan_string_for_contacts(
                lname,
                ProvenanceSource("CLayer.name", "layer", lname),
                contacts,
                seen_contacts,
            )
        ltex = lv.get("tex_file", "")
        if ltex:
            items.append(
                ProvenanceItem(
                    "texture_path",
                    ltex,
                    ProvenanceSource("CLayer.tex_file", "layer", lname),
                )
            )
        ldicts = _extract_legacy_dicts_with_nested(lv.get("attrs"))
        if ldicts:
            _record_attribute_dictionaries(
                ldicts,
                "CLayer > CAttributeNamed {name!r}",
                "layer",
                lname,
                items,
                contacts,
                seen_contacts,
            )
        ltdicts = _extract_legacy_dicts_with_nested(lv.get("tex_attrs"))
        if ltdicts:
            _record_attribute_dictionaries(
                ltdicts,
                "CLayer.texture > CAttributeNamed {name!r}",
                "layer",
                lname,
                items,
                contacts,
                seen_contacts,
            )

    # Styles, watermarks & scenes in document tail
    seen_style_paths: set = set()
    tail_styles, tail_watermarks = _scan_classic_styles_and_watermarks(
        data, ar.r.pos, ar.ver
    )
    for st_off, _sp0, _sp1, st_name, st_desc, st_path in tail_styles:
        if st_name:
            _scan_string_for_contacts(
                st_name,
                ProvenanceSource(f"CSkpStyle.name @{st_off:#06x}", "style", st_name),
                contacts,
                seen_contacts,
            )
        if st_desc:
            _scan_string_for_contacts(
                st_desc,
                ProvenanceSource(
                    f"CSkpStyle.description @{st_off:#06x}", "style", st_name
                ),
                contacts,
                seen_contacts,
            )
        if st_path and st_path not in seen_style_paths:
            seen_style_paths.add(st_path)
            items.append(
                ProvenanceItem(
                    "style_path",
                    st_path,
                    ProvenanceSource(f"CSkpStyle.path @{st_off:#06x}", "style", st_name),
                )
            )
    for wm_off, _fp0, _fp1, wm_name, wm_fn in tail_watermarks:
        if wm_name:
            _scan_string_for_contacts(
                wm_name,
                ProvenanceSource(f"CWatermark.name @{wm_off:#06x}", "style", wm_name),
                contacts,
                seen_contacts,
            )
        if wm_fn:
            items.append(
                ProvenanceItem(
                    "style_path",
                    wm_fn,
                    ProvenanceSource(
                        f"CWatermark.info_filename @{wm_off:#06x}", "style", wm_name
                    ),
                )
            )

    for sname, sdesc in _read_classic_scene_texts(data, ar):
        if sname:
            _scan_string_for_contacts(
                sname,
                ProvenanceSource("CViewPage.name", "scene", sname),
                contacts,
                seen_contacts,
            )
        if sdesc:
            _scan_string_for_contacts(
                sdesc,
                ProvenanceSource("CViewPage.description", "scene", sname),
                contacts,
                seen_contacts,
            )

    for c_off, cls_name, c_name, c_path in _read_classic_classifications_in_tail(
        data, ar.r.pos
    ):
        if c_name:
            _scan_string_for_contacts(
                c_name,
                ProvenanceSource(f"{cls_name}.name @{c_off:#06x}", "classification", c_name),
                contacts,
                seen_contacts,
            )
        if c_path:
            items.append(
                ProvenanceItem(
                    "classification_path",
                    c_path,
                    ProvenanceSource(
                        f"{cls_name}.path @{c_off:#06x}",
                        "classification",
                        c_name,
                    ),
                )
            )

    # ShadowInfo + premodel attribute dictionaries
    georef_dict = premodel_dicts.get("GeoReference")
    is_georef = bool(georef_dict.get("UsesGeoReferencing")) if isinstance(georef_dict, dict) else False
    places = [("CShadowInfo", "model", "", _read_classic_shadow_info(data, ar))]
    places += [
        ("CViewPage > CShadowInfo", "scene", sname, info)
        for sname, info in _read_classic_scene_shadow_infos(data, ar)
    ]
    for record, etype, ename, info in places:
        at = f"@{info['offset']:#06x}" if info is not None else ""
        _record_shadow_info(
            info,
            is_georef,
            (f"{record} {at}", f"{record}.City {at}", f"{record}.Country {at}"),
            etype,
            ename,
            items,
            contacts,
            seen_contacts,
        )

    if premodel_dicts:
        _record_attribute_dictionaries(
            premodel_dicts,
            "CSketchUpModel > CAttributeNamed {name!r}",
            "model",
            "",
            items,
            contacts,
            seen_contacts,
        )

    items.extend(contacts)
    derived = _build_derived_summary(items)

    return ProvenanceReport(
        file=str(skp_path),
        format="classic",
        sketchup_version=version,
        file_guid=file_guid,
        model_name=model_name,
        model_description=model_desc,
        items=tuple(items),
        derived=derived,
        unread_root_entities=ar.unread_root_entities,
    )


# ── Public entry point ───────────────────────────────────────────────────


def provenance_report(path: str | os.PathLike[str]) -> ProvenanceReport:
    """Inspect *path* and return a :class:`ProvenanceReport` of everything the
    ``.skp`` file stores about where it came from, plus path-derived summaries.
    """
    skp_path = pathlib.Path(path)
    with skp_path.open("rb") as f:
        header = f.read(512)
    if not header.startswith(b"\xff\xfe\xff\x0e"):
        raise SkpParseError(
            "Not a valid SketchUp file (bad header magic)", stage="header"
        )
    if is_legacy(header):
        return _provenance_classic(skp_path)
    return _provenance_vff(skp_path, header)
