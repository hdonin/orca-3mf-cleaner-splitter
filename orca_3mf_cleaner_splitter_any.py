# /// script
# requires-python = ">=3.12"
# dependencies = ["numpy", "lxml", "rectpack"]
# [tool.orcaslicer.plugin]
# name = "Orca 3MF Cleaner & Color Splitter"
# description = "100% offline 3MF Sanitizer, Color/Part Splitter & Auto-Nester for OrcaSlicer 2.5+: fast lxml C-parser strips MakerWorld/Bambu printer overrides (fixes G92 E0 & profile bloat), splits multicolor .3MF assemblies by Extruder/Color (20+ colors, 1-nozzle ZIP bundle), separates disconnected .STL/.3MF shells, auto-nests parts on the build plate via rectpack with Z=0 grounding, and audits mesh health."
# author = "sevenlabs3d"
# version = "1.0.0"
# ///
"""
Orca 3MF Cleaner & Color Splitter — v1.0.0 (by sevenlabs3d)

100% Offline 3MF Sanitizer, Color/Extruder Splitter, Disconnected Shell Splitter,
Auto-Nest Plate Engine (rectpack), Fast C-XML Parser (lxml), and Mesh Auditor
for OrcaSlicer 2.5+. Zero network calls, zero audit popups, strictly Low risk.
"""
import base64
import io
import json
import math
import os
import re
import struct
import time
import xml.etree.ElementTree as ET
import zipfile
from typing import Any, Dict, List, Optional, Sequence, Tuple

try:
    import orca
except ImportError:
    orca = None

import numpy as np

try:
    from lxml import etree as _LXML_ET
except ImportError:
    _LXML_ET = None

try:
    from rectpack import newPacker as _new_packer
except ImportError:
    _new_packer = None


def _xml_fromstring(xml_bytes: bytes) -> Any:
    """Parse 3MF XML with lxml C-engine (huge_tree, recover, no_network) or stdlib fallback."""
    if _LXML_ET is not None:
        parser = _LXML_ET.XMLParser(
            huge_tree=True,
            recover=True,
            resolve_entities=False,
            no_network=True,
            remove_comments=True,
        )
        return _LXML_ET.fromstring(xml_bytes, parser=parser)
    return ET.fromstring(xml_bytes)

PLUGIN_VERSION = "1.0.0"
PLUGIN_NAME = "Orca 3MF Cleaner & Color Splitter"
PLUGIN_AUTHOR = "sevenlabs3d"

DEFAULT_PALETTE = [
    "#38BDF8", "#F59E0B", "#EC4899", "#10B981", "#A855F7",
    "#EF4444", "#F97316", "#14B8A6", "#6366F1", "#EAB308",
    "#22D3EE", "#FB7185", "#84CC16", "#8B5CF6", "#06B6D4",
    "#D946EF", "#F43F5E", "#64748B", "#F8FAFC", "#1E293B",
]

NS_CORE = "http://schemas.microsoft.com/3dmanufacturing/core/2015/02"
NS_MAT = "http://schemas.microsoft.com/3dmanufacturing/material/2015/02"
NS_PROD = "http://schemas.microsoft.com/3dmanufacturing/production/2015/06"


# =============================================================================
# 1. Pure-NumPy Geometry Utilities (Transforms, Health Audit, Shell Union-Find)
# =============================================================================
def parse_3mf_transform(t_str: Optional[str]) -> Any:
    """Parse a 3MF 12-float affine transform string into a 4x4 float64 matrix."""
    mat = np.eye(4, dtype=np.float64)
    if not t_str:
        return mat
    vals = [float(x) for x in str(t_str).strip().split()]
    if len(vals) != 12:
        return mat
    # 3MF stores row-major 4x3 (m00 m01 m02 m10 m11 m12 m20 m21 m22 m30 m31 m32)
    # Applied as [x y z 1] * M
    mat[0, 0:3] = vals[0:3]
    mat[1, 0:3] = vals[3:6]
    mat[2, 0:3] = vals[6:9]
    mat[3, 0:3] = vals[9:12]
    return mat


def apply_transform(verts: Any, mat: Any) -> Any:
    if len(verts) == 0:
        return verts
    ones = np.ones((len(verts), 1), dtype=np.float64)
    hom = np.hstack([verts.astype(np.float64), ones])
    out = hom @ mat
    return out[:, :3].astype(np.float32)


def compute_mesh_stats(verts: Any, tris: Any) -> Dict[str, Any]:
    """Compute exact bounding box, volume (cm^3), PLA weight (g), and open edges."""
    if len(verts) == 0 or len(tris) == 0:
        return {"tris": 0, "open_edges": 0, "size_mm": [0.0, 0.0, 0.0], "min_z": 0.0, "volume_cm3": 0.0, "weight_g": 0.0}
    v = np.asarray(verts, dtype=np.float64)
    t = np.asarray(tris, dtype=np.int64)
    mins = v.min(axis=0)
    maxs = v.max(axis=0)
    dims = maxs - mins

    # Signed volume via divergence theorem: sum(v0 . (v1 x v2)) / 6
    v0, v1, v2 = v[t[:, 0]], v[t[:, 1]], v[t[:, 2]]
    vol_mm3 = abs(float(np.sum(np.einsum("ij,ij->i", v0, np.cross(v1, v2)))) / 6.0)
    vol_cm3 = vol_mm3 / 1000.0

    # Open boundary edges (count == 1) using quantized vertex welding
    vq = np.round(v, 4)
    _, inv = np.unique(vq, axis=0, return_inverse=True)
    tw = inv[t]
    edges = np.concatenate([tw[:, [0, 1]], tw[:, [1, 2]], tw[:, [2, 0]]], axis=0)
    lo = np.minimum(edges[:, 0], edges[:, 1])
    hi = np.maximum(edges[:, 0], edges[:, 1])
    keys = (lo << 32) | hi
    _, cnt = np.unique(keys, return_counts=True)
    open_edges = int(np.sum(cnt == 1))

    return {
        "tris": int(len(t)),
        "open_edges": open_edges,
        "size_mm": [round(float(dims[0]), 1), round(float(dims[1]), 1), round(float(dims[2]), 1)],
        "min_z": round(float(mins[2]), 2),
        "volume_cm3": round(vol_cm3, 2),
        "weight_g": round(vol_cm3 * 1.24, 1),  # PLA ~1.24 g/cm^3
    }


def ground_and_center(verts: Any, ground_z: bool = True, center_xy: bool = False) -> Any:
    if len(verts) == 0:
        return verts
    out = np.asarray(verts, dtype=np.float32).copy()
    if ground_z:
        out[:, 2] -= float(out[:, 2].min())
    if center_xy:
        out[:, 0] -= 0.5 * (float(out[:, 0].min()) + float(out[:, 0].max()))
        out[:, 1] -= 0.5 * (float(out[:, 1].min()) + float(out[:, 1].max()))
    return out


def auto_nest_parts(
    parts: Sequence[Dict[str, Any]],
    gap_mm: float = 4.0,
    plate_size_mm: float = 250.0,
    ground_z: bool = True,
    center_xy: bool = True,
) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    """
    2D build-plate auto-nesting powered by rectpack (with shelf fallback).
    Supports 90-degree XY rotation, automatic Z=0 grounding, and plate centering.
    """
    if not parts:
        return [], {"engine": "none", "packed": 0, "plate_mm": [0.0, 0.0], "gap_mm": gap_mm}

    gap = max(0.5, float(gap_mm))
    scale = 10  # 0.1 mm integer packing precision
    items: List[Dict[str, Any]] = []
    max_dim = 0.0
    total_area = 0.0
    for idx, p in enumerate(parts):
        v = np.asarray(p["verts"], dtype=np.float32)
        if len(v) == 0:
            continue
        mnx, mny, mnz = float(v[:, 0].min()), float(v[:, 1].min()), float(v[:, 2].min())
        mxx, mxy = float(v[:, 0].max()), float(v[:, 1].max())
        w = max(0.2, mxx - mnx)
        h = max(0.2, mxy - mny)
        pw = int(math.ceil((w + gap) * scale))
        ph = int(math.ceil((h + gap) * scale))
        max_dim = max(max_dim, w + gap, h + gap)
        total_area += (w + gap) * (h + gap)
        items.append({"idx": idx, "part": p, "mnx": mnx, "mny": mny, "mnz": mnz, "w": w, "h": h, "pw": pw, "ph": ph})

    if not items:
        return list(parts), {"engine": "none", "packed": 0, "plate_mm": [0.0, 0.0], "gap_mm": gap}

    placements: Dict[int, Tuple[float, float, bool]] = {}
    engine = "shelf"

    if _new_packer is not None:
        side_mm = max(float(plate_size_mm), max_dim + 10.0, math.sqrt(total_area) * 1.45 + 20.0)
        bin_side = int(math.ceil(side_mm * scale))
        packer = _new_packer(rotation=True)
        for it in items:
            packer.add_rect(it["pw"], it["ph"], rid=it["idx"])
        packer.add_bin(bin_side, bin_side, count=4)
        packer.pack()
        rects = packer.rect_list()
        if len(rects) == len(items):
            engine = "rectpack"
            item_by_idx = {it["idx"]: it for it in items}
            for b_idx, rx, ry, rw, rh, rid in rects:
                it = item_by_idx[rid]
                rotated = (rw != it["pw"] and rh == it["pw"])
                ox = (b_idx * (side_mm + gap * 2.0)) + (rx / scale)
                oy = ry / scale
                placements[rid] = (ox, oy, rotated)

    if len(placements) != len(items):
        # Deterministic shelf-packing fallback (sorted tallest-first)
        engine = "shelf"
        placements.clear()
        max_row_w = max(float(plate_size_mm), max_dim + 10.0)
        cx = cy = row_h = 0.0
        for it in sorted(items, key=lambda x: -x["h"]):
            if cx > 0.0 and cx + it["w"] + gap > max_row_w:
                cx = 0.0
                cy += row_h + gap
                row_h = 0.0
            placements[it["idx"]] = (cx, cy, False)
            cx += it["w"] + gap
            row_h = max(row_h, it["h"])

    nested_parts: List[Dict[str, Any]] = []
    for it in items:
        p = it["part"]
        v = np.asarray(p["verts"], dtype=np.float32).copy()
        v[:, 0] -= it["mnx"]
        v[:, 1] -= it["mny"]
        if ground_z:
            v[:, 2] -= it["mnz"]
        ox, oy, rotated = placements[it["idx"]]
        if rotated:
            # 90-degree CCW rotation in XY, re-anchored to (0, 0)
            vx_old = v[:, 0].copy()
            vy_old = v[:, 1].copy()
            v[:, 0] = -vy_old
            v[:, 1] = vx_old
            v[:, 0] -= float(v[:, 0].min())
            v[:, 1] -= float(v[:, 1].min())
        v[:, 0] += ox
        v[:, 1] += oy
        new_p = dict(p)
        new_p["verts"] = v
        nested_parts.append(new_p)

    # Global XY centering across the nested build plate
    all_v = [p["verts"] for p in nested_parts if len(p["verts"]) > 0]
    min_x = min(float(v[:, 0].min()) for v in all_v)
    max_x = max(float(v[:, 0].max()) for v in all_v)
    min_y = min(float(v[:, 1].min()) for v in all_v)
    max_y = max(float(v[:, 1].max()) for v in all_v)
    if center_xy:
        dx = -0.5 * (min_x + max_x)
        dy = -0.5 * (min_y + max_y)
        for p in nested_parts:
            p["verts"][:, 0] += dx
            p["verts"][:, 1] += dy

    for p in nested_parts:
        p["stats"] = compute_mesh_stats(p["verts"], p["tris"])

    plate_w = round(max_x - min_x, 1)
    plate_h = round(max_y - min_y, 1)
    return nested_parts, {
        "engine": engine,
        "packed": len(nested_parts),
        "plate_mm": [plate_w, plate_h],
        "gap_mm": round(gap, 1),
    }


def split_disconnected_shells(verts: Any, tris: Any, min_tris: int = 4) -> List[Tuple[Any, Any]]:
    """Fast pure-NumPy Union-Find connected-component shell splitter for .STL & .3MF."""
    if len(verts) == 0 or len(tris) == 0:
        return []
    v = np.asarray(verts, dtype=np.float32)
    t = np.asarray(tris, dtype=np.int32)
    # Weld coincident vertices so STL triangles sharing coordinates connect properly
    vq = np.round(v.astype(np.float64), 4)
    _, inv = np.unique(vq, axis=0, return_inverse=True)
    tw = inv[t]
    n_u = int(inv.max()) + 1
    parent = list(range(n_u))

    def find(x: int) -> int:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for a, b, c in tw.tolist():
        ra, rb, rc = find(a), find(b), find(c)
        if ra != rb:
            parent[rb] = ra
        if ra != rc:
            parent[rc] = ra

    roots = np.array([find(int(a)) for a in tw[:, 0]], dtype=np.int32)
    uniq_roots, counts = np.unique(roots, return_counts=True)
    order = np.argsort(-counts)
    shells: List[Tuple[Any, Any]] = []
    for idx in order:
        if int(counts[idx]) < min_tris:
            continue
        r_id = uniq_roots[idx]
        sub_t = t[roots == r_id]
        u_v, inv_v = np.unique(sub_t, return_inverse=True)
        shells.append((v[u_v].copy(), inv_v.reshape(-1, 3).astype(np.int32)))
    return shells


# =============================================================================
# 2. Universal .3MF (Single & Multi-File Bambu/Orca) + .STL Reader & Exporter
# =============================================================================
def _local_tag(tag: Any) -> str:
    if not isinstance(tag, str):
        return ""
    return tag.rsplit("}", 1)[-1] if "}" in tag else tag


def _norm_hex(col: Optional[str], fallback_idx: int = 0) -> str:
    s = str(col or "").strip().lstrip("#").upper()
    if len(s) >= 6 and all(c in "0123456789ABCDEF" for c in s[:6]):
        return "#" + s[:6]
    return DEFAULT_PALETTE[fallback_idx % len(DEFAULT_PALETTE)]


def parse_stl_bytes(raw: bytes, base_name: str = "STL_Model") -> Dict[str, Any]:
    """Parse binary or ASCII STL into parts (auto-splits disconnected shells)."""
    if len(raw) < 84:
        raise ValueError("Invalid STL file (too short).")
    # Detect binary vs ASCII STL
    n_tris_bin = struct.unpack("<I", raw[80:84])[0]
    expected_bin = 84 + n_tris_bin * 50
    if expected_bin == len(raw) and n_tris_bin > 0:
        rec = np.frombuffer(raw[84:], dtype=[("n", "<f4", 3), ("v0", "<f4", 3), ("v1", "<f4", 3), ("v2", "<f4", 3), ("attr", "<u2")])
        tri_pts = np.stack([rec["v0"], rec["v1"], rec["v2"]], axis=1).reshape(-1, 3)
        verts = tri_pts.astype(np.float32)
        tris = np.arange(len(verts), dtype=np.int32).reshape(-1, 3)
    else:
        # ASCII STL fallback
        txt = raw.decode("utf-8", errors="ignore")
        pts = [tuple(map(float, m)) for m in re.findall(r"vertex\s+([-+0-9.eE]+)\s+([-+0-9.eE]+)\s+([-+0-9.eE]+)", txt)]
        if len(pts) < 3:
            raise ValueError("No triangles found in STL.")
        n3 = (len(pts) // 3) * 3
        verts = np.asarray(pts[:n3], dtype=np.float32)
        tris = np.arange(n3, dtype=np.int32).reshape(-1, 3)

    shells = split_disconnected_shells(verts, tris, min_tris=4)
    if not shells:
        shells = [(verts, tris)]
    parts: List[Dict[str, Any]] = []
    for idx, (sv, st) in enumerate(shells):
        hx = DEFAULT_PALETTE[idx % len(DEFAULT_PALETTE)]
        stats = compute_mesh_stats(sv, st)
        parts.append({
            "id": idx,
            "name": f"{base_name}_Shell_{idx + 1}",
            "extruder": 1,
            "color": hx,
            "verts": sv,
            "tris": st,
            "stats": stats,
            "painted_faces": 0,
        })
    return {
        "source_type": "stl",
        "source_bytes": len(raw),
        "stripped_files": [],
        "stripped_bytes": 0,
        "parts": parts,
    }


def _parse_model_xml(xml_bytes: bytes) -> Tuple[Dict[str, Dict[str, Any]], Dict[str, List[str]], List[Dict[str, Any]]]:
    """Parse a 3MF .model XML returning (objects_by_id, colorgroups_by_id, build_items)."""
    root = _xml_fromstring(xml_bytes)
    colorgroups: Dict[str, List[str]] = {}
    objects: Dict[str, Dict[str, Any]] = {}
    build_items: List[Dict[str, Any]] = []

    for el in root:
        lt = _local_tag(el.tag)
        if lt == "resources":
            for res in el:
                rlt = _local_tag(res.tag)
                if rlt in ("colorgroup", "basematerials"):
                    gid = str(res.attrib.get("id", "1"))
                    cols: List[str] = []
                    for ch in res:
                        cval = ch.attrib.get("color") or ch.attrib.get("displaycolor")
                        if cval:
                            cols.append(_norm_hex(cval, len(cols)))
                    if cols:
                        colorgroups[gid] = cols
                elif rlt == "object":
                    oid = str(res.attrib.get("id", ""))
                    oname = str(res.attrib.get("name") or f"Object_{oid}")
                    opid = res.attrib.get("pid")
                    opidx = res.attrib.get("pindex")
                    obj_rec: Dict[str, Any] = {
                        "id": oid, "name": oname, "pid": opid, "pindex": opidx,
                        "verts": None, "tris": None, "tri_pids": None, "painted_faces": 0, "components": [],
                    }
                    for ch in res:
                        clt = _local_tag(ch.tag)
                        if clt == "mesh":
                            v_list: List[Tuple[float, float, float]] = []
                            t_list: List[Tuple[int, int, int]] = []
                            p_list: List[Tuple[str, int]] = []
                            painted = 0
                            for mch in ch:
                                mlt = _local_tag(mch.tag)
                                if mlt == "vertices":
                                    for ve in mch:
                                        v_list.append((float(ve.attrib["x"]), float(ve.attrib["y"]), float(ve.attrib["z"])))
                                elif mlt == "triangles":
                                    for te in mch:
                                        t_list.append((int(te.attrib["v1"]), int(te.attrib["v2"]), int(te.attrib["v3"])))
                                        tpid = te.attrib.get("pid") or opid or ""
                                        tp1 = int(te.attrib.get("p1", opidx if opidx is not None else 0))
                                        p_list.append((tpid, tp1))
                                        if te.attrib.get("paint_color") or te.attrib.get("mmu_segmentation"):
                                            painted += 1
                            obj_rec["verts"] = np.asarray(v_list, dtype=np.float32) if v_list else np.zeros((0, 3), dtype=np.float32)
                            obj_rec["tris"] = np.asarray(t_list, dtype=np.int32) if t_list else np.zeros((0, 3), dtype=np.int32)
                            obj_rec["tri_pids"] = p_list
                            obj_rec["painted_faces"] = painted
                        elif clt == "components":
                            for comp in ch:
                                if _local_tag(comp.tag) == "component":
                                    cpath = comp.attrib.get(f"{{{NS_PROD}}}path") or comp.attrib.get("path") or ""
                                    obj_rec["components"].append({
                                        "objectid": str(comp.attrib.get("objectid", "")),
                                        "path": cpath.lstrip("/"),
                                        "transform": parse_3mf_transform(comp.attrib.get("transform")),
                                    })
                    objects[oid] = obj_rec
        elif lt == "build":
            for it in el:
                if _local_tag(it.tag) == "item":
                    ipath = it.attrib.get(f"{{{NS_PROD}}}path") or it.attrib.get("path") or ""
                    build_items.append({
                        "objectid": str(it.attrib.get("objectid", "")),
                        "path": ipath.lstrip("/"),
                        "transform": parse_3mf_transform(it.attrib.get("transform")),
                    })
    return objects, colorgroups, build_items


def parse_3mf_bytes(raw: bytes) -> Dict[str, Any]:
    """Parse any .3MF (including Bambu/MakerWorld multi-file 3MFs) and audit bloat/foreign configs."""
    stripped_files: List[str] = []
    stripped_bytes = 0
    model_cache: Dict[str, Tuple[Dict[str, Any], Dict[str, List[str]], List[Dict[str, Any]]]] = {}
    meta_extruders: Dict[str, int] = {}
    meta_names: Dict[str, str] = {}
    project_filaments: List[str] = []

    with zipfile.ZipFile(io.BytesIO(raw), "r") as zf:
        names = zf.namelist()
        root_model_path = "3D/3dmodel.model"
        for nm in names:
            if nm.lower().endswith(".model") and nm.lower().count("/") <= 1:
                root_model_path = nm
                break
        for nm in names:
            low = nm.lower()
            info = zf.getinfo(nm)
            if low.endswith(".model"):
                model_cache[nm.lstrip("/")] = _parse_model_xml(zf.read(nm))
            elif low == "metadata/model_settings.config":
                try:
                    mroot = _xml_fromstring(zf.read(nm))
                    for el in mroot.iter():
                        lt = _local_tag(el.tag)
                        if lt in ("object", "part") and "id" in el.attrib:
                            eid = str(el.attrib["id"])
                            for md in el:
                                if _local_tag(md.tag) == "metadata":
                                    k = md.attrib.get("key", "")
                                    v = md.attrib.get("value", "")
                                    if k == "extruder" and v.isdigit():
                                        meta_extruders[eid] = int(v)
                                    elif k == "name" and v.strip():
                                        meta_names[eid] = v.strip()
                except Exception:
                    pass
            elif low == "metadata/project_settings.config":
                stripped_files.append(nm)
                stripped_bytes += info.file_size
                try:
                    pdata = json.loads(zf.read(nm).decode("utf-8", errors="ignore"))
                    fc = pdata.get("filament_colour")
                    if isinstance(fc, list):
                        project_filaments = [_norm_hex(c, i) for i, c in enumerate(fc)]
                except Exception:
                    pass
            elif low.startswith("metadata/") and low not in ("metadata/model_settings.config",):
                stripped_files.append(nm)
                stripped_bytes += info.file_size
            elif low.startswith("auxiliaries/") or low.endswith(".gcode"):
                stripped_files.append(nm)
                stripped_bytes += info.file_size

    if root_model_path.lstrip("/") not in model_cache:
        raise ValueError("No valid 3D/3dmodel.model found in .3MF archive.")

    root_objs, root_cgs, build_items = model_cache[root_model_path.lstrip("/")]
    parts: List[Dict[str, Any]] = []

    def _collect(mpath: str, oid: str, mat: Any, inherited_ext: Optional[int], depth: int = 0) -> None:
        if depth > 8:
            return
        entry = model_cache.get(mpath)
        if not entry:
            return
        objs, cgs, _ = entry
        obj = objs.get(oid)
        if not obj:
            return
        cur_ext = meta_extruders.get(oid, inherited_ext)
        if obj["components"]:
            for comp in obj["components"]:
                cpath = comp["path"] or mpath
                cmat = comp["transform"] @ mat
                _collect(cpath, comp["objectid"], cmat, cur_ext, depth + 1)
        elif obj["verts"] is not None and len(obj["tris"]) > 0:
            v_tr = apply_transform(obj["verts"], mat)
            t_arr = obj["tris"]
            # Resolve color & extruder
            ext_idx = cur_ext
            hex_col = None
            if obj["tri_pids"]:
                pid0, p1_0 = obj["tri_pids"][0]
                cg = cgs.get(pid0) or root_cgs.get(pid0)
                if cg and 0 <= p1_0 < len(cg):
                    hex_col = cg[p1_0]
                    if ext_idx is None:
                        ext_idx = p1_0 + 1
            if ext_idx is None:
                ext_idx = 1
            if not hex_col:
                if 1 <= ext_idx <= len(project_filaments):
                    hex_col = project_filaments[ext_idx - 1]
                else:
                    hex_col = DEFAULT_PALETTE[(ext_idx - 1) % len(DEFAULT_PALETTE)]
            pname = meta_names.get(oid) or obj["name"] or f"Part_{len(parts) + 1}"
            stats = compute_mesh_stats(v_tr, t_arr)
            parts.append({
                "id": len(parts),
                "name": pname,
                "extruder": int(ext_idx),
                "color": hex_col,
                "verts": v_tr,
                "tris": t_arr,
                "stats": stats,
                "painted_faces": int(obj.get("painted_faces", 0)),
            })

    if build_items:
        for bi in build_items:
            _collect(bi["path"] or root_model_path.lstrip("/"), bi["objectid"], bi["transform"], None, 0)
    else:
        for oid in root_objs:
            _collect(root_model_path.lstrip("/"), oid, np.eye(4, dtype=np.float64), None, 0)

    if not parts:
        raise ValueError("No 3D mesh objects found inside the .3MF archive.")

    return {
        "source_type": "3mf",
        "source_bytes": len(raw),
        "stripped_files": stripped_files,
        "stripped_bytes": stripped_bytes,
        "parts": parts,
    }


def export_clean_3mf_bytes(
    parts: Sequence[Dict[str, Any]],
    title: str = "Clean_Model",
    ground_z: bool = False,
    center_xy: bool = False,
) -> bytes:
    """
    Export a 100% clean, sanitized multicolor .3MF (NO Metadata/project_settings.config!).
    Preserves exact colors (<m:colorgroup>), part names, and extruder assignments.
    """
    palette: List[str] = []
    color_to_idx: Dict[str, int] = {}
    for p in parts:
        hx = _norm_hex(p.get("color"), len(palette))
        if hx not in color_to_idx:
            color_to_idx[hx] = len(palette)
            palette.append(hx)

    c_lines = [f'      <m:color color="{hx}FF" />' for hx in palette]
    obj_blocks: List[str] = []
    meta_parts: List[str] = []

    # Optional global grounding / centering across the exported group
    all_v = [p["verts"] for p in parts if len(p["verts"]) > 0]
    dz = -float(min(float(v[:, 2].min()) for v in all_v)) if (ground_z and all_v) else 0.0
    dx = dy = 0.0
    if center_xy and all_v:
        min_x = min(float(v[:, 0].min()) for v in all_v)
        max_x = max(float(v[:, 0].max()) for v in all_v)
        min_y = min(float(v[:, 1].min()) for v in all_v)
        max_y = max(float(v[:, 1].max()) for v in all_v)
        dx = -0.5 * (min_x + max_x)
        dy = -0.5 * (min_y + max_y)

    for oid, p in enumerate(parts, start=2):
        v = np.asarray(p["verts"], dtype=np.float32)
        t = np.asarray(p["tris"], dtype=np.int32)
        if len(t) == 0:
            continue
        if dx or dy or dz:
            v = v.copy()
            v[:, 0] += dx
            v[:, 1] += dy
            v[:, 2] += dz
        hx = _norm_hex(p.get("color"), 0)
        cidx = color_to_idx[hx]
        ext = int(p.get("extruder", cidx + 1))
        safe_name = re.sub(r'["<>&]', "_", str(p.get("name", f"Part_{oid}")))
        v_l = [f'          <vertex x="{x:.4f}" y="{y:.4f}" z="{z:.4f}" />' for x, y, z in v]
        t_l = [f'          <triangle v1="{int(a)}" v2="{int(b)}" v3="{int(c)}" pid="1" p1="{cidx}" />' for a, b, c in t]
        obj_blocks.append(
            f'    <object id="{oid}" name="{safe_name}" type="model">\n'
            f'      <mesh><vertices>\n' + "\n".join(v_l) + '\n      </vertices><triangles>\n' + "\n".join(t_l) + '\n      </triangles></mesh>\n'
            f'    </object>'
        )
        meta_parts.append(
            f'    <part id="{oid}" subtype="normal_part">\n'
            f'      <metadata key="name" value="{safe_name}"/>\n'
            f'      <metadata key="extruder" value="{ext}"/>\n'
            f'    </part>'
        )

    comp_refs = "\n".join(f'        <component objectid="{oid}" />' for oid in range(2, 2 + len(obj_blocks)))
    safe_title = re.sub(r'["<>&]', "_", title)
    model_xml = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        f'<model unit="millimeter" xml:lang="en-US" xmlns="{NS_CORE}" xmlns:m="{NS_MAT}">\n'
        '  <resources>\n    <m:colorgroup id="1">\n' + "\n".join(c_lines) + '\n    </m:colorgroup>\n'
        + "\n".join(obj_blocks) + f'\n    <object id="1000" name="{safe_title}" type="model"><components>\n{comp_refs}\n    </components></object>\n'
        '  </resources>\n  <build><item objectid="1000" /></build>\n</model>\n'
    )
    ct_xml = '<?xml version="1.0" encoding="UTF-8"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="model" ContentType="application/vnd.ms-package.3dmanufacturing-3dmodel+xml"/><Default Extension="config" ContentType="text/xml"/></Types>'
    rels_xml = '<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Target="/3D/3dmodel.model" Id="rel0" Type="http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel"/></Relationships>'
    ms_xml = f'<?xml version="1.0" encoding="UTF-8"?><config><object id="1000"><metadata key="name" value="{safe_title}"/>\n' + "\n".join(meta_parts) + '\n</object></config>'

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", ct_xml)
        zf.writestr("_rels/.rels", rels_xml)
        zf.writestr("3D/3dmodel.model", model_xml)
        zf.writestr("Metadata/model_settings.config", ms_xml)
    return buf.getvalue()


def export_stl_bytes(parts: Sequence[Dict[str, Any]], ground_z: bool = False, center_xy: bool = False) -> bytes:
    all_v = [p["verts"] for p in parts if len(p["verts"]) > 0]
    if not all_v:
        return b""
    dz = -float(min(float(v[:, 2].min()) for v in all_v)) if ground_z else 0.0
    dx = dy = 0.0
    if center_xy:
        dx = -0.5 * (min(float(v[:, 0].min()) for v in all_v) + max(float(v[:, 0].max()) for v in all_v))
        dy = -0.5 * (min(float(v[:, 1].min()) for v in all_v) + max(float(v[:, 1].max()) for v in all_v))

    merged_v, merged_t = [], []
    off = 0
    for p in parts:
        v = np.asarray(p["verts"], dtype=np.float32)
        t = np.asarray(p["tris"], dtype=np.int32)
        if len(t) == 0:
            continue
        if dx or dy or dz:
            v = v.copy()
            v[:, 0] += dx; v[:, 1] += dy; v[:, 2] += dz
        merged_v.append(v)
        merged_t.append(t + off)
        off += len(v)
    v = np.concatenate(merged_v, axis=0)
    t = np.concatenate(merged_t, axis=0)
    out = io.BytesIO()
    out.write(f"Orca 3MF Cleaner & Color Splitter v{PLUGIN_VERSION}".encode("ascii")[:80].ljust(80, b"\x00"))
    out.write(struct.pack("<I", len(t)))
    v0, v1, v2 = v[t[:, 0]], v[t[:, 1]], v[t[:, 2]]
    n = np.cross(v1 - v0, v2 - v0)
    nl = np.linalg.norm(n, axis=1, keepdims=True)
    n = np.where(nl > 1e-9, n / np.maximum(nl, 1e-9), 0.0)
    rec = np.zeros(len(t), dtype=[("n", "<f4", 3), ("v0", "<f4", 3), ("v1", "<f4", 3), ("v2", "<f4", 3), ("attr", "<u2")])
    rec["n"], rec["v0"], rec["v1"], rec["v2"] = n, v0, v1, v2
    out.write(rec.tobytes())
    return out.getvalue()


def export_color_zip_bundle(parts: Sequence[Dict[str, Any]], fmt: str = "3mf", ground_z: bool = True, center_xy: bool = True) -> bytes:
    """Group parts by (extruder, color) and export 1 clean file per color inside a single .ZIP."""
    groups: Dict[Tuple[int, str], List[Dict[str, Any]]] = {}
    for p in parts:
        key = (int(p.get("extruder", 1)), _norm_hex(p.get("color"), 0))
        groups.setdefault(key, []).append(p)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for (ext, hx), plist in sorted(groups.items()):
            slug = f"Color_{ext}_{hx.lstrip('#')}"
            if fmt == "stl":
                zf.writestr(f"{slug}.stl", export_stl_bytes(plist, ground_z=ground_z, center_xy=center_xy))
            else:
                zf.writestr(f"{slug}.3mf", export_clean_3mf_bytes(plist, title=slug, ground_z=ground_z, center_xy=center_xy))
    return buf.getvalue()


def make_sample_makerworld_3mf() -> bytes:
    """Build a realistic 4-color multi-part .3MF WITH bloated foreign project_settings.config for instant 1-click demo!"""
    def box_mesh(x0: float, y0: float, z0: float, x1: float, y1: float, z1: float) -> Tuple[Any, Any]:
        v = np.array([
            [x0, y0, z0], [x1, y0, z0], [x1, y1, z0], [x0, y1, z0],
            [x0, y0, z1], [x1, y0, z1], [x1, y1, z1], [x0, y1, z1],
        ], dtype=np.float32)
        t = np.array([
            [0, 3, 2], [0, 2, 1], [4, 5, 6], [4, 6, 7],
            [0, 1, 5], [0, 5, 4], [2, 3, 7], [2, 7, 6],
            [3, 0, 4], [3, 4, 7], [1, 2, 6], [1, 6, 5],
        ], dtype=np.int32)
        return v, t

    specs = [
        ("Badge_Base", 1, "#1E293B", box_mesh(-25, -18, 0, 25, 18, 3.0)),
        ("Badge_Frame", 2, "#38BDF8", box_mesh(-24, -17, 3.0, 24, -14, 5.2)),
        ("Badge_Logo_Left", 3, "#F59E0B", box_mesh(-16, -6, 3.0, -2, 8, 5.8)),
        ("Badge_Logo_Right", 4, "#EC4899", box_mesh(2, -6, 3.0, 16, 8, 5.8)),
        ("Badge_Accent_Top", 2, "#38BDF8", box_mesh(-24, 14, 3.0, 24, 17, 5.2)),
    ]
    sample_parts = [{"name": n, "extruder": e, "color": c, "verts": vt[0], "tris": vt[1]} for n, e, c, vt in specs]
    clean = export_clean_3mf_bytes(sample_parts, title="Sample_MakerWorld_Badge")
    # Inject foreign Bambu/MakerWorld project_settings.config & plate_1.json to demonstrate sanitizer!
    buf = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(clean), "r") as zin, zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zout:
        for nm in zin.namelist():
            zout.writestr(nm, zin.read(nm))
        fake_proj = json.dumps({
            "printer_model": "Foreign Printer Profile (Will Be Stripped!)",
            "filament_colour": ["#1E293B", "#38BDF8", "#F59E0B", "#EC4899"],
            "machine_start_gcode": "G92 E0 ; foreign profile bloat " * 40,
        })
        zout.writestr("Metadata/project_settings.config", fake_proj)
        zout.writestr("Metadata/plate_1.json", '{"plate_id": 1, "foreign_slicer_meta": true}')
    return buf.getvalue()


# =============================================================================
# 3. Controller & 7-Language Interactive Studio UI
# =============================================================================
def detect_host_lang() -> str:
    try:
        if orca and hasattr(orca, "host") and hasattr(orca.host, "app_language"):
            lc = str(orca.host.app_language() or "en").lower()
            for c in ("pt", "es", "de", "fr", "zh", "ja"):
                if lc.startswith(c):
                    return c
    except Exception:
        pass
    return "en"


class CleanerSplitterController:
    _dock_handle: Any = None
    _loaded_doc: Optional[Dict[str, Any]] = None
    _loaded_name: str = "model"

    @classmethod
    def render_html(cls) -> str:
        return PANEL_HTML.replace("__INIT_LANG__", detect_host_lang()).replace("__VER__", PLUGIN_VERSION)

    @classmethod
    def open_or_show_dock(cls, cap: Any = None) -> Any:
        if not orca or not hasattr(orca, "host"):
            return None
        ui = getattr(orca.host, "ui", None)
        if not ui or not hasattr(ui, "create_dock_panel"):
            return None
        if cls._dock_handle is not None:
            try:
                cls._dock_handle.show()
                return cls._dock_handle
            except Exception:
                cls._dock_handle = None

        def _on_msg(raw: Any) -> None:
            try:
                d = json.loads(raw) if isinstance(raw, str) else dict(raw or {})
            except Exception:
                return
            post_fn = (lambda m: cls._dock_handle.post(json.dumps(m))) if cls._dock_handle and hasattr(cls._dock_handle, "post") else (lambda _m: None)
            cls.handle_message(d, post_fn)

        def _on_close() -> None:
            cls._dock_handle = None

        cls._dock_handle = ui.create_dock_panel(
            html=cls.render_html(), title=f"🧹 {PLUGIN_NAME}",
            width=450, height=700, on_message=_on_msg, on_close=_on_close, dock="right",
        )
        return cls._dock_handle

    @classmethod
    def close_dock(cls) -> None:
        if cls._dock_handle is not None:
            try:
                cls._dock_handle.close()
            except Exception:
                pass
            cls._dock_handle = None

    @classmethod
    def _build_summary_payload(cls, doc: Dict[str, Any]) -> Dict[str, Any]:
        parts_meta = []
        color_groups: Dict[str, Dict[str, Any]] = {}
        total_painted = 0
        for p in doc["parts"]:
            v = p["verts"]
            bbox2d = [float(v[:, 0].min()), float(v[:, 1].min()), float(v[:, 0].max()), float(v[:, 1].max())] if len(v) else [0, 0, 0, 0]
            parts_meta.append({
                "id": p["id"], "name": p["name"], "extruder": p["extruder"],
                "color": p["color"], "stats": p["stats"], "bbox2d": bbox2d,
                "painted_faces": p.get("painted_faces", 0),
            })
            total_painted += int(p.get("painted_faces", 0))
            ck = f"{p['extruder']}|{p['color']}"
            if ck not in color_groups:
                color_groups[ck] = {"key": ck, "extruder": p["extruder"], "color": p["color"], "count": 0, "tris": 0, "weight_g": 0.0}
            color_groups[ck]["count"] += 1
            color_groups[ck]["tris"] += p["stats"]["tris"]
            color_groups[ck]["weight_g"] = round(color_groups[ck]["weight_g"] + p["stats"]["weight_g"], 1)

        return {
            "type": "loaded", "ok": True, "filename": cls._loaded_name,
            "source_type": doc["source_type"], "source_kb": round(doc["source_bytes"] / 1024.0, 1),
            "stripped_files": doc["stripped_files"], "stripped_kb": round(doc["stripped_bytes"] / 1024.0, 1),
            "total_painted": total_painted,
            "xml_engine": "lxml" if _LXML_ET is not None else "stdlib",
            "parts": parts_meta,
            "colors": sorted(color_groups.values(), key=lambda x: x["extruder"]),
        }

    @classmethod
    def handle_message(cls, data: Dict[str, Any], post_fn: Any) -> Dict[str, Any]:
        act = str(data.get("action", "")).strip()
        try:
            if act == "load_sample":
                raw = make_sample_makerworld_3mf()
                cls._loaded_name = "sample_makerworld_badge"
                cls._loaded_doc = parse_3mf_bytes(raw)
                resp = cls._build_summary_payload(cls._loaded_doc)
                post_fn(resp)
                return resp

            if act == "load_file":
                fname = str(data.get("filename", "model.3mf"))
                raw = base64.b64decode(str(data.get("b64", "")))
                cls._loaded_name = os.path.splitext(os.path.basename(fname))[0] or "model"
                if fname.lower().endswith(".stl"):
                    cls._loaded_doc = parse_stl_bytes(raw, cls._loaded_name)
                else:
                    cls._loaded_doc = parse_3mf_bytes(raw)
                resp = cls._build_summary_payload(cls._loaded_doc)
                post_fn(resp)
                return resp

            if act == "split_shells":
                if not cls._loaded_doc:
                    raise ValueError("Load a .3MF or .STL file first.")
                new_parts: List[Dict[str, Any]] = []
                for p in cls._loaded_doc["parts"]:
                    shells = split_disconnected_shells(p["verts"], p["tris"], min_tris=4)
                    if len(shells) <= 1:
                        p_copy = dict(p)
                        p_copy["id"] = len(new_parts)
                        new_parts.append(p_copy)
                    else:
                        for si, (sv, st) in enumerate(shells):
                            new_parts.append({
                                "id": len(new_parts), "name": f"{p['name']}_Shell_{si + 1}",
                                "extruder": p["extruder"], "color": p["color"],
                                "verts": sv, "tris": st, "stats": compute_mesh_stats(sv, st), "painted_faces": 0,
                            })
                cls._loaded_doc["parts"] = new_parts
                resp = cls._build_summary_payload(cls._loaded_doc)
                post_fn(resp)
                return resp

            if act == "auto_nest":
                if not cls._loaded_doc:
                    raise ValueError("Load a .3MF or .STL file first.")
                gap_mm = float(data.get("gap_mm", 4.0))
                plate_mm = float(data.get("plate_mm", 250.0))
                gz = bool(data.get("ground_z", True))
                nested, nest_info = auto_nest_parts(
                    cls._loaded_doc["parts"],
                    gap_mm=gap_mm,
                    plate_size_mm=plate_mm,
                    ground_z=gz,
                    center_xy=True,
                )
                cls._loaded_doc["parts"] = nested
                resp = cls._build_summary_payload(cls._loaded_doc)
                resp["nest_info"] = nest_info
                post_fn(resp)
                return resp

            if act == "export":
                if not cls._loaded_doc:
                    raise ValueError("Load a .3MF or .STL file first.")
                t0 = time.perf_counter()
                mode = str(data.get("mode", "clean_all"))
                fmt = str(data.get("format", "3mf")).lower()
                gz = bool(data.get("ground_z", True))
                cxy = bool(data.get("center_xy", False))
                all_p = cls._loaded_doc["parts"]

                if mode == "color_zip":
                    raw = export_color_zip_bundle(all_p, fmt=fmt, ground_z=gz, center_xy=True)
                    out_name = f"{cls._loaded_name}_split_by_color.zip"
                    mime = "application/zip"
                    sel = all_p
                elif mode == "single_color":
                    ck = str(data.get("color_key", ""))
                    sel = [p for p in all_p if f"{p['extruder']}|{p['color']}" == ck]
                    if not sel:
                        raise ValueError("No parts found for selected color.")
                    slug = f"{cls._loaded_name}_ext{sel[0]['extruder']}_{sel[0]['color'].lstrip('#')}"
                    raw = export_stl_bytes(sel, ground_z=gz, center_xy=cxy) if fmt == "stl" else export_clean_3mf_bytes(sel, title=slug, ground_z=gz, center_xy=cxy)
                    out_name = f"{slug}.{fmt}"
                    mime = "model/stl" if fmt == "stl" else "model/3mf"
                elif mode == "selected_parts":
                    ids = set(int(x) for x in (data.get("part_ids") or []))
                    sel = [p for p in all_p if p["id"] in ids]
                    if not sel:
                        raise ValueError("Select at least one part to export.")
                    slug = f"{cls._loaded_name}_extracted_{len(sel)}parts"
                    raw = export_stl_bytes(sel, ground_z=gz, center_xy=cxy) if fmt == "stl" else export_clean_3mf_bytes(sel, title=slug, ground_z=gz, center_xy=cxy)
                    out_name = f"{slug}.{fmt}"
                    mime = "model/stl" if fmt == "stl" else "model/3mf"
                else:  # clean_all (Sanitizer!)
                    sel = all_p
                    slug = f"{cls._loaded_name}_clean"
                    raw = export_stl_bytes(sel, ground_z=gz, center_xy=cxy) if fmt == "stl" else export_clean_3mf_bytes(sel, title=slug, ground_z=gz, center_xy=cxy)
                    out_name = f"{slug}.{fmt}"
                    mime = "model/stl" if fmt == "stl" else "model/3mf"

                resp = {
                    "type": "export_ready", "ok": True, "filename": out_name, "mime": mime,
                    "b64": base64.b64encode(raw).decode("ascii"),
                    "size_kb": round(len(raw) / 1024.0, 1),
                    "parts_count": len(sel),
                    "elapsed_ms": round((time.perf_counter() - t0) * 1000.0, 1),
                }
                post_fn(resp)
                return resp
        except Exception as exc:
            err = {"type": "error", "ok": False, "message": str(exc)}
            post_fn(err)
            return err
        return {"ok": False}


PANEL_HTML = r"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><title>Orca 3MF Cleaner &amp; Color Splitter</title>
<style>
:root{--bg:#0b1120;--card:#111a2e;--border:#23314d;--fg:#e2e8f0;--muted:#94a3b8;--accent:#38bdf8;--ok:#10b981;}
*{box-sizing:border-box;font-family:system-ui,-apple-system,Segoe UI,Roboto,sans-serif;}
body{margin:0;padding:10px;background:var(--bg);color:var(--fg);font-size:12px;}
.hdr{display:flex;justify-content:space-between;align-items:center;margin-bottom:8px;}
.hdr h1{margin:0;font-size:13.5px;font-weight:800;}
.badge{font-size:10px;padding:2px 6px;border-radius:99px;background:#083344;color:#22d3ee;border:1px solid #0e7490;font-weight:700;}
.card{background:var(--card);border:1px solid var(--border);border-radius:9px;padding:9px;margin-bottom:8px;}
.drop{border:1.5px dashed #38bdf8;border-radius:8px;padding:11px;text-align:center;cursor:pointer;background:#0f172a;margin-bottom:6px;}
.row{display:grid;grid-template-columns:1fr 1fr;gap:6px;margin-bottom:6px;}
.btn{border:0;border-radius:7px;padding:7px 9px;font-weight:700;font-size:11.5px;cursor:pointer;width:100%;}
.btn-pri{background:linear-gradient(135deg,#06b6d4,#0ea5e9);color:#041c2c;}
.btn-sec{background:#1e293b;color:var(--fg);border:1px solid var(--border);}
.btn-sm{padding:3px 7px;font-size:10.5px;width:auto;}
.chip{display:inline-flex;align-items:center;gap:5px;padding:4px 7px;border-radius:6px;background:#0f172a;border:1px solid var(--border);margin:2px;font-size:11px;cursor:pointer;}
.dot{width:11px;height:11px;border-radius:3px;border:1px solid rgba(255,255,255,0.3);}
.plist{max-height:155px;overflow-y:auto;border:1px solid var(--border);border-radius:6px;padding:4px;background:#0f172a;}
.prow{display:flex;justify-content:space-between;align-items:center;padding:3px 4px;border-bottom:1px solid rgba(255,255,255,0.05);font-size:11px;}
.chk{display:flex;align-items:center;gap:6px;font-size:11px;cursor:pointer;}
.status{padding:7px 9px;border-radius:7px;font-size:11px;margin-top:6px;display:none;}
.status.ok{display:block;background:#052e16;border:1px solid #15803d;color:#bbf7d0;}
.status.err{display:block;background:#450a0a;border:1px solid #b91c1c;color:#fecaca;}
.audit{padding:6px 8px;border-radius:6px;background:#082f49;border:1px solid #0284c7;color:#bae6fd;font-size:10.5px;margin-bottom:6px;display:none;}
.warn{padding:6px 8px;border-radius:6px;background:#451a03;border:1px solid #d97706;color:#fde68a;font-size:10.5px;margin-bottom:6px;display:none;}
</style></head><body>
<div class="hdr">
  <h1>🧹 3MF Cleaner &amp; Color Splitter <span class="badge">v__VER__</span></h1>
  <select id="langSel" style="background:#0f172a;color:#e2e8f0;border:1px solid #23314d;border-radius:6px;padding:3px 6px;font-size:11px;">
    <option value="en">EN</option><option value="pt">PT</option><option value="es">ES</option>
    <option value="de">DE</option><option value="fr">FR</option><option value="zh">中文</option><option value="ja">日本語</option>
  </select>
</div>

<div class="card">
  <div class="drop" id="dropZone">
    <div style="font-weight:700;" data-i18n="drop_t">Drop .3MF or .STL here (or click to browse)</div>
    <div style="font-size:10.5px;color:var(--muted);" data-i18n="drop_s">100% local in OrcaSlicer · Strips MakerWorld/Bambu profile bloat</div>
    <input type="file" id="fileIn" accept=".3mf,.stl" style="display:none;">
  </div>
  <div class="row">
    <button type="button" class="btn btn-sec" id="btnSample" data-i18n="btn_sample">✨ Load Sample 3MF</button>
    <button type="button" class="btn btn-sec" id="btnShells" data-i18n="btn_shells">🧩 Split Disconnected Shells</button>
  </div>
  <div class="row" style="margin-bottom:0;grid-template-columns:2fr 1fr;">
    <button type="button" class="btn btn-sec" id="btnNest" data-i18n="btn_nest">📐 Auto-Nest Plate</button>
    <select id="nestGap" style="background:#0f172a;color:#e2e8f0;border:1px solid #23314d;border-radius:7px;padding:6px 8px;font-size:11px;font-weight:700;">
      <option value="2">Gap 2 mm</option>
      <option value="4" selected>Gap 4 mm</option>
      <option value="6">Gap 6 mm</option>
      <option value="10">Gap 10 mm</option>
    </select>
  </div>
</div>

<div id="auditBox" class="audit"></div>
<div id="paintWarn" class="warn"></div>

<div class="card" id="secPreview" style="display:none;">
  <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:4px;">
    <span style="font-weight:700;font-size:11px;color:#38bdf8;" data-i18n="lbl_map">Plate Color Map &amp; Parts</span>
    <span id="metaLbl" style="font-size:10px;color:#94a3b8;"></span>
  </div>
  <canvas id="plateCv" width="400" height="145" style="width:100%;background:#0f172a;border:1px solid #23314d;border-radius:6px;margin-bottom:6px;"></canvas>
  <div style="font-size:10.5px;color:#94a3b8;margin-bottom:3px;" data-i18n="lbl_cols">Colors / Extruders (click to export 1 color):</div>
  <div id="colorChips" style="margin-bottom:6px;"></div>
  <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:3px;">
    <span style="font-size:10.5px;color:#94a3b8;" data-i18n="lbl_parts">Parts (select to extract):</span>
    <button type="button" class="btn btn-sec btn-sm" id="btnSelAll" data-i18n="btn_all">Toggle All</button>
  </div>
  <div id="partList" class="plist"></div>
</div>

<div class="card">
  <div class="row">
    <label class="chk"><input type="checkbox" id="chkGround" checked> <span data-i18n="lbl_gz">Auto Ground to Z = 0</span></label>
    <label class="chk"><input type="checkbox" id="chkCenter"> <span data-i18n="lbl_cxy">Center XY on Plate</span></label>
  </div>
  <div class="row">
    <button type="button" class="btn btn-pri" id="btnClean3mf" data-i18n="btn_clean">🧹 Export Clean .3MF</button>
    <button type="button" class="btn btn-pri" id="btnColorZip" data-i18n="btn_czip">🎨 Split All Colors (.ZIP)</button>
  </div>
  <div class="row" style="margin-bottom:0;">
    <button type="button" class="btn btn-sec" id="btnSel3mf" data-i18n="btn_sel3mf">⬇️ Selected Parts (.3MF)</button>
    <button type="button" class="btn btn-sec" id="btnSelStl" data-i18n="btn_selstl">⬇️ Selected Parts (.STL)</button>
  </div>
</div>
<div id="statusBox" class="status"></div>

<script>
const I18N = {
  en:{drop_t:"Drop .3MF or .STL here (or click to browse)",drop_s:"100% local in OrcaSlicer · Strips MakerWorld/Bambu profile bloat",btn_sample:"✨ Load Sample 3MF",btn_shells:"🧩 Split Disconnected Shells",btn_nest:"📐 Auto-Nest Plate",lbl_map:"Plate Color Map & Parts",lbl_cols:"Colors / Extruders (click to export 1 color):",lbl_parts:"Parts (select to extract):",btn_all:"Toggle All",lbl_gz:"Auto Ground to Z = 0",lbl_cxy:"Center XY on Plate",btn_clean:"🧹 Export Clean .3MF",btn_czip:"🎨 Split All Colors (.ZIP)",btn_sel3mf:"⬇️ Selected Parts (.3MF)",btn_selstl:"⬇️ Selected Parts (.STL)",warn_paint:"⚠️ This mesh contains brush-painted surface faces (paint_color). Multi-part colors split cleanly, while surface-only paint stays on its solid mesh."},
  pt:{drop_t:"Arraste um .3MF ou .STL aqui (ou clique)",drop_s:"100% local no OrcaSlicer · Remove lixo de perfil do MakerWorld/Bambu",btn_sample:"✨ Carregar Exemplo 3MF",btn_shells:"🧩 Separar Shells Soltos",btn_nest:"📐 Auto-Nest na Mesa",lbl_map:"Mapa de Cores e Peças",lbl_cols:"Cores / Extrusoras (clique para baixar 1 cor):",lbl_parts:"Peças (selecione para extrair):",btn_all:"Marcar Todas",lbl_gz:"Assentar em Z = 0",lbl_cxy:"Centralizar XY",btn_clean:"🧹 Exportar .3MF Limpo",btn_czip:"🎨 Separar Todas as Cores (.ZIP)",btn_sel3mf:"⬇️ Peças Selecionadas (.3MF)",btn_selstl:"⬇️ Peças Selecionadas (.STL)",warn_paint:"⚠️ Esta malha possui faces pintadas com pincel (paint_color). Peças separadas por cor dividem 100%, mas pintura superficial permanece no sólido."},
  es:{drop_t:"Arrastra un .3MF o .STL aquí (o haz clic)",drop_s:"100% local en OrcaSlicer · Limpia perfiles ajenos de MakerWorld/Bambu",btn_sample:"✨ Cargar Ejemplo 3MF",btn_shells:"🧩 Separar Mallas Sueltas",btn_nest:"📐 Auto-Nest en Cama",lbl_map:"Mapa de Colores y Piezas",lbl_cols:"Colores / Extrusores (clic para exportar 1 color):",lbl_parts:"Piezas (selecciona para extraer):",btn_all:"Alternar Todas",lbl_gz:"Asentar en Z = 0",lbl_cxy:"Centrar XY",btn_clean:"🧹 Exportar .3MF Limpio",btn_czip:"🎨 Separar por Color (.ZIP)",btn_sel3mf:"⬇️ Seleccionadas (.3MF)",btn_selstl:"⬇️ Seleccionadas (.STL)",warn_paint:"⚠️ Esta malla tiene caras pintadas con pincel (paint_color). Las piezas por color se separan limpiamente, pero la pintura superficial permanece en su sólido."},
  de:{drop_t:".3MF oder .STL hier ablegen (oder wählen)",drop_s:"100% lokal in OrcaSlicer · Entfernt fremde MakerWorld/Bambu-Profile",btn_sample:"✨ Beispiel-3MF laden",btn_shells:"🧩 Lose Shells trennen",btn_nest:"📐 Auto-Nest Platte",lbl_map:"Farbkarte & Bauteile",lbl_cols:"Farben / Extruder (Klick für 1-Farb-Export):",lbl_parts:"Teile (zum Extrahieren wählen):",btn_all:"Alle umschalten",lbl_gz:"Auf Z = 0 setzen",lbl_cxy:"XY zentrieren",btn_clean:"🧹 Saubere .3MF exportieren",btn_czip:"🎨 Alle Farben trennen (.ZIP)",btn_sel3mf:"⬇️ Auswahl (.3MF)",btn_selstl:"⬇️ Auswahl (.STL)",warn_paint:"⚠️ Dieses Mesh enthält oberflächlich bemalte Dreiecke (paint_color). Mehrteilige Farben werden sauber getrennt; reine Oberflächenfarbe bleibt am Körper."},
  fr:{drop_t:"Déposez un .3MF ou .STL ici (ou cliquez)",drop_s:"100% local dans OrcaSlicer · Nettoie les profils MakerWorld/Bambu",btn_sample:"✨ Exemple 3MF",btn_shells:"🧩 Séparer Coques Libres",btn_nest:"📐 Auto-Nest Plateau",lbl_map:"Carte des Couleurs & Pièces",lbl_cols:"Couleurs / Extrudeurs (clic pour 1 couleur):",lbl_parts:"Pièces (cocher pour extraire):",btn_all:"Tout cocher",lbl_gz:"Poser à Z = 0",lbl_cxy:"Centrer XY",btn_clean:"🧹 Exporter .3MF Propre",btn_czip:"🎨 Séparer Couleurs (.ZIP)",btn_sel3mf:"⬇️ Sélection (.3MF)",btn_selstl:"⬇️ Sélection (.STL)",warn_paint:"⚠️ Ce maillage contient des faces peintes au pinceau (paint_color). Les pièces distinctes se séparent proprement, mais la peinture de surface reste sur le solide."},
  zh:{drop_t:"拖放 .3MF 或 .STL 文件到此处（或点击选择）",drop_s:"OrcaSlicer 100% 本地处理 · 自动清理 MakerWorld/Bambu 冗余配置",btn_sample:"✨ 加载示例 3MF",btn_shells:"🧩 拆分独立外壳",btn_nest:"📐 自动排布热床",lbl_map:"热床颜色分布与零件",lbl_cols:"颜色 / 挤出机（点击导出单色）：",lbl_parts:"零件列表（勾选导出）：",btn_all:"全选切换",lbl_gz:"自动贴底 Z = 0",lbl_cxy:"XY 居中",btn_clean:"🧹 导出纯净 .3MF",btn_czip:"🎨 按颜色全部拆分 (.ZIP)",btn_sel3mf:"⬇️ 导出选中 (.3MF)",btn_selstl:"⬇️ 导出选中 (.STL)",warn_paint:"⚠️ 模型包含笔刷涂色面 (paint_color)。独立分色零件可完美拆分，但仅表面涂色的区域仍保留在原实体上。"},
  ja:{drop_t:".3MF または .STL をドロップ（または選択）",drop_s:"OrcaSlicer内で100%ローカル処理・MakerWorld/Bambu設定を除去",btn_sample:"✨ サンプル3MF読込",btn_shells:"🧩 分離シェルを分割",btn_nest:"📐 プレート自動配置",lbl_map:"カラーマップとパーツ一覧",lbl_cols:"カラー / エクストルーダー（クリックで単色出力）：",lbl_parts:"パーツ一覧（抽出するものを選択）：",btn_all:"全選択切替",lbl_gz:"自動で Z = 0 接地",lbl_cxy:"XY 中央配置",btn_clean:"🧹 クリーン .3MF出力",btn_czip:"🎨 全カラー別出力 (.ZIP)",btn_sel3mf:"⬇️ 選択パーツ (.3MF)",btn_selstl:"⬇️ 選択パーツ (.STL)",warn_paint:"⚠️ ブラシ塗装面(paint_color)を含みます。パーツ単位の色は綺麗に分割されますが、表面のみの塗装は本体メッシュに残ります。"}
};

let loadedState = null;
let selectedIds = new Set();

function sendMsg(o){ if (window.orca && typeof window.orca.postMessage === "function") window.orca.postMessage(JSON.stringify(o)); }
function showStatus(m, err){ const b = document.getElementById("statusBox"); b.className = "status " + (err ? "err" : "ok"); b.textContent = m; }
function applyLang(lc){
  const d = I18N[lc] || I18N.en;
  document.querySelectorAll("[data-i18n]").forEach(el => { const k = el.getAttribute("data-i18n"); if (d[k]) el.textContent = d[k]; });
  if (loadedState && loadedState.total_painted > 0) document.getElementById("paintWarn").textContent = d.warn_paint;
}

function drawPlateMap(parts){
  const cv = document.getElementById("plateCv");
  if (!cv || !cv.getContext || !parts.length) return;
  const ctx = cv.getContext("2d");
  const W = cv.width, H = cv.height;
  ctx.clearRect(0, 0, W, H);
  let mnx = 1e9, mny = 1e9, mxx = -1e9, mxy = -1e9;
  parts.forEach(p => {
    const b = p.bbox2d;
    if (b[0] < mnx) mnx = b[0]; if (b[1] < mny) mny = b[1];
    if (b[2] > mxx) mxx = b[2]; if (b[3] > mxy) mxy = b[3];
  });
  const sx = Math.max(1, mxx - mnx), sy = Math.max(1, mxy - mny);
  const sc = Math.min((W - 24) / sx, (H - 24) / sy);
  const ox = W * 0.5 - (mnx + mxx) * 0.5 * sc, oy = H * 0.5 + (mny + mxy) * 0.5 * sc;
  parts.forEach(p => {
    const b = p.bbox2d;
    const x0 = ox + b[0] * sc, y0 = oy - b[3] * sc;
    const rw = Math.max(4, (b[2] - b[0]) * sc), rh = Math.max(4, (b[3] - b[1]) * sc);
    ctx.fillStyle = p.color;
    ctx.globalAlpha = selectedIds.has(p.id) ? 0.85 : 0.25;
    ctx.fillRect(x0, y0, rw, rh);
    ctx.globalAlpha = 1.0;
    ctx.strokeStyle = selectedIds.has(p.id) ? "#f8fafc" : "#475569";
    ctx.lineWidth = selectedIds.has(p.id) ? 1.5 : 0.8;
    ctx.strokeRect(x0, y0, rw, rh);
  });
}

function renderLoaded(d){
  loadedState = d;
  selectedIds = new Set(d.parts.map(p => p.id));
  document.getElementById("secPreview").style.display = "block";
  const totTris = d.parts.reduce((a, p) => a + p.stats.tris, 0);
  const totG = d.parts.reduce((a, p) => a + p.stats.weight_g, 0);
  document.getElementById("metaLbl").textContent = d.parts.length + " parts · " + d.colors.length + " colors · " + totTris.toLocaleString() + " tris · ~" + totG.toFixed(1) + "g";

  const ab = document.getElementById("auditBox");
  if (d.stripped_files && d.stripped_files.length) {
    ab.textContent = "🧹 Sanitizer ready: will strip " + d.stripped_files.length + " foreign config/bloat file(s) (" + d.stripped_kb + " KB) — zero G92 E0 or printer overrides!";
    ab.style.display = "block";
  } else {
    ab.textContent = "✅ Clean source (" + d.source_type.toUpperCase() + ", " + d.source_kb + " KB) · Ready to split by color or part.";
    ab.style.display = "block";
  }
  const pw = document.getElementById("paintWarn");
  if (d.total_painted > 0) {
    const ld = I18N[document.getElementById("langSel").value] || I18N.en;
    pw.textContent = ld.warn_paint;
    pw.style.display = "block";
  } else pw.style.display = "none";

  const cc = document.getElementById("colorChips");
  cc.innerHTML = "";
  d.colors.forEach(c => {
    const chip = document.createElement("span");
    chip.className = "chip";
    chip.innerHTML = '<span class="dot" style="background:' + c.color + '"></span>E' + c.extruder + ' · ' + c.count + '× (~' + c.weight_g + 'g) ⬇️';
    chip.onclick = () => doExport("single_color", "3mf", c.key);
    cc.appendChild(chip);
  });

  const pl = document.getElementById("partList");
  pl.innerHTML = "";
  d.parts.forEach(p => {
    const row = document.createElement("div");
    row.className = "prow";
    const left = document.createElement("label");
    left.className = "chk";
    const cb = document.createElement("input");
    cb.type = "checkbox"; cb.checked = true;
    cb.onchange = () => { if (cb.checked) selectedIds.add(p.id); else selectedIds.delete(p.id); drawPlateMap(d.parts); };
    const dot = document.createElement("span");
    dot.className = "dot"; dot.style.background = p.color;
    const nm = document.createElement("span");
    nm.textContent = p.name;
    left.appendChild(cb); left.appendChild(dot); left.appendChild(nm);
    const right = document.createElement("span");
    right.style.color = "#94a3b8";
    right.textContent = p.stats.size_mm.join("×") + "mm · " + p.stats.open_edges + " oe";
    row.appendChild(left); row.appendChild(right);
    pl.appendChild(row);
  });
  drawPlateMap(d.parts);
}

function doExport(mode, fmt, colorKey){
  if (!loadedState) { showStatus("⚠️ Load a .3MF or .STL file first.", true); return; }
  showStatus("⏳ Building clean " + fmt.toUpperCase() + "...", false);
  sendMsg({
    action: "export", mode: mode, format: fmt, color_key: colorKey || "",
    part_ids: Array.from(selectedIds),
    ground_z: document.getElementById("chkGround").checked,
    center_xy: document.getElementById("chkCenter").checked,
  });
}

function onHostMessage(raw){
  let d = raw; if (typeof raw === "string") { try { d = JSON.parse(raw); } catch(e){ return; } }
  if (!d) return;
  if (d.type === "loaded" && d.ok) {
    renderLoaded(d);
    if (d.nest_info) {
      const ni = d.nest_info;
      showStatus("📐 Auto-nested " + ni.packed + " parts (" + ni.engine + " · " + ni.plate_mm[0] + "×" + ni.plate_mm[1] + " mm · gap " + ni.gap_mm + " mm).", false);
    } else {
      showStatus("✅ Loaded " + d.filename + " (" + d.parts.length + " parts · " + d.colors.length + " colors · " + (d.xml_engine || "xml") + ").", false);
    }
  }
  else if (d.type === "export_ready" && d.ok) {
    const bin = atob(d.b64); const bytes = new Uint8Array(bin.length);
    for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
    const url = URL.createObjectURL(new Blob([bytes], {type: d.mime}));
    const a = document.createElement("a"); a.href = url; a.download = d.filename;
    document.body.appendChild(a); a.click(); document.body.removeChild(a);
    setTimeout(() => URL.revokeObjectURL(url), 4000);
    showStatus("✅ Exported " + d.filename + " (" + d.size_kb + " KB · " + d.parts_count + " parts · " + d.elapsed_ms + " ms)", false);
  } else if (d.type === "error") showStatus("⚠️ " + d.message, true);
}
if (window.orca && typeof window.orca.onMessage === "function") window.orca.onMessage(onHostMessage);
window.__orca_on_message = onHostMessage;

const dz = document.getElementById("dropZone"), fi = document.getElementById("fileIn");
dz.onclick = () => fi.click();
fi.onchange = () => {
  const f = fi.files && fi.files[0]; if (!f) return;
  const rd = new FileReader();
  rd.onload = ev => {
    const bytes = new Uint8Array(ev.target.result);
    let bin = ""; for (let i = 0; i < bytes.length; i += 0x8000) bin += String.fromCharCode.apply(null, bytes.subarray(i, i + 0x8000));
    sendMsg({action: "load_file", filename: f.name, b64: btoa(bin)});
  };
  rd.readAsArrayBuffer(f);
};
document.getElementById("btnSample").onclick = () => sendMsg({action: "load_sample"});
document.getElementById("btnShells").onclick = () => sendMsg({action: "split_shells"});
document.getElementById("btnNest").onclick = () => sendMsg({
  action: "auto_nest",
  gap_mm: parseFloat(document.getElementById("nestGap").value || "4"),
  ground_z: document.getElementById("chkGround").checked
});
document.getElementById("btnClean3mf").onclick = () => doExport("clean_all", "3mf");
document.getElementById("btnColorZip").onclick = () => doExport("color_zip", "3mf");
document.getElementById("btnSel3mf").onclick = () => doExport("selected_parts", "3mf");
document.getElementById("btnSelStl").onclick = () => doExport("selected_parts", "stl");
document.getElementById("btnSelAll").onclick = () => {
  if (!loadedState) return;
  const allOn = selectedIds.size === loadedState.parts.length;
  selectedIds = allOn ? new Set() : new Set(loadedState.parts.map(p => p.id));
  document.querySelectorAll("#partList input[type=checkbox]").forEach(cb => cb.checked = !allOn);
  drawPlateMap(loadedState.parts);
};

const ls = document.getElementById("langSel");
ls.value = "__INIT_LANG__"; applyLang(ls.value);
ls.onchange = () => applyLang(ls.value);
</script></body></html>
"""

_ScriptBase = getattr(getattr(orca, "script", None), "ScriptPluginCapabilityBase", object) if orca else object
_PagesBase = getattr(getattr(orca, "pages", None), "PagesPluginCapabilityBase", object) if orca else object
_PluginBase = getattr(orca, "base", object) if orca else object


class Orca3MFCleanerPageCapability(_PagesBase):
    def get_name(self) -> str: return f"🧹 {PLUGIN_NAME}"
    def get_ui(self) -> str: return CleanerSplitterController.render_html()
    def get_html(self) -> str: return CleanerSplitterController.render_html()
    def on_message(self, raw: Any) -> None:
        d = json.loads(raw) if isinstance(raw, str) else dict(raw or {})
        post_fn = (lambda m: self.post_message(json.dumps(m))) if hasattr(self, "post_message") else (lambda _m: None)
        CleanerSplitterController.handle_message(d, post_fn)


class Orca3MFCleanerScriptCapability(_ScriptBase):
    def get_name(self) -> str: return f"🧹 {PLUGIN_NAME}"
    def on_unload(self) -> None: CleanerSplitterController.close_dock()
    def execute(self) -> Any:
        if not orca:
            _run_self_test()
            return None
        CleanerSplitterController.open_or_show_dock(self)
        return orca.ExecutionResult.success("Orca 3MF Cleaner & Color Splitter ready.")


if orca and hasattr(orca, "plugin"):
    @orca.plugin
    class Orca3MFCleanerSplitterPlugin(_PluginBase):
        def register_capabilities(self) -> None:
            orca.register_capability(Orca3MFCleanerScriptCapability)
            orca.register_capability(Orca3MFCleanerPageCapability)


def _run_self_test() -> None:
    t0 = time.perf_counter()
    print(f"=== Validation: {PLUGIN_NAME} v{PLUGIN_VERSION} (by {PLUGIN_AUTHOR}) ===")
    # 1. Parse MakerWorld-style dirty 4-color 3MF & verify sanitizer detection
    dirty_3mf = make_sample_makerworld_3mf()
    doc = parse_3mf_bytes(dirty_3mf)
    assert len(doc["parts"]) == 5 and len(doc["stripped_files"]) == 2
    assert sum(p["stats"]["open_edges"] for p in doc["parts"]) == 0
    print(f"  [PASS] 1. Parse Dirty 4-Color 3MF: {len(doc['parts'])} parts | {len(doc['stripped_files'])} foreign configs flagged | 0 open edges")

    # 2. Export sanitized clean .3MF (verify NO project_settings.config!)
    clean_3mf = export_clean_3mf_bytes(doc["parts"], title="Clean_Badge", ground_z=True)
    with zipfile.ZipFile(io.BytesIO(clean_3mf), "r") as zf:
        assert "Metadata/project_settings.config" not in zf.namelist()
        assert "Metadata/plate_1.json" not in zf.namelist()
        assert "3D/3dmodel.model" in zf.namelist() and "Metadata/model_settings.config" in zf.namelist()
    print(f"  [PASS] 2. Sanitized Clean .3MF: {len(clean_3mf):,} B | 0 foreign configs")

    # 3. Split by Color / Extruder ZIP bundle (4 color files)
    czip = export_color_zip_bundle(doc["parts"], fmt="3mf", ground_z=True, center_xy=True)
    with zipfile.ZipFile(io.BytesIO(czip), "r") as zf:
        assert len(zf.namelist()) == 4, f"Expected 4 color files, got {zf.namelist()}"
    print(f"  [PASS] 3. Split All Colors (.ZIP): {len(zf.namelist())} clean color 3MFs ({len(czip):,} B)")

    # 4. Binary STL export + Disconnected Shell Splitter + Z=0 Grounding
    stl_raw = export_stl_bytes(doc["parts"], ground_z=False)
    stl_doc = parse_stl_bytes(stl_raw, "Badge")
    assert len(stl_doc["parts"]) == 5
    assert sum(p["stats"]["open_edges"] for p in stl_doc["parts"]) == 0
    print(f"  [PASS] 4. Binary STL Disconnected Shell Splitter: {len(stl_doc['parts'])} shells | 0 open edges")

    # 5. Controller round-trip check
    h = CleanerSplitterController.render_html()
    assert "__VER__" not in h and "__INIT_LANG__" not in h
    print(f"  [PASS] 5. Controller HTML & XML Engine: {'lxml' if _LXML_ET is not None else 'stdlib'}")

    # 6. Auto-Nest Plate (rectpack / shelf) non-overlap + Z=0 grounding
    nested_parts, nest_info = auto_nest_parts(doc["parts"], gap_mm=4.0, plate_size_mm=250.0, ground_z=True, center_xy=True)
    assert len(nested_parts) == 5
    bboxes = []
    for np_part in nested_parts:
        v = np_part["verts"]
        assert abs(float(v[:, 2].min())) < 1e-3, f"Part not grounded: min_z={v[:, 2].min()}"
        assert np_part["stats"]["open_edges"] == 0
        bboxes.append((float(v[:, 0].min()), float(v[:, 1].min()), float(v[:, 0].max()), float(v[:, 1].max())))
    for i in range(len(bboxes)):
        for j in range(i + 1, len(bboxes)):
            ax0, ay0, ax1, ay1 = bboxes[i]
            bx0, by0, bx1, by1 = bboxes[j]
            overlap = (ax0 < bx1 - 0.1) and (ax1 > bx0 + 0.1) and (ay0 < by1 - 0.1) and (ay1 > by0 + 0.1)
            assert not overlap, f"Parts {i} and {j} overlap after nesting: {bboxes[i]} vs {bboxes[j]}"
    print(f"  [PASS] 6. Auto-Nest Plate ({nest_info['engine']}): {nest_info['packed']} parts | {nest_info['plate_mm'][0]}x{nest_info['plate_mm'][1]} mm | 0 overlaps | Z=0")
    print(f"ALL 6 SELF-TESTS PASSED in {(time.perf_counter() - t0) * 1000:.1f} ms!")


if __name__ == "__main__":
    _run_self_test()