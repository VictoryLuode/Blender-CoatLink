"""Stand-in host: only tagged leaf volumes can be replaced; failures keep old geometry."""
import importlib.util
import pathlib
import tempfile
import types

path = pathlib.Path(__file__).resolve().parents[2] / 'coatlink' / 'after_import.py'
spec = importlib.util.spec_from_file_location('replace_helper', path)
helper = importlib.util.module_from_spec(spec)
spec.loader.exec_module(helper)

class Node:
    def __init__(self, name, parent=None, faces=12):
        self.label, self.up, self.faces = name, parent, faces
        self.children, self.links = [], []
        self.hidden, self.deleted = False, False
        if parent:
            parent.children.append(self)
    def name(self): return self.label
    def rename(self, name): self.label = name; return self
    def parent(self): return self.up
    def childCount(self): return len(self.children)
    def child(self, i): return self.children[i]
    def Volume(self): return types.SimpleNamespace(getPolycount=lambda: self.faces)
    def linkedObjectCount(self): return len(self.links)
    def getLinkedPath(self, i): return self.links[i]
    def addLinkedPath(self, path): self.links.append(path)
    def visible(self): return not self.hidden
    def setVisibility(self, visible): self.hidden = not visible
    def moveTo(self, parent, index):
        self.up.children.remove(self)
        self.up = parent
        parent.children.insert(len(parent.children) if index < 0 else index, self)
    def remove(self):
        self.up.children.remove(self)
        self.deleted = True

with tempfile.TemporaryDirectory() as tmp:
    model = pathlib.Path(tmp) / 'bridge.obj'
    model.write_text('o Hull\nv 0 0 0\nv 1 0 0\nv 0 1 0\nf 1 2 3\n')
    root = Node('Root')
    foreign = Node('Hull', root)
    old = Node('Hull', root)
    helper.register_node(old, 'Hull')
    new = Node('bridge', root)
    coat = types.SimpleNamespace(Scene=types.SimpleNamespace(sculptRoot=lambda: root))
    notes = helper.finish_nodes(coat, [new], str(model), replace=True)
    assert old.deleted and not foreign.deleted and new.name() == 'Hull', notes
    assert helper.registered_alias(new) == 'Hull'
    off = Node('bridge', root)
    helper.finish_nodes(coat, [off], str(model), replace=False)
    assert not new.deleted and off.name() != new.name()
    assert helper.registered_alias(off) == 'Hull'
    ambiguous = Node('bridge', root)
    helper.finish_nodes(coat, [ambiguous], str(model), replace=True)
    assert not new.deleted and not off.deleted
    empty = Node('bridge', root, faces=0)
    helper.finish_nodes(coat, [empty], str(model), replace=True)
    assert not new.deleted and not off.deleted and not helper.registered_alias(empty)
    # An old branch with children must not be destroyed to replace one leaf.
    branch = Node('Part', root)
    helper.register_node(branch, 'Part')
    child = Node('UserChild', branch)
    leaf = Node('Part', root)
    part_model = pathlib.Path(tmp) / 'part.obj'
    part_model.write_text(model.read_text().replace('o Hull', 'o Part'))
    helper.finish_nodes(coat, [leaf], str(part_model), replace=True)
    assert not branch.deleted and child.parent() is branch
    # Identity is in the scene element, not a disk list of names.
    foreign.links = ['C:/some/other/file.obj']
    assert helper.registered_alias(foreign) == ''
    assert any('ambiguous' in n for n in helper.finish_nodes(coat, [Node('Hull', root)], str(model), replace=True))
    # The actual manual receiver loads the queued helper, not a separate copy.
    import sys
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
    from fake_coat import build_environment
    build_environment(tmp)
    lib_spec = importlib.util.spec_from_file_location('replace_lib', path.parents[1] / 'coat_side' / 'CoatLinkLib.py')
    lib = importlib.util.module_from_spec(lib_spec)
    lib_spec.loader.exec_module(lib)
    lib.coat = coat
    (pathlib.Path(tmp) / 'CoatLink_AfterImport.py').write_text(path.read_text(encoding='utf-8'), encoding='utf-8')
    panel = lib.CoatLinkPanel()
    assert panel.ReplaceInPlace is False
    assert 'ReplaceInPlace' in panel.ui()
    panel.ReplaceInPlace = True
    panel.process()
    assert lib.load_state()['replace_linked'] is True
    assert lib.CoatLinkPanel().ReplaceInPlace is True
    solo_root = Node('Root')
    coat.Scene.sculptRoot = lambda: solo_root
    tagged = Node('Hull', solo_root)
    helper.register_node(tagged, 'Hull')
    arrived = Node('bridge', solo_root)
    moved, notes = lib.finish_linked_import(tmp, arrived, str(model), replace=True,
                                          previous=[solo_root, tagged])
    assert tagged.deleted and arrived.name() == 'Hull', notes
    # Failure staging a replacement never deletes the old node.
    safe_root = Node('Root')
    coat.Scene.sculptRoot = lambda: safe_root
    safe_old = Node('Hull', safe_root)
    helper.register_node(safe_old, 'Hull')
    bad = Node('bridge', safe_root)
    bad.rename = lambda _name: (_ for _ in ()).throw(RuntimeError('rename failed'))
    helper.finish_nodes(coat, [bad], str(model), replace=True)
    assert not safe_old.deleted and safe_old.name() == 'Hull'
    multi_model = pathlib.Path(tmp) / 'multi.obj'
    multi_model.write_text('o Hull\no Turret\n')
    multi_root = Node('Root')
    coat.Scene.sculptRoot = lambda: multi_root
    hull = Node('Hull', multi_root)
    turret = Node('Turret', multi_root)
    stranger = Node('Stranger', multi_root)
    helper.register_node(hull, 'Hull')
    helper.register_node(turret, 'Turret')
    new_hull = Node('Hull.001', multi_root)
    new_turret = Node('Turret_copy000', multi_root)
    notes = helper.finish_nodes(coat, [new_hull, new_turret], str(multi_model), replace=True)
    assert hull.deleted and turret.deleted and not stranger.deleted, notes
    assert new_hull.name() == 'Hull' and new_turret.name() == 'Turret'
    # A returned leaf under an existing user branch is not a license to flatten it.
    user_root = Node('Root')
    coat.Scene.sculptRoot = lambda: user_root
    user_parent = Node('UserBranch', user_root)
    user_child = Node('UserChild', user_parent)
    previous = [user_root, user_parent, user_child]
    fresh = Node('bridge', user_parent)
    moved, notes = lib.finish_linked_import(tmp, fresh, str(model), previous=previous)
    assert not user_parent.deleted and user_child.parent() is user_parent and moved == [], notes
    assert lib.finish_linked_import(tmp, user_child, str(model), replace=True,
                                   previous=previous)[0] == []
    assert not user_child.deleted
print('LINKED REPLACEMENT REGRESSION PASSED')
