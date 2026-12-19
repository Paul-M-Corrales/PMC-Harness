import unittest

from notes_app.store import NoteStore


class StoreTest(unittest.TestCase):
    def test_add_and_list(self):
        store = NoteStore()
        self.assertEqual(store.add("  hello ")["text"], "hello")
        store.add("second")
        self.assertEqual([n["id"] for n in store.list()], [1, 2])

    def test_rejects_bad_text(self):
        store = NoteStore()
        for bad in ("", "   ", 5, "x" * 201):
            with self.assertRaises(ValueError):
                store.add(bad)


if __name__ == "__main__":
    unittest.main()
