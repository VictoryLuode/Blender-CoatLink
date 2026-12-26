# SPDX-License-Identifier: GPL-3.0-or-later
"""Extract the selected Sculpt Tree subtrees, keeping every face-bearing group."""

from collections import Counter
import os
import tempfile

BULK_THRESHOLD = 100_000
FACE_SCAN_BUDGET = 2_000_000


def selected_nodes(coat):
    try:
        found = coat.Scene.sculptRoot().collectSelected()
    except Exception:
        return []
    return [element for element in (found or []) if element is not None]


def _lines(path):
    """Decode at most one line at a time, including native Windows OBJ exports."""
    with open(path, "rb") as stream:
        head = stream.read(64)
    if head.startswith((b"\xff\xfe", b"\xfe\xff")):
        encoding = "utf-16"
    elif b"\x00" in head:
        encoding = "utf-16-le" if head[1:2] == b"\x00" else "utf-16-be"
    else:
        encoding = "utf-8-sig"
    with open(path, encoding=encoding, errors="surrogateescape") as stream:
        for line in stream:
            if not line.isascii() and any(0xdc80 <= ord(c) <= 0xdcff for c in line):
                raw = line.encode("utf-8", "surrogateescape")
                for codec in ("mbcs", "cp1252", "latin-1"):
                    try:
                        line = raw.decode(codec)
                        break
                    except (LookupError, UnicodeError):
                        continue
            yield line.lstrip(" \t")


def inspect_obj(path):
    """A successful exporter call alone does not prove that it wrote geometry."""
    vertices, faces = 0, 0
    groups = Counter()
    label = None
    for line in _lines(path):
        if line.startswith(("v ", "v\t")):
            vertices += 1
        elif line.startswith(("f ", "f\t")):
            faces += 1
            groups[label] += 1
        elif line.startswith(("o ", "g ", "o\t", "g\t")):
            label = line[2:].strip() or None
    if vertices < 3 or not faces:
        raise RuntimeError("Exported OBJ contains no geometry")
    return groups, faces


def _bulk_counts(coat, mesh, faces):
    """Read one group's indices at a time from a temporary copy of the extracted mesh."""
    try:
        model = coat.Model(mesh)
        if model.facesCount() != faces:
            return None
        counts = Counter()
        for index in range(model.getObjectsCount()):
            owned = len(model.getObjectFaces(index))
            if owned:
                counts[model.getObjectName(index)] += owned
        return counts if sum(counts.values()) == faces else None
    except (AttributeError, TypeError, RuntimeError, NotImplementedError):
        return None


def _verify_groups(coat, mesh, names, groups, faces):
    if None in groups:
        raise RuntimeError("Geometry outside its object groups")
    if not groups or not set(groups).issubset(names):
        raise RuntimeError("OBJ lost or changed object groups, export cancelled")
    if faces != mesh.facesCount():
        raise RuntimeError("OBJ face count differs from the extracted mesh")
    if len(groups) == len(names) == 1:
        return
    counts = _bulk_counts(coat, mesh, faces) if faces > BULK_THRESHOLD else None
    if counts is None:
        if faces > FACE_SCAN_BUDGET:
            raise RuntimeError("Cannot confirm face ownership for this mesh. Export nodes separately.")
        counts = Counter()
        try:
            for face in range(faces):
                index = mesh.getFaceObject(face)
                if not 0 <= index < len(names):
                    raise RuntimeError("Face outside object list")
                label = names[index]
                counts[label] += 1
                if counts[label] > groups.get(label, 0):
                    raise RuntimeError("OBJ lost object groups or changed face ownership")
        except (AttributeError, NotImplementedError):
            raise RuntimeError("Cannot confirm which objects owned the exported faces")
    if counts != groups:
        raise RuntimeError("OBJ lost object groups or changed face ownership")


def _publish(path, temporary, groups):
    # A private staging directory owns the OBJ and any side files made by Mesh.Write.
    # Carry only numeric MTL fields. Texture paths must never outlive that directory.
    stem = os.path.splitext(path)[0]
    mtl = os.path.splitext(temporary)[0] + ".mtl"
    output = os.path.join(os.path.dirname(temporary), "ready.obj")
    has_mtl = os.path.isfile(mtl) and not os.path.islink(mtl)
    with open(output, "w", encoding="utf-8", newline="\n") as stream:
        group = None
        for line in _lines(temporary):
            if line.startswith(("o ", "g ", "o\t", "g\t")):
                group = line[2:].strip()
                if group not in groups:
                    continue
                line = line[0] + " " + group + "\n"
            elif line.startswith(("mtllib ", "mtllib\t")):
                if not has_mtl:
                    continue
                line = "mtllib " + os.path.basename(stem) + ".mtl\n"
            elif line.startswith(("usemtl ", "usemtl\t")) and group not in groups:
                continue
            stream.write(line)
    if has_mtl:
        clean = os.path.join(os.path.dirname(temporary), "ready.mtl")
        with open(clean, "w", encoding="utf-8", newline="\n") as stream:
            for line in _lines(mtl):
                if line.startswith(("newmtl ", "Kd ", "Ka ", "Ks ", "Ns ", "Pr ", "Pm ", "d ")):
                    stream.write(line)
        os.replace(clean, stem + ".mtl")
    os.replace(output, path)


def export_subtree(coat, path, reduction=0, wrap_name=""):
    chosen = selected_nodes(coat)
    element = chosen[0] if chosen else coat.Scene.current()
    if element is None:
        raise RuntimeError("Select a sculpt Tree node first")
    volume = element.Volume()
    mesh = coat.Mesh()
    percent = max(0.0, min(99.0, float(reduction)))
    if percent:
        mesh.fromReducedVolume(volume, percent, True, len(chosen) > 1)
    else:
        mesh.fromVolume(volume, True, len(chosen) > 1)
    if not mesh.valid() or mesh.facesCount() <= 0:
        raise RuntimeError("Selected Tree subtree contains no exportable sculpt mesh")
    names = [mesh.getObjectName(i) for i in range(mesh.getObjectsCount())]
    if not names or not all(names) or len(set(names)) != len(names):
        raise RuntimeError("Missing or ambiguous object groups, export cancelled")
    with tempfile.TemporaryDirectory(dir=os.path.dirname(path), prefix=".coatlink-mesh-") as tmp:
        temporary = os.path.join(tmp, "mesh.obj")
        if not mesh.Write(temporary) or not os.path.isfile(temporary):
            raise RuntimeError("Selected-subtree OBJ export failed")
        groups, faces = inspect_obj(temporary)
        _verify_groups(coat, mesh, names, groups, faces)
        _publish(path, temporary, groups)
    return list(groups), faces, len(chosen)
