"""Run the actual forecast persistence helpers without importing the modelling stack."""
import ast
import fcntl
import json
import os
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch

source = Path(os.environ.get('NFIT_FORECAST', Path(__file__).resolve().parents[1] / 'nfit-forecast'))
if not source.is_file():
    source = Path(__file__).resolve().parents[2] / 'nfit-forecast' / 'nfit-forecast'


def writer(directory):
    methods = {'_history_version', '_publish_history_month', '_acquire_history_lock', '_load_locked_history'}
    cls = next(n for n in ast.parse(source.read_text()).body if isinstance(n, ast.ClassDef) and n.name == 'NFitForecast')
    cls.body = [n for n in cls.body if isinstance(n, ast.FunctionDef) and n.name in methods]
    ns = dict(globals())
    exec(compile(ast.Module(body=[cls], type_ignores=[]), str(source), 'exec'), ns)
    instance = ns['NFitForecast']()
    instance._get_history_dir = lambda: directory
    instance.load_full_history_as_dataframe = lambda: None
    instance._load_locked_history()
    return instance


@unittest.skipUnless(source.is_file(), 'forecast executable required')
class ForecastPublication(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.directory = Path(tmp.name)
        self.month = '2026-11'
        self.file = self.directory / 'nfit.hist.2026-11.json'
        self.file.write_text(json.dumps({self.month: {'n': 1}}))
        self.initial = self.file.read_bytes()
        self.backup = self.directory / '.nfit-forecast-rollback' / self.file.name
        self.app = writer(self.directory)

    def save(self, n):
        with self.app._acquire_history_lock('w'):
            return self.app._publish_history_month(self.month, {self.month: {'n': n}})

    def test_idempotent_and_bounded(self):
        self.assertFalse(self.save(1))
        self.assertFalse(self.backup.exists())
        self.assertTrue(self.save(2))
        self.assertTrue(self.save(3))
        self.assertEqual(self.initial, self.backup.read_bytes())
        previous = self.file.read_bytes()
        self.app = writer(self.directory)
        self.assertFalse(self.save(3))
        self.assertTrue(self.save(4))
        self.assertEqual(previous, self.backup.read_bytes())
        self.assertEqual(list(self.backup.parent.iterdir()), [self.backup])

    def test_concurrent_replacement(self):
        spare = self.directory / 'spare'
        spare.write_bytes(self.initial)
        spare.replace(self.file)
        with self.assertRaisesRegex(RuntimeError, 'changed since loading'):
            self.save(2)

    def test_checkpoint_failure(self):
        with patch('os.link', side_effect=OSError), patch('shutil.copyfile', side_effect=OSError):
            with self.assertRaises(OSError):
                self.save(2)
        self.assertEqual(self.initial, self.file.read_bytes())

    def test_pending_update_blocks_forecast(self):
        (self.directory / '.nfit-rollback' / 'pending').mkdir(parents=True)
        with self.assertRaisesRegex(RuntimeError, 'Interrupted'):
            self.app._load_locked_history()

    def test_copy_fallback(self):
        with patch('os.link', side_effect=OSError):
            self.assertTrue(self.save(2))
        self.assertEqual(self.initial, self.backup.read_bytes())


if __name__ == '__main__':
    unittest.main()
