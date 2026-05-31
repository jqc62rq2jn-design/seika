from __future__ import annotations

import json
import re
import unittest
from collections import OrderedDict
from pathlib import Path


REPO_ROOT = Path("/Users/tamakuwa/seika")
PROFILE_PATH = REPO_ROOT / "belche_matsue_profile.json"
FIXTURE_PATH = REPO_ROOT / "tests" / "fixtures" / "belche_matsue_sample.txt"


class BelcheMatsueProfileTests(unittest.TestCase):
    def test_profile_has_expected_matsue_rules(self) -> None:
        profile = json.loads(PROFILE_PATH.read_text(encoding="utf-8"))
        self.assertEqual(profile["siteName"], "Matsue")
        self.assertEqual(profile["requiredCmsBlockCount"], 2)
        self.assertEqual(profile["aesHostRegex"], "^MAT-")
        self.assertEqual(profile["cmHostRegex"], "^MAT")
        self.assertEqual(profile["cmsHostRegex"], "^BDL")

    def test_fixture_matches_matsue_shape(self) -> None:
        lines = FIXTURE_PATH.read_text(encoding="utf-8").splitlines()
        cust_uptime = re.compile(r"^\[cust@[^\]]+\]\$\s+uptime$")
        dadmin_server = re.compile(r"^(?:\[dadmin@[^\]]+\]\$|dadmin@[^\s>]+>)\s+server$")
        cms_prompt = re.compile(r"^\((?P<host>[^)]+)\)-\((?P<role>[^)]+)\)=#\s+(?P<command>ntpq -p|uptime|date|df -k)$")
        bracket_cms_prompt = re.compile(r"^\[[^@]+@(?P<host>BDL[^\s\]]+)[^\]]*\]\$\s+(?P<command>ntpq -p|uptime|date|df -k)$")

        self.assertEqual(sum(1 for line in lines if cust_uptime.search(line)), 2)
        self.assertEqual(sum(1 for line in lines if dadmin_server.search(line)), 2)

        grouped: OrderedDict[str, list[str]] = OrderedDict()
        for line in lines:
            match = cms_prompt.search(line)
            if match:
                host_key = f"{match.group('host')} ({match.group('role')})"
                grouped.setdefault(host_key, []).append(match.group("command"))
                continue

            bracket_match = bracket_cms_prompt.search(line)
            if bracket_match:
                host_key = bracket_match.group("host")
                grouped.setdefault(host_key, []).append(bracket_match.group("command"))

        self.assertEqual(list(grouped.keys()), ["BDL0951AAB (Primary)", "BDL0951AD3"])
        for commands in grouped.values():
            self.assertEqual(commands, ["ntpq -p", "uptime", "date", "df -k"])

    def test_batch_wrappers_reference_matsue_scripts(self) -> None:
        check_bat = (REPO_ROOT / "check-belche-matsue.bat").read_text(encoding="utf-8")
        fill_bat = (REPO_ROOT / "fill-belche-matsue-templates.bat").read_text(encoding="utf-8")
        self.assertIn("check-belche-matsue.ps1", check_bat)
        self.assertIn("fill-belche-matsue-templates.ps1", check_bat)
        self.assertIn("fill-belche-matsue-templates.ps1", fill_bat)


if __name__ == "__main__":
    unittest.main()
