# SPDX-License-Identifier: GPL-3.0-or-later
"""Large grouped exports must not bypass face checks or load OBJ text all at once."""
from collections import Counter
from pathlib import Path
import sys
import tempfile
import tracemalloc
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import CoatLinkScopedExport as scoped


class Mesh:
    def facesCount(self):
        return 3_000_000

    def getFaceObject(self, i):
        raise AssertionError("unbounded per-face host calls")


class Model:
    def __init__(self, mesh):
        self.mesh = mesh

    def facesCount(self):
        return self.mesh.facesCount()

    def getObjectsCount(self):
        return len(names)

    def getObjectName(self, i):
        return names[i]

    def getObjectFaces(self, i):
        return range([0, 2_000_000, 1_000_000][i])


names = ["Wrapper", "bridge", "Wing"]
mesh = Mesh()
host = SimpleNamespace(Model=Model)
expected = Counter(bridge=2_000_000, Wing=1_000_000)
scoped._verify_groups(host, mesh, names, expected, mesh.facesCount())
for coat, counts in ((host, Counter(bridge=1_999_999, Wing=1_000_001)),
                     (SimpleNamespace(), expected)):
    try:
        scoped._verify_groups(coat, mesh, names, counts, mesh.facesCount())
    except RuntimeError as exc:
        assert "ownership" in str(exc)
    else:
        raise AssertionError("wrong or unverifiable ownership was accepted")
print("PASS new large groups validated without per-face host calls")

with tempfile.TemporaryDirectory() as tmp:
    path = Path(tmp) / "mesh.obj"
    body = b"f 1 2 3\n" * 1000
    with path.open("wb") as handle:
        handle.write(b"\xef\xbb\xbf  g\tbridge\nv 0 0 0\nv 0 1 0\nv 1 0 0\n")
        for _ in range(500):
            handle.write(body)
    tracemalloc.start()
    counts, total = scoped.inspect_obj(path)
    _, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    assert counts == Counter(bridge=500_000) and total == 500_000
    assert peak < path.stat().st_size, peak
    print("STATS inspect_obj on 500000 faces, peak Python allocations %d bytes" % peak)
print("LARGE GROUP AND STREAMING TESTS PASSED")
