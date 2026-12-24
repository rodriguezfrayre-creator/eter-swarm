import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from deliverables import collect


class CollectTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.folder = "entregas-" + "a" * 32
        self.directory = self.root / self.folder

    def collect(self):
        return collect(str(self.root), self.folder)

    def test_absent_and_invalid_folder(self):
        self.assertEqual(self.collect(), [])
        for name in ("../" + self.folder, self.folder.upper(), self.folder + "/", ""):
            with self.subTest(name=name), self.assertRaises(ValueError):
                collect(str(self.root), name)
        self.directory.symlink_to(self.root / "ausente")
        with self.assertRaises(ValueError):
            self.collect()
        self.directory.unlink()
        self.directory.touch()
        with self.assertRaises(ValueError):
            self.collect()

    def test_reads_regular_files(self):
        self.directory.mkdir()
        (self.directory / "Resumen final.PDF").write_bytes(b"pdf")
        (self.directory / "Análisis.csv").write_bytes(b"a,b")
        self.assertEqual(self.collect(), [
            {"name": "Análisis.csv", "media_type": "text/csv", "content": b"a,b"},
            {"name": "Resumen final.PDF", "media_type": "application/pdf", "content": b"pdf"},
        ])

    def test_rejects_unapproved_names(self):
        self.directory.mkdir()
        for name in (".oculto.txt", "credentials.json", "api_key.txt", "a\nb.txt",
                     "a\\b.pdf", "programa.exe", "informe\u202etxt.pdf"):
            with self.subTest(name=name):
                path = self.directory / name
                path.touch()
                with self.assertRaises(ValueError):
                    self.collect()
                path.unlink()

    def test_rejects_unsafe_entries(self):
        self.directory.mkdir()
        target = self.root / "target"
        target.write_bytes(b"outside")
        path = self.directory / "entry.txt"
        for create in (lambda: path.symlink_to(target), lambda: os.link(target, path),
                       lambda: os.mkfifo(path), path.mkdir):
            with self.subTest(create=create):
                create()
                with self.assertRaises(ValueError):
                    self.collect()
                if path.is_dir():
                    path.rmdir()
                else:
                    path.unlink()
        self.assertEqual(target.read_bytes(), b"outside")

    def test_file_count_limit(self):
        self.directory.mkdir()
        for index in range(8):
            (self.directory / f"{index}.txt").touch()
        self.assertEqual(len(self.collect()), 8)
        (self.directory / "extra.txt").touch()
        with self.assertRaises(ValueError):
            self.collect()

    @patch("deliverables._MAX_FILE", 4)
    @patch("deliverables._MAX_TOTAL", 8)
    def test_size_limits(self):
        self.directory.mkdir()
        first = self.directory / "one.txt"
        first.write_bytes(b"12345")
        with self.assertRaises(ValueError):
            self.collect()
        first.write_bytes(b"1234")
        (self.directory / "two.txt").write_bytes(b"5678")
        self.assertEqual(sum(len(item["content"]) for item in self.collect()), 8)
        (self.directory / "three.txt").write_bytes(b"9")
        with self.assertRaises(ValueError):
            self.collect()


if __name__ == "__main__":
    unittest.main()
