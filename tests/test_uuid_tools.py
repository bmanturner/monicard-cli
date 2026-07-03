import unittest

from monicard.uuid_tools import ascii_prefix_from_reversed_uuid


class UuidToolsTests(unittest.TestCase):
    def test_ascii_prefix_from_reversed_uuid_decodes_observed_sifli_app_uuids(self) -> None:
        cases = {
            "app service": "00000000-0000-0070-7061-5f696c666973",
            "app characteristic": "00000000-0000-0170-7061-5f696c666973",
        }

        for name, uuid_text in cases.items():
            with self.subTest(name=name):
                self.assertEqual(ascii_prefix_from_reversed_uuid(uuid_text), "sifli_app")

    def test_ascii_prefix_from_reversed_uuid_decodes_observed_sifli_sd_uuids(self) -> None:
        cases = {
            "serial service": "00000000-0000-0000-6473-5f696c666973",
            "serial config characteristic": "00000000-0000-0100-6473-5f696c666973",
            "serial data characteristic": "00000000-0000-0200-6473-5f696c666973",
        }

        for name, uuid_text in cases.items():
            with self.subTest(name=name):
                self.assertEqual(ascii_prefix_from_reversed_uuid(uuid_text), "sifli_sd")


if __name__ == "__main__":
    unittest.main()
