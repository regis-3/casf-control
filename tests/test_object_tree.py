import unittest

from casf_control.object_tree import ObjectDescriptor, ObjectReference, ObjectTree, StaticObjectProvider


class Provider:
    def __init__(self, prefix):
        self.prefix = prefix

    def describe(self, reference):
        if reference.path == self.prefix:
            return ObjectDescriptor(ObjectReference(self.prefix), "provider", frozenset({"browse"}))
        if reference.path == f"{self.prefix}.value":
            return ObjectDescriptor(ObjectReference(reference.path), "scalar", frozenset({"read", "subscribe"}))
        return None

    def list_children(self, reference):
        if reference.path == self.prefix:
            return (self.describe(ObjectReference(f"{self.prefix}.value")),)
        return ()


class ObjectTreeTests(unittest.TestCase):
    def test_mounts_and_routes_by_longest_prefix(self):
        tree = ObjectTree()
        tree.mount("hardware", Provider("hardware"))
        tree.mount("hardware.device", Provider("hardware.device"))
        descriptor = tree.describe(ObjectReference("hardware.device.value"))
        self.assertEqual(descriptor.kind, "scalar")
        self.assertTrue(descriptor.supports("subscribe"))

    def test_unowned_reference_is_empty(self):
        tree = ObjectTree()
        self.assertIsNone(tree.describe(ObjectReference("missing.value")))
        self.assertEqual(tree.list_children(ObjectReference("missing")), ())

    def test_rejects_duplicate_mount(self):
        tree = ObjectTree()
        tree.mount("hardware", Provider("hardware"))
        with self.assertRaises(ValueError):
            tree.mount("hardware", Provider("hardware"))

    def test_static_provider_registers_and_lists_direct_children(self):
        provider = StaticObjectProvider([
            ObjectDescriptor(ObjectReference("hardware"), "device"),
            ObjectDescriptor(ObjectReference("hardware.sensor"), "sensor"),
            ObjectDescriptor(ObjectReference("hardware.sensor.value"), "scalar"),
            ObjectDescriptor(ObjectReference("hardware.status"), "scalar"),
        ])
        tree = ObjectTree()
        tree.mount("hardware", provider)
        children = tree.list_children(ObjectReference("hardware"))
        self.assertEqual([item.reference.path for item in children], [
            "hardware.sensor", "hardware.status",
        ])
        self.assertEqual(tree.describe(ObjectReference("hardware.sensor.value")).kind, "scalar")


if __name__ == "__main__":
    unittest.main()
