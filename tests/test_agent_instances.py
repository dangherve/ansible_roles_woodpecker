"""Run with python3 -m unittest discover -s tests (requires ansible-core)."""
import sys
from pathlib import Path
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "filter_plugins"))
from woodpecker_agents import normalize_agents
from ansible.errors import AnsibleFilterError


class AgentInstances(unittest.TestCase):
    def normalize(self, entries, profiles=None):
        return normalize_agents(
            entries,
            [{"name": "ci", "domainName": "example.invalid", "rpcPort": 9000,
              "agentSecret": "test-only"}],
            profiles or {},
            {"max_workflows": 1, "manage_account": True,
             "grpc_secure": False, "grpc_skip_verify": False},
            {"docker": {"supplementary_groups": ["docker"]}},
            {"restart": "always", "restart_sec": 10, "timeout_stop_sec": 60},
            None, "fixe", 4001, 999,
        )

    def test_default_docker(self):
        result = self.normalize([{"name": "ci"}])
        self.assertEqual(result[0]["clientName"], "ci_docker")
        self.assertEqual(result[0]["agent_hostname"], "fixe_docker")
        self.assertEqual(result[0]["max_workflows"], 1)

    def test_multiple_local_and_stable_existing_identity(self):
        old = self.normalize([{"name": "ci", "backends": ["local"]}])[0]
        result = self.normalize([{"name": "ci", "backends": [
            "local", {"name": "local", "instance": "deploy",
                      "labels": {"purpose": "deploy"}}]}])
        self.assertEqual(old, result[0])
        self.assertEqual(result[1]["clientName"], "ci_local_deploy")
        self.assertEqual(result[1]["agent_hostname"], "fixe_local_deploy")
        self.assertNotEqual(old["user"], result[1]["user"])
        self.assertIn("purpose=deploy", result[1]["label"])
        self.assertNotIn("purpose=deploy", old["label"])

    def test_explicit_agent_hostname(self):
        result = self.normalize([{"name": "ci", "backends": [
            {"name": "docker", "agent_hostname": "custom-builder"}]}])
        self.assertEqual(result[0]["agent_hostname"], "custom-builder")
        self.assertEqual(result[0]["clientName"], "ci_docker")

    def test_duplicate_unnamed(self):
        with self.assertRaisesRegex(AnsibleFilterError, "Duplicate backend/instance"):
            self.normalize([{"name": "ci", "backends": ["local", "local"]}])

    def test_duplicate_named(self):
        with self.assertRaisesRegex(AnsibleFilterError, "Duplicate backend/instance"):
            self.normalize([{"name": "ci", "backends": [
                {"name": "local", "instance": "deploy"},
                {"name": "local", "instance": "deploy"}]}])

    def test_bad_instance(self):
        for value in ("", "../deploy", None, 1):
            with self.subTest(value=value), self.assertRaises(AnsibleFilterError):
                self.normalize([{"name": "ci", "backends": [
                    {"name": "local", "instance": value}]}])

    def test_profile_merging(self):
        profiles = {"standard": {"backends": [
            "local", {"name": "local", "instance": "deploy",
                      "labels": {"purpose": "deploy", "region": "ca"}},
            {"name": "local", "instance": "build"}]}}
        result = self.normalize([{"name": "ci", "profile": "standard",
            "backends": [{"name": "local", "instance": "deploy",
                          "max_workflows": 3, "labels": {"region": "fr"}},
                         {"name": "local", "instance": "build", "enabled": False}]}],
            profiles)
        self.assertEqual([x["clientName"] for x in result], ["ci_local", "ci_local_deploy"])
        self.assertEqual(result[1]["max_workflows"], 3)
        self.assertIn("region=fr", result[1]["label"])
        self.assertIn("purpose=deploy", result[1]["label"])
        self.assertEqual(result[0]["max_workflows"], 1)

    def test_explicit_removal(self):
        result = self.normalize([{"name": "ci", "backends": [
            "local", {"name": "local", "instance": "deploy", "state": "absent"}]}])
        self.assertEqual(result[1]["clientName"], "ci_local_deploy")
        self.assertEqual(result[1]["state"], "absent")


if __name__ == "__main__":
    unittest.main()
