from cryptography.exceptions import InvalidTag
import unittest

import rehearse


class Recovery(unittest.TestCase):
    def test_sqlite_recovers_linked_profile_and_incomplete_history(self):
        evidence = rehearse.run("sqlite", trials=1)["verified"]
        self.assertEqual(evidence["readback"], "42|0|8.6500|opaque")
        self.assertEqual(evidence["history"], ["A|1|252|252", "B|1|252|251"])
        self.assertEqual(evidence["counts"], {"profiles": 1, "schedule": 1, "bars": 503})

    def test_bad_key_or_changed_archive_cannot_recover(self):
        blob = rehearse.seal(b"fixture", bytes(32))
        for data, key in [(blob, b"x"*32), (blob[:-1], bytes(32)),
                          (blob[:15]+bytes([blob[15]^1])+blob[16:], bytes(32))]:
            with self.assertRaises(InvalidTag):
                rehearse.open_archive(data, key)

    def test_same_count_different_content_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "restore mismatch"):
            rehearse.verify({"count": 1, "sha256": "a"}, {"count": 1, "sha256": "b"})

    def test_postgres_15_matches_sqlite_logical_contents(self):
        pg = rehearse.run("postgres", trials=1)["verified"]
        self.assertTrue(pg.pop("version").startswith("15."))
        sqlite = rehearse.run("sqlite", trials=1)["verified"]
        sqlite.pop("version")
        self.assertEqual(pg, sqlite)
