"""Exercise PostgreSQL backup target selection without a running database."""
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "files"))
from backup import pgdump


class PostgreSQLBackup(unittest.TestCase):
    def setUp(self):
        self.db = {
            "managed": True, "name": "woodpecker", "port": 5432,
            "host": "db.example.invalid", "user": "woodpecker", "password": "test-only",
        }

    def test_local_managed_backup_uses_peer_authentication(self):
        self.db["_remote"] = False
        with TemporaryDirectory() as directory, patch("backup.call") as run:
            run.side_effect = [b"1\n", b"", b""]
            self.assertTrue(pgdump(self.db, Path(directory) / "db.dump", True))
            commands = [item.args[0] for item in run.call_args_list]
            self.assertEqual(commands[0][:5], ["runuser", "-u", "postgres", "--", "psql"])
            self.assertEqual(commands[1][:5], ["runuser", "-u", "postgres", "--", "pg_dump"])

    def test_remote_managed_backup_uses_tcp(self):
        self.db["_remote"] = True
        with TemporaryDirectory() as directory, patch("backup.call") as run:
            run.return_value = b""
            self.assertTrue(pgdump(self.db, Path(directory) / "db.dump", True))
            command = run.call_args_list[0]
            self.assertEqual(command.args[0][0], "pg_dump")
            self.assertIn("db.example.invalid", command.args[0])
            self.assertIn("--username", command.args[0])
            self.assertEqual(command.kwargs["env"]["PGPASSWORD"], "test-only")
            self.assertEqual(command.kwargs["env"]["PGSSLMODE"], "verify-full")
            self.assertEqual(len(run.call_args_list), 2)


if __name__ == "__main__":
    unittest.main()
