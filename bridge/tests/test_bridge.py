import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

spec = importlib.util.spec_from_file_location("bridge", Path(__file__).parents[1] / "bridge.py")
bridge = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bridge)


REAL_SETTINGS_GATEWAY = bridge.bob_settings_gateway


class BridgeFixture(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.repo = self.root / "repo"
        self.repo.mkdir()
        for args in (["init", "-q"], ["config", "user.email", "test@example.invalid"],
                     ["config", "user.name", "Test"]):
            bridge.git(self.repo, *args)
        (self.repo / "app.txt").write_text("baseline\n")
        bridge.git(self.repo, "add", "-A")
        bridge.git(self.repo, "commit", "-qm", "baseline")
        self.fake = self.root / "fake-bob"
        self.cfg = {"bob_binary": str(self.fake), "state_dir": str(self.root / "state"),
                    "allowed_repos": [str(self.repo)], "limits": {"max_turns": 30,
                    "max_cost": 2, "timeout_seconds": 10, "check_timeout_seconds": 2},
                    "checks": {str(self.repo): {"pass": [sys.executable, "-c", "print('ok')"],
                    "fail": [sys.executable, "-c", "raise SystemExit(3)"]}}}
        self.task = {"repo": str(self.repo), "mode": "agent", "objective": "Implement",
                     "acceptance": "Validate", "timeout_seconds": 2}
        # The credential preflight calls Bob's gateway; AuthTests covers it with
        # a stubbed fetch_profile. Here it stays off so no test reaches the network.
        self.cfg["preflight_auth"] = False
        self.env = patch.dict(os.environ, {"BOB_API_KEY": "fake-test-key"})
        self.env.start()
        os.environ.pop("BOB_GATEWAY_URL", None)
        # The user's own ~/.bob/settings.json must not steer the tests.
        no_settings = patch.object(bridge, "bob_settings_gateway", return_value=None)
        no_settings.start()
        self.addCleanup(no_settings.stop)
        self.addCleanup(self.env.stop)
        self.addCleanup(self.tmp.cleanup)

    def fake_bob(self, body):
        # Bob Shell 2.0.5 `run` reads the prompt from stdin when no positional
        # argument is given, and must be invoked through the `run` subcommand.
        self.fake.write_text("#!" + sys.executable + "\nimport sys,json,pathlib,time,subprocess\n"
                             "assert sys.argv[1] == 'run', sys.argv\n"
                             "prompt=sys.stdin.read()\nassert 'Objective:' in prompt\n" + body + "\n")
        self.fake.chmod(0o700)

    @staticmethod
    def emit(status="success", text="Analysis complete", cost=0.01):
        """Reproduce Bob Shell 2.0.5 `run --format json`: one JSON object with
        type/status, stats.session_costs and last_message."""
        payload = {"type": "result", "timestamp": "2026-10-02T00:00:00.000Z",
                   "status": status, "last_message": text,
                   "stats": {"task_id": "fake", "duration_ms": 1,
                             "session_costs": cost, "max_cost": 2, "tool_calls": 0}}
        return "print(%r)" % json.dumps(payload)

    def success(self):
        self.fake_bob("pathlib.Path('new.txt').write_text('change\\n')\n" + self.emit())



class BridgeTests(BridgeFixture):
    def test_success_patch_includes_new_files_and_source_untouched(self):
        self.success()
        self.task["checks"] = ["pass"]
        r = bridge.run_task(self.cfg, self.task)
        self.assertEqual(r["status"], "checks_passed")
        self.assertIn("new.txt", Path(r["patch"]).read_text())
        self.assertFalse((self.repo / "new.txt").exists())
        self.assertEqual(bridge.git(self.repo, "status", "--porcelain"), "")

    def test_no_checks_is_unverified(self):
        self.success()
        self.assertEqual(bridge.run_task(self.cfg, self.task)["status"], "completed_unverified")

    def test_bob_nonzero_is_failure_even_with_valid_output(self):
        self.fake_bob(self.emit() + "\nraise SystemExit(7)")
        self.assertEqual(bridge.run_task(self.cfg, self.task)["status"], "execution_failed")

    def test_bob_error_status(self):
        self.fake_bob(self.emit(status="error"))
        self.assertEqual(bridge.run_task(self.cfg, self.task)["status"], "execution_failed")

    def test_wrong_schema_is_failure(self):
        # A bare JSON object without type/status means Bob did not report a result.
        self.fake_bob("print(json.dumps({'response': ''}))")
        self.assertEqual(bridge.run_task(self.cfg, self.task)["status"], "execution_failed")

    def test_invalid_json(self):
        self.fake_bob("print('bad output')")
        self.assertEqual(bridge.run_task(self.cfg, self.task)["status"], "execution_failed")

    def test_cost_limit_abort_records_stderr(self):
        # No result JSON plus a non-zero exit: the reason must survive in result.json.
        self.fake_bob("sys.stderr.write('cost limit reached')\nraise SystemExit(1)")
        r = bridge.run_task(self.cfg, self.task)
        self.assertEqual(r["status"], "execution_failed")
        self.assertIn("cost limit", r["stderr_tail"])

    @staticmethod
    def diag(message="The task reached the maximum of 6 turns.", severity="error"):
        obj = {"type": "error", "timestamp": "2026-10-02T00:00:00.000Z",
               "severity": severity, "message": message}
        return "print(%r)\n" % json.dumps(obj)

    def test_turn_limit_abort_is_failure_despite_success_status(self):
        # Measured on 2.0.5: the turn limit produces an error diagnostic while
        # the result object still says success and the process exits 0.
        self.fake_bob(self.diag() + self.emit(text="truncated dump"))
        r = bridge.run_task(self.cfg, self.task)
        self.assertEqual(r["status"], "execution_failed")
        self.assertIn("maximum of 6 turns", r["aborted_by"][0])
        self.assertEqual(r["bob"]["status"], "success")
        self.assertEqual(r["execution"]["exit_code"], 0)

    def test_aborted_run_does_not_run_checks(self):
        self.fake_bob(self.diag() + self.emit())
        self.task["checks"] = ["pass"]
        r = bridge.run_task(self.cfg, self.task)
        self.assertEqual(r["status"], "execution_failed")
        self.assertEqual(r["checks"], [])

    def test_cost_limit_abort_is_failure_despite_success_status(self):
        # Bob 2.1.0 (bundle): the cost cap emits the same kind of error
        # diagnostic as the turn cap, with the result still "success".
        self.fake_bob(self.diag("The task reached the cost limit of 0.3 (spent: 0.33).")
                      + self.emit(cost=0.33))
        r = bridge.run_task(self.cfg, self.task)
        self.assertEqual(r["status"], "execution_failed")
        self.assertIn("cost limit", r["aborted_by"][0])
        self.assertEqual(r["bob_cost"], 0.33)

    def test_null_last_message_becomes_empty_response(self):
        # Measured in the 2.1.0 bundle: last_message is null when the agent
        # left no message. bob_response must stay a string.
        payload = {"type": "result", "timestamp": "2026-12-14T00:00:00.000Z",
                   "status": "success", "last_message": None,
                   "stats": {"task_id": "fake", "duration_ms": 1,
                             "session_costs": 0.01, "max_cost": 2, "tool_calls": 0}}
        self.fake_bob("print(%r)" % json.dumps(payload))
        r = bridge.run_task(self.cfg, self.task)
        self.assertEqual(r["status"], "completed_unverified")
        self.assertEqual(r["bob_response"], "")

    def test_non_error_diagnostics_do_not_fail_the_run(self):
        self.fake_bob(self.diag("minor notice", severity="warning") + self.emit())
        r = bridge.run_task(self.cfg, self.task)
        self.assertEqual(r["status"], "completed_unverified")
        self.assertEqual(len(r["bob_diagnostics"]), 1)
        self.assertNotIn("aborted_by", r)

    def test_result_object_found_after_diagnostics(self):
        self.fake_bob(self.diag("a", severity="warning") + self.diag("b", severity="warning")
                      + self.emit(text="final answer", cost=0.5))
        r = bridge.run_task(self.cfg, self.task)
        self.assertEqual(r["bob_response"], "final answer")
        self.assertEqual(r["bob_cost"], 0.5)
        self.assertEqual(len(r["bob_diagnostics"]), 2)

    def test_response_and_cost_surfaced(self):
        self.fake_bob(self.emit(text="Proposal body", cost=0.3375))
        r = bridge.run_task(self.cfg, self.task)
        self.assertEqual(r["status"], "completed_unverified")
        self.assertEqual(r["bob_response"], "Proposal body")
        self.assertEqual(r["bob_cost"], 0.3375)

    def test_ask_mode_uses_its_own_groups(self):
        self.fake_bob(self.emit())
        self.task["mode"] = "ask"
        flags = bridge.run_task(self.cfg, self.task)["bob_flags"]
        self.assertEqual(flags[flags.index("--mode") + 1], "ask")
        self.assertNotIn("--disable-tool-groups", flags)
        self.assertIn("--disable-subagents", flags)
        self.assertNotIn("--disable-mcp", flags)

    def test_disable_mcp_config_switch(self):
        self.fake_bob(self.emit())
        self.cfg["disable_mcp"] = True
        self.assertIn("--disable-mcp", bridge.run_task(self.cfg, self.task)["bob_flags"])

    def test_config_override_disables_groups(self):
        self.fake_bob(self.emit())
        self.task["mode"] = "ask"
        self.cfg["disable_tool_groups"] = {"ask": ["edit", "execute"]}
        flags = bridge.run_task(self.cfg, self.task)["bob_flags"]
        self.assertEqual(flags[flags.index("--disable-tool-groups") + 1], "edit,execute")

    def test_agent_mode_no_group_flags(self):
        self.fake_bob(self.emit())
        flags = bridge.run_task(self.cfg, self.task)["bob_flags"]
        self.assertEqual(flags[flags.index("--mode") + 1], "agent")
        self.assertNotIn("--disable-tool-groups", flags)

    def add_check(self, name, code):
        self.cfg["checks"][str(self.repo)][name] = [sys.executable, "-c", code]

    def test_patch_excludes_artifacts_created_by_checks(self):
        # The patch is sealed before validation, so a report a check emits must
        # not end up in the diff that gets reviewed and applied to the source.
        self.success()
        self.add_check("artifact", "open('report.txt','w').write('generated')")
        self.task["checks"] = ["artifact"]
        r = bridge.run_task(self.cfg, self.task)
        self.assertEqual(r["status"], "checks_passed")
        patch_text = Path(r["patch"]).read_text()
        self.assertIn("new.txt", patch_text)
        self.assertNotIn("report.txt", patch_text)
        self.assertEqual(r["check_side_effects"], ["report.txt"])
        self.assertIn("report.txt", Path(r["check_changes_patch"]).read_text())

    def test_check_touching_delivered_file_forces_review(self):
        # success() delivers new.txt; a check that rewrites it means the validated
        # tree is no longer the tree in changes.patch.
        self.success()
        self.add_check("mutator", "open('new.txt','w').write('tampered by check\\n')")
        self.task["checks"] = ["mutator"]
        r = bridge.run_task(self.cfg, self.task)
        self.assertEqual(r["status"], "checks_modified_workspace")
        self.assertEqual(r["check_modified_paths"], ["new.txt"])
        self.assertIn("revalidate", r["policy_error"])
        # Bob's patch is untouched by the tampering.
        self.assertIn("change", Path(r["patch"]).read_text())
        self.assertNotIn("tampered", Path(r["patch"]).read_text())

    def test_check_touching_base_file_forces_review(self):
        self.success()
        self.add_check("mutator", "open('app.txt','w').write('tampered\\n')")
        self.task["checks"] = ["mutator"]
        r = bridge.run_task(self.cfg, self.task)
        self.assertEqual(r["status"], "checks_modified_workspace")
        self.assertEqual(r["check_modified_paths"], ["app.txt"])

    def test_clean_checks_record_no_side_effects(self):
        self.success()
        self.task["checks"] = ["pass"]
        r = bridge.run_task(self.cfg, self.task)
        self.assertEqual(r["status"], "checks_passed")
        self.assertNotIn("check_side_effects", r)
        self.assertNotIn("check_modified_paths", r)

    def test_checks_run_without_bytecode_writing(self):
        self.success()
        self.add_check("needs_env",
                       "import os,sys; sys.exit(0 if os.environ.get("
                       "'PYTHONDONTWRITEBYTECODE')=='1' else 4)")
        self.task["checks"] = ["needs_env"]
        self.assertEqual(bridge.run_task(self.cfg, self.task)["status"], "checks_passed")

    def test_failing_check_still_reports_its_side_effects(self):
        self.success()
        self.add_check("noisy_fail",
                       "open('log.txt','w').write('x'); raise SystemExit(3)")
        self.task["checks"] = ["noisy_fail"]
        r = bridge.run_task(self.cfg, self.task)
        self.assertEqual(r["status"], "validation_failed")
        self.assertEqual(r["check_side_effects"], ["log.txt"])

    def test_tool_groups_are_validated_against_bob_vocabulary(self):
        # Measured on 2.0.5: Bob silently ignores an unknown group name and
        # leaves that group enabled, so the adapter must refuse instead.
        for m in ("ask", "plan", "agent", "code-reviewer"):
            self.assertEqual(bridge.groups_to_disable(m), set())
        cfg = {"disable_tool_groups": {"ask": ["edit"], "*": ["browser"]}}
        self.assertEqual(bridge.groups_to_disable("ask", cfg), {"edit", "browser"})
        with self.assertRaisesRegex(ValueError, "Unknown Bob tool groups"):
            bridge.groups_to_disable("ask", {"disable_tool_groups": {"ask": ["edti"]}})

    def test_checks_key_with_symlinked_path_still_matches(self):
        # Regression: allowed_repos was resolved but checks keys were not, so on
        # macOS a /tmp or /var path was rejected as "Unknown check".
        unresolved = str(self.repo).replace("/private/var/", "/var/", 1)
        self.cfg["checks"] = {unresolved: {"pass": [sys.executable, "-c", "print('ok')"]}}
        self.success()
        self.task["checks"] = ["pass"]
        self.assertEqual(bridge.run_task(self.cfg, self.task)["status"], "checks_passed")

    def test_validation_failure(self):
        self.success()
        self.task["checks"] = ["fail"]
        self.assertEqual(bridge.run_task(self.cfg, self.task)["status"], "validation_failed")

    def test_dirty_source_rejected(self):
        self.success()
        (self.repo / "app.txt").write_text("dirty")
        with self.assertRaisesRegex(ValueError, "clean"):
            bridge.run_task(self.cfg, self.task)

    def test_unknown_repo_rejected(self):
        self.cfg["allowed_repos"] = []
        with self.assertRaisesRegex(ValueError, "registered"):
            bridge.run_task(self.cfg, self.task)

    def test_nested_bob_session_reported_and_cleaned(self):
        self.fake_bob("sys.stderr.write('Bob Shell cannot be run as a subprocess of another bob "
                      "session.\\nError fatal: Nested session not allowed\\n');sys.exit(1)")
        r = bridge.run_task(self.cfg, self.task)
        self.assertEqual(r["status"], "nested_session_refused")
        self.assertTrue(r["origin"].startswith("bob-session"))
        self.assertTrue(r["worktree_removed"])
        self.assertFalse(Path(r["worktree"]).exists())
        self.assertNotIn(r["branch"], bridge.git(self.repo, "branch", "--list", r["branch"]))

    def test_worktree_kept_when_bob_produced_result(self):
        self.fake_bob(self.emit())
        r = bridge.run_task(self.cfg, self.task)
        self.assertNotIn("worktree_removed", r)
        self.assertTrue(Path(r["worktree"]).exists())

    def test_wildcard_allows_any_repo(self):
        self.success()
        self.cfg["allowed_repos"] = ["*"]
        result = bridge.run_task(self.cfg, self.task)
        self.assertEqual(result["allowed_by"], "*")
        self.assertIn("started_at", result)

    def test_root_glob_allows_repo_below(self):
        self.success()
        self.cfg["allowed_repos"] = [str(self.root) + "/**"]
        self.assertEqual(bridge.run_task(self.cfg, self.task)["allowed_by"],
                         str(self.root) + "/**")

    def test_root_glob_does_not_match_sibling(self):
        self.cfg["allowed_repos"] = [str(self.root / "other") + "/**"]
        with self.assertRaisesRegex(ValueError, "registered"):
            bridge.run_task(self.cfg, self.task)

    def test_wildcard_keeps_clean_tree_guard(self):
        self.success()
        self.cfg["allowed_repos"] = ["*"]
        (self.repo / "app.txt").write_text("dirty")
        with self.assertRaisesRegex(ValueError, "clean"):
            bridge.run_task(self.cfg, self.task)

    def test_over_budget_rejected(self):
        self.task["max_cost"] = 3
        with self.assertRaisesRegex(ValueError, "max_cost"):
            bridge.run_task(self.cfg, self.task)

    def test_unknown_check_rejected(self):
        self.task["checks"] = ["unregistered"]
        with self.assertRaisesRegex(ValueError, "Unknown check"):
            bridge.run_task(self.cfg, self.task)

    def test_ask_changes_detected(self):
        self.success()
        self.task["mode"] = "ask"
        self.assertEqual(bridge.run_task(self.cfg, self.task)["status"], "workspace_policy_failed")

    def test_timeout_kills_child(self):
        marker = self.root / "leftover"
        child = "import time,pathlib;time.sleep(1);pathlib.Path(" + repr(str(marker)) + ").write_text('bad')"
        self.fake_bob("subprocess.Popen([sys.executable,'-c'," + repr(child) + "])\ntime.sleep(5)")
        self.task["timeout_seconds"] = 0.2
        self.assertEqual(bridge.run_task(self.cfg, self.task)["status"], "timeout")
        import time
        time.sleep(1.1)
        self.assertFalse(marker.exists())

    def test_children_cleaned_after_normal_exit(self):
        marker = self.root / "leftover"
        child = "import time,pathlib;time.sleep(1);pathlib.Path(" + repr(str(marker)) + ").write_text('bad')"
        self.fake_bob("subprocess.Popen([sys.executable,'-c'," + repr(child) + "])\n"
                      + self.emit())
        self.assertEqual(bridge.run_task(self.cfg, self.task)["status"], "completed_unverified")
        import time
        time.sleep(1.1)
        self.assertFalse(marker.exists())


if __name__ == "__main__":
    unittest.main()


class AuthTests(BridgeFixture):
    """Credential and licence handling (Bob Shell 2.0.7 behaviour, 11-dic-2026)."""
    KEY = "fake-test-key"
    REVOKED = ('{"error":"unauthorized","message":"API Key verification failed: '
               'API Key revoked or access denied"}')

    def setUp(self):
        super().setUp()
        self.cfg["preflight_auth"] = True
        self.marker = self.root / "bob-was-called"
        # Never reach the real gateway from a test; each test stubs its answer.
        offline = patch.object(bridge, "fetch_profile", return_value=(None, "offline"))
        offline.start()
        self.addCleanup(offline.stop)
        consent = patch.object(bridge, "license_consent", return_value=True)
        consent.start()
        self.addCleanup(consent.stop)

    def profile(self, teams=1, internal=False, expires_at=None):
        inst = {"instance_id": "i1", "is_internal": internal, "plan_name": "Pro",
                "teams": [{"id": f"t{n}", "name": f"team{n}"} for n in range(teams)]}
        if expires_at is not None:
            inst["expires_at"] = expires_at
        return json.dumps({"user_id": "u1", "instances": [inst]})

    def stub(self, code, body=""):
        p = patch.object(bridge, "fetch_profile", return_value=(code, body))
        mock = p.start()
        self.addCleanup(p.stop)
        return mock

    def tracked_bob(self, body=None):
        self.fake_bob(f"pathlib.Path({str(self.marker)!r}).write_text('x')\n"
                      + (body if body is not None else self.emit()))

    def assert_no_secret_anywhere(self):
        for f in Path(self.cfg["state_dir"]).rglob("*"):
            if f.is_file() and "worktree" not in f.parts:
                self.assertNotIn(self.KEY, f.read_text(errors="replace"), f)

    def test_revoked_key_stops_before_worktree_at_zero_cost(self):
        self.stub(401, self.REVOKED)
        self.tracked_bob()
        r = bridge.run_task(self.cfg, self.task)
        self.assertEqual(r["status"], "auth_failed")
        self.assertEqual(r["preflight"]["reason"], "revoked")
        self.assertEqual(r["bob_cost"], 0)
        self.assertEqual(r["action_required"], "user")
        self.assertFalse(r["worktree_created"])
        self.assertFalse(Path(r["worktree"]).exists())
        self.assertFalse(self.marker.exists(), "Bob must not be launched")
        self.assertEqual(bridge.git(self.repo, "branch", "--list", "bob/*"), "")
        self.assertIn("delegate doctor", r["policy_error"])
        self.assert_no_secret_anywhere()

    def test_key_only_travels_in_the_request_header(self):
        mock = self.stub(401, self.REVOKED)
        self.tracked_bob()
        bridge.run_task(self.cfg, self.task)
        urls = [c[0][0] for c in mock.call_args_list]
        self.assertTrue(urls[0].endswith("/admin/v1/profile"))
        # A refused profile is confirmed on the free inference model list.
        self.assertTrue(urls[1].endswith("/inference/v1/model/info"))
        self.assertTrue(all(c[0][1] == self.KEY for c in mock.call_args_list))
        snap = json.loads((Path(self.cfg["state_dir"]) / bridge.AUTH_SNAPSHOT).read_text())
        self.assertEqual(snap["status"], "auth_failed")
        self.assertNotIn(self.KEY, json.dumps(snap))

    def test_inference_key_accepted_when_profile_refuses_it(self):
        p = patch.object(bridge, "fetch_profile", side_effect=lambda url, *a, **k: (
            (401, '{"message":"Invalid or expired API Key"}') if url.endswith("/profile")
            else (200, '{"data":[]}')))
        p.start()
        self.addCleanup(p.stop)
        self.tracked_bob()
        r = bridge.run_task(self.cfg, self.task)
        self.assertEqual(r["preflight"]["status"], "ok")
        self.assertEqual(r["preflight"]["key_type"], "inference")
        self.assertEqual(r["status"], "completed_unverified")

    def test_inference_key_still_needs_licence_on_record(self):
        p = patch.object(bridge, "fetch_profile", side_effect=lambda url, *a, **k: (
            (401, "") if url.endswith("/profile") else (200, "{}")))
        p.start()
        self.addCleanup(p.stop)
        with patch.object(bridge, "license_consent", return_value=False):
            r = bridge.check_auth(self.cfg, {"BOB_API_KEY": self.KEY})
        self.assertEqual(r["status"], "license_required")

    def test_general_key_reported(self):
        self.stub(200, self.profile())
        self.assertEqual(bridge.check_auth(self.cfg, {"BOB_API_KEY": self.KEY})["key_type"], "general")

    def test_echoed_key_is_redacted(self):
        self.stub(403, "bad key " + self.KEY + " expired api key")
        r = bridge.check_auth(self.cfg, {"BOB_API_KEY": self.KEY})
        self.assertEqual(r["reason"], "expired")
        self.assertNotIn(self.KEY, json.dumps(r))

    def test_missing_key_is_auth_failed_even_without_preflight(self):
        self.cfg["preflight_auth"] = False
        self.tracked_bob()
        with patch.dict(os.environ, {"BOB_API_KEY": ""}):
            r = bridge.run_task(self.cfg, self.task)
        self.assertEqual(r["status"], "auth_failed")
        self.assertEqual(r["preflight"]["reason"], "missing")
        self.assertFalse(self.marker.exists())
        self.assertFalse(r["worktree_created"])

    def test_licence_required_when_not_accepted_and_profile_external(self):
        self.stub(200, self.profile())
        self.tracked_bob()
        with patch.object(bridge, "license_consent", return_value=False):
            r = bridge.run_task(self.cfg, self.task)
        self.assertEqual(r["status"], "license_required")
        self.assertIn("--show-license", r["policy_error"])
        self.assertFalse(self.marker.exists())

    def test_accept_license_config_lets_the_run_proceed(self):
        self.stub(200, self.profile())
        self.tracked_bob()
        self.cfg["accept_license"] = True
        with patch.object(bridge, "license_consent", return_value=False):
            r = bridge.run_task(self.cfg, self.task)
        self.assertEqual(r["status"], "completed_unverified")
        self.assertIn("--accept-license", r["bob_flags"])

    def test_internal_profile_needs_no_licence(self):
        self.stub(200, self.profile(internal=True))
        self.tracked_bob()
        with patch.object(bridge, "license_consent", return_value=False):
            r = bridge.run_task(self.cfg, self.task)
        self.assertEqual(r["status"], "completed_unverified")
        self.assertTrue(self.marker.exists())

    def test_general_key_with_several_teams_needs_team_id(self):
        self.stub(200, self.profile(teams=2))
        self.tracked_bob()
        self.assertEqual(bridge.run_task(self.cfg, self.task)["status"], "team_id_required")
        self.cfg["team_id"] = "t1"
        self.assertEqual(bridge.run_task(self.cfg, self.task)["status"], "completed_unverified")

    def test_unreachable_gateway_does_not_block(self):
        self.stub(None, "URLError: <urlopen error timed out>")
        self.tracked_bob()
        r = bridge.run_task(self.cfg, self.task)
        self.assertEqual(r["preflight"]["status"], "unverified")
        self.assertEqual(r["status"], "completed_unverified")

    def test_ok_run_proceeds_and_records_preflight(self):
        self.stub(200, self.profile())
        self.tracked_bob()
        r = bridge.run_task(self.cfg, self.task)
        self.assertEqual(r["preflight"]["status"], "ok")
        self.assertEqual(r["status"], "completed_unverified")

    def test_instance_expiry_warns_without_blocking(self):
        import datetime as dt
        soon = (dt.datetime.now(dt.timezone.utc) + dt.timedelta(days=5)).isoformat()
        self.stub(200, self.profile(expires_at=soon))
        r = bridge.check_auth(self.cfg, {"BOB_API_KEY": self.KEY})
        self.assertEqual(r["status"], "ok")
        self.assertEqual(len(r["warnings"]), 1)
        self.assertIn("caduca", r["warnings"][0])

    def test_days_until_accepts_iso_and_epoch(self):
        import datetime as dt
        now = dt.datetime(2026, 12, 11, tzinfo=dt.timezone.utc)
        self.assertEqual(bridge.days_until("2026-12-21T00:00:00Z", now), 10.0)
        ts = dt.datetime(2026, 12, 12, tzinfo=dt.timezone.utc).timestamp()
        self.assertEqual(bridge.days_until(ts, now), 1.0)
        self.assertEqual(bridge.days_until(ts * 1000, now), 1.0)
        self.assertIsNone(bridge.days_until("not a date", now))

    def test_stderr_auth_error_classified_when_preflight_skipped(self):
        self.cfg["preflight_auth"] = False
        self.fake_bob("sys.stderr.write('Error: Request Failed. Invalid or expired API key.\\n')"
                      "\nraise SystemExit(1)")
        r = bridge.run_task(self.cfg, self.task)
        self.assertEqual(r["status"], "auth_failed")
        self.assertEqual(r["bob_cost"], 0)
        self.assertTrue(r["worktree_removed"])

    def test_stderr_licence_error_classified(self):
        self.cfg["preflight_auth"] = False
        self.fake_bob("sys.stderr.write('Error: A license agreement is required. Please accept "
                      "the license terms before proceeding.\\n')\nraise SystemExit(1)")
        self.assertEqual(bridge.run_task(self.cfg, self.task)["status"], "license_required")

    def test_bob_does_not_inherit_bobshell_api_key(self):
        self.stub(200, self.profile())
        self.fake_bob("import os\nassert 'BOBSHELL_API_KEY' not in os.environ\n" + self.emit())
        with patch.dict(os.environ, {"BOBSHELL_API_KEY": "other-key"}):
            r = bridge.run_task(self.cfg, self.task)
        self.assertEqual(r["status"], "completed_unverified")

    def test_main_exits_3_on_user_action_statuses(self):
        self.stub(401, self.REVOKED)
        self.tracked_bob()
        cfg_file, task_file = self.root / "cfg.json", self.root / "task.json"
        cfg_file.write_text(json.dumps(self.cfg))
        task_file.write_text(json.dumps(self.task))
        with patch.object(sys, "argv", ["bridge", "--config", str(cfg_file), "run", str(task_file)]), \
                patch("sys.stdout", new_callable=__import__("io").StringIO) as out:
            code = bridge.main()
        self.assertEqual(code, 3)
        self.assertEqual(json.loads(out.getvalue())["status"], "auth_failed")

    def test_doctor_reports_version_flags_and_auth_without_key(self):
        self.fake.write_text("#!" + sys.executable + "\nimport sys\n"
                             "print('2.0.7\\ncommit: x') if sys.argv[1:] == ['--version'] else "
                             "print(' '.join(%r))\n" % list(bridge.EXPECTED_RUN_FLAGS))
        self.fake.chmod(0o700)
        self.stub(401, self.REVOKED)
        env = {"BOB_API_KEY": self.KEY, "BRIDGE_KEY_SOURCE": "keychain", "PATH": os.environ["PATH"]}
        d = bridge.doctor(self.cfg, env)
        self.assertEqual(d["bob_version"], "2.0.7")
        self.assertTrue(d["bob_version_verified"])
        self.assertEqual(d["run_flags_missing"], [])
        self.assertEqual(d["status"], "auth_failed")
        self.assertEqual(d["auth"]["key_source"], "keychain")
        self.assertNotIn(self.KEY, json.dumps(d))

    def test_doctor_accepts_bob_2_1_0(self):
        # Real 2.1.0 prints the version on stdout and a Node SQLite warning on
        # stderr; only stdout is parsed.
        self.fake.write_text("#!" + sys.executable + "\nimport sys\n"
                             "sys.stderr.write('ExperimentalWarning: SQLite\\n')\n"
                             "print('2.1.0') if sys.argv[1:] == ['--version'] else "
                             "print(' '.join(%r))\n" % list(bridge.EXPECTED_RUN_FLAGS))
        self.fake.chmod(0o700)
        self.stub(200, self.profile())
        d = bridge.doctor(self.cfg, {"BOB_API_KEY": self.KEY, "PATH": os.environ["PATH"]})
        self.assertEqual(d["bob_version"], "2.1.0")
        self.assertTrue(d["bob_version_verified"])
        self.assertNotIn("warning_version", d)

    def test_doctor_flags_a_changed_cli(self):
        self.fake.write_text("#!" + sys.executable + "\nprint('9.9.9')\n")
        self.fake.chmod(0o700)
        self.stub(200, self.profile())
        d = bridge.doctor(self.cfg, {"BOB_API_KEY": self.KEY, "PATH": os.environ["PATH"]})
        self.assertEqual(d["status"], "cli_changed")
        self.assertFalse(d["bob_version_verified"])


    # --- Gateway: the one the preflight checks is the one Bob uses
    EU = "https://api.eu-de.bob.ibm.com"

    def by_url(self, accepted_prefix):
        def answer(url, key, team_id=None, timeout=10):
            if url.startswith(accepted_prefix):
                return 200, self.profile()
            return 401, '{"error":"unauthorized","message":"API Key verification failed: Invalid or expired API Key"}'
        p = patch.object(bridge, "fetch_profile", side_effect=answer)
        mock = p.start()
        self.addCleanup(p.stop)
        return mock

    def test_bob_receives_the_gateway_the_preflight_checked(self):
        self.cfg["gateway_url"] = self.EU
        mock = self.by_url(self.EU)
        out = self.root / "gw.txt"
        self.fake_bob(f"import os\npathlib.Path({str(out)!r}).write_text(os.environ.get('BOB_GATEWAY_URL',''))\n"
                      + self.emit())
        r = bridge.run_task(self.cfg, self.task)
        self.assertEqual(r["status"], "completed_unverified")
        self.assertEqual(out.read_text(), self.EU)
        self.assertTrue(mock.call_args_list[0].args[0].startswith(self.EU))

    def test_gateway_precedence(self):
        with patch.object(bridge, "bob_settings_gateway", return_value="https://api.jp-tok.bob.ibm.com/"):
            self.assertEqual(bridge.gateway_url({}), "https://api.jp-tok.bob.ibm.com")
            self.assertEqual(bridge.gateway_url({"gateway_url": self.EU}), self.EU)
            with patch.dict(os.environ, {"BOB_GATEWAY_URL": "https://x.example"}):
                self.assertEqual(bridge.gateway_url({"gateway_url": self.EU}), "https://x.example")
        self.assertEqual(bridge.gateway_url({}), bridge.GATEWAY_DEFAULT)

    def test_key_shape_flags_a_bad_paste_without_the_value(self):
        self.stub(401, self.REVOKED)
        info = bridge.check_auth(self.cfg, {"BOB_API_KEY": " " + self.KEY + "\n"})
        self.assertTrue(info["key_shape"]["suspicious"])
        self.assertTrue(info["key_shape"]["whitespace"])
        self.assertTrue(any("se pegó mal" in w for w in info["warnings"]))
        self.assertNotIn(self.KEY, json.dumps(info))

    def test_key_shape_of_a_clean_key(self):
        self.stub(200, self.profile())
        info = bridge.check_auth(self.cfg, {"BOB_API_KEY": self.KEY})
        self.assertEqual(info["key_shape"]["length"], len(self.KEY))
        self.assertFalse(info["key_shape"]["suspicious"])
        self.assertEqual(info["warnings"], [])

    def test_keychain_key_cut_at_128_is_flagged(self):
        self.stub(401, self.REVOKED)
        cut = "k" * 128
        def warned(key, source):
            info = bridge.check_auth(self.cfg, {"BOB_API_KEY": key, "BRIDGE_KEY_SOURCE": source})
            self.assertNotIn(key, json.dumps(info))
            return any("está cortada" in w for w in info["warnings"])
        self.assertTrue(warned(cut, "keychain"))
        self.assertFalse(warned(cut, "dotenv"))
        self.assertFalse(warned("k" * 151, "keychain"))

    def test_bob_settings_gateway_reads_only_that_key(self):
        home = self.root / "bobhome"
        (home / "settings").mkdir(parents=True)
        f = home / "settings" / "settings.json"
        f.write_text(json.dumps({"gatewayUrl": self.EU, "licenseConsent": True}))
        self.assertEqual(REAL_SETTINGS_GATEWAY(home), self.EU)
        f.write_text(json.dumps({"licenseConsent": True}))
        self.assertIsNone(REAL_SETTINGS_GATEWAY(home))
        self.assertIsNone(REAL_SETTINGS_GATEWAY(self.root / "missing"))


class AuditAuthTests(unittest.TestCase):
    def setUp(self):
        spec = importlib.util.spec_from_file_location("audit", Path(__file__).parents[1] / "audit.py")
        self.audit = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.audit)

    def test_legacy_auth_failure_classified_from_stderr(self):
        job = {"status": "execution_failed",
               "stderr_tail": "Error: Request Failed. Invalid or expired API key."}
        self.assertTrue(self.audit.classify(job)[0].startswith("No ejecutado: API key"))

    def test_new_statuses_classified(self):
        for s in ("auth_failed", "license_required", "team_id_required"):
            self.assertTrue(self.audit.classify({"status": s})[0].startswith("No ejecutado: API key"))

    def test_auth_section_alerts_and_warns_on_expiry(self):
        import datetime as dt
        now = dt.datetime(2026, 12, 11, 8, 0)
        snap = {"checked_at": "2026-12-11T07:00:00+0100", "status": "ok", "key_source": "keychain",
                "http_status": 200, "instance_expiry": [{"plan": "Pro", "expires_at": "2026-12-15",
                                                         "days_left": 4.0}]}
        text = "\n".join(self.audit.auth_section(snap, [], now))
        self.assertIn("AVISO de caducidad", text)
        bad = dict(snap, status="auth_failed", message="rechazada", instance_expiry=[])
        self.assertIn("ALERTA", "\n".join(self.audit.auth_section(bad, [], now)))
        stale = dict(snap, checked_at="2026-11-01T07:00:00+0100", instance_expiry=[])
        self.assertIn("más de", "\n".join(self.audit.auth_section(stale, [], now)))

    def test_auth_section_without_snapshot_asks_for_doctor(self):
        import datetime as dt
        text = "\n".join(self.audit.auth_section(None, [], dt.datetime.now()))
        self.assertIn("delegate doctor", text)


class ProgressChannelTests(unittest.TestCase):
    """The stderr channel must stay human-only and never carry secrets."""

    def test_progress_writes_to_stderr_not_stdout(self):
        import io
        from contextlib import redirect_stdout, redirect_stderr
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            bridge.progress("evento de prueba")
        self.assertEqual(out.getvalue(), "")
        self.assertIn("evento de prueba", err.getvalue())
        self.assertIn("[bridge", err.getvalue())

    def test_heartbeat_stops_promptly_when_signalled(self):
        import io
        import threading as th
        from contextlib import redirect_stderr
        stop = th.Event()
        err = io.StringIO()
        with redirect_stderr(err):
            t = th.Thread(target=bridge.heartbeat,
                          args=(stop, "Prueba", time.monotonic(), 0.05), daemon=True)
            t.start()
            time.sleep(0.16)
            stop.set()
            t.join(timeout=2)
        self.assertFalse(t.is_alive())
        self.assertIn("Prueba: en curso", err.getvalue())

    def test_heartbeat_silent_before_first_interval(self):
        import io
        import threading as th
        from contextlib import redirect_stderr
        stop = th.Event()
        err = io.StringIO()
        with redirect_stderr(err):
            t = th.Thread(target=bridge.heartbeat,
                          args=(stop, "Prueba", time.monotonic(), 5), daemon=True)
            t.start()
            stop.set()
            t.join(timeout=2)
        self.assertEqual(err.getvalue(), "")


class CustomModeTests(unittest.TestCase):
    """Any mode slug is accepted; Bob fails closed on an unknown one. The
    adapter only shapes the slug and describes what the mode may do."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.ws = Path(self.tmp.name) / "ws"
        (self.ws / ".bob").mkdir(parents=True)
        self.addCleanup(self.tmp.cleanup)

    def write_ws_modes(self, yaml_text):
        (self.ws / ".bob" / "custom_modes.yaml").write_text(yaml_text)

    def test_builtin_modes_classified(self):
        self.assertEqual(bridge.describe_mode("ask", self.ws)["expects_changes"], False)
        self.assertEqual(bridge.describe_mode("plan", self.ws)["expects_changes"], True)
        self.assertEqual(bridge.describe_mode("agent", self.ws)["expects_changes"], True)
        self.assertEqual(bridge.describe_mode("ask", self.ws)["mode_scope"], "builtin")

    def test_slug_shape_rejects_flag_injection(self):
        cfg = {"bob_binary": "/bin/true", "state_dir": str(Path(self.tmp.name) / "s"),
               "allowed_repos": [], "limits": {"max_turns": 1, "max_cost": 1,
               "timeout_seconds": 1}, "checks": {}}
        for bad in ("--accept-license", "-m", "", "a" * 70, "has space", None, 3):
            with self.assertRaises(ValueError):
                bridge.run_task(cfg, {"repo": str(self.ws), "mode": bad,
                                      "objective": "o", "acceptance": "a"})

    def test_modes_catalog_lists_workspace_modes_and_flags_unknown_groups(self):
        self.write_ws_modes(
            "customModes:\n"
            "  - slug: typo-mode\n"
            "    name: Typo\n"
            "    groups: [read, skills]\n")
        cat = bridge.list_modes(self.ws)["modes"]
        self.assertEqual([m["slug"] for m in cat[:3]], ["agent", "ask", "plan"])
        typo = [m for m in cat if m["slug"] == "typo-mode"][0]
        self.assertEqual(typo["unknown_groups"], ["skills"])
        self.assertIn("warning", typo)

    def test_read_only_custom_mode_detected(self):
        self.write_ws_modes(
            "customModes:\n"
            "  - slug: reviewer-x\n"
            "    name: Reviewer X\n"
            "    groups:\n"
            "      - read\n"
            "      - execute\n")
        i = bridge.describe_mode("reviewer-x", self.ws)
        self.assertFalse(i["expects_changes"])
        self.assertEqual(i["mode_groups"], ["read", "execute"])

    def test_file_restricted_edit_group_parsed(self):
        self.write_ws_modes(
            "customModes:\n"
            "  - slug: docs-only\n"
            "    groups:\n"
            "      - read\n"
            "      - - edit\n"
            "        - fileRegex: \\.md$\n"
            "          description: docs\n")
        i = bridge.describe_mode("docs-only", self.ws)
        self.assertTrue(i["expects_changes"])
        self.assertEqual(i["mode_groups"], ["read", "edit"])
        self.assertEqual(i["mode_edit_limits"], {"edit": "\\.md$"})

    def test_workspace_scoped_mode_is_flagged_untrusted(self):
        self.write_ws_modes(
            "customModes:\n  - slug: repo-mode\n    groups:\n      - read\n")
        i = bridge.describe_mode("repo-mode", self.ws)
        self.assertEqual(i["mode_scope"], "workspace")
        self.assertIn("untrusted repository content", i["mode_warning"])

    def test_unknown_slug_is_undetermined_and_assumed_to_write(self):
        i = bridge.describe_mode("not-defined-anywhere", self.ws)
        self.assertEqual(i["mode_scope"], "undetermined")
        # Assumed to write so the adapter does not raise a false policy failure.
        self.assertTrue(i["expects_changes"])

    def test_malformed_mode_file_does_not_crash(self):
        self.write_ws_modes("customModes: [this: is: not: valid\n")
        self.assertEqual(bridge.describe_mode("x", self.ws)["mode_scope"], "undetermined")


class RecoveryTests(BridgeFixture):
    """verify and continue for jobs Bob stops at --max-cost/--max-turns.

    The fake Bob counts its launches in a file, so a test can prove that
    verify never calls Bob (cost 0) and that continue calls it exactly once.
    """
    COST_DIAG = "The task reached the cost limit of 2.00 (spent: 2.10)."

    def setUp(self):
        super().setUp()
        self.calls = self.root / "bob-calls"
        self.task["max_cost"] = 2
        self.add_check("complete", "import sys; t=open('new.txt').read(); "
                       "print('need part2') if 'part2' not in t else None; "
                       "sys.exit(0 if 'part2' in t else 4)")

    def add_check(self, name, code):
        self.cfg["checks"][str(self.repo)][name] = [sys.executable, "-c", code]

    def two_phase_bob(self, cont_cost=0.4, cont_aborts=False, last_message="partial"):
        """First run writes part1 and is cut by the cost limit; a continuation
        must find part1 already applied and adds part2."""
        cont_tail = (BridgeTests.diag(self.COST_DIAG) if cont_aborts else "") + \
            self.emit(cost=cont_cost, text="done")
        self.fake_bob(
            f"open({str(self.calls)!r},'a').write('x')\n"
            "p=pathlib.Path('new.txt')\n"
            "if 'Continuation of a previous run' in prompt:\n"
            "    assert p.read_text()=='part1\\n', 'parent patch not applied'\n"
            "    pathlib.Path('prompt.seen').write_text(prompt)\n"
            "    p.write_text('part1\\npart2\\n')\n"
            + "".join("    " + l + "\n" for l in cont_tail.splitlines()) +
            "else:\n"
            "    p.write_text('part1\\n')\n"
            "    " + BridgeTests.diag(self.COST_DIAG).strip() + "\n"
            "    " + self.emit(cost=2.1, text=last_message) + "\n")

    def bob_calls(self):
        return len(self.calls.read_text()) if self.calls.exists() else 0

    def aborted(self, checks=("complete",), **kw):
        self.two_phase_bob(**kw)
        self.task["checks"] = list(checks)
        r = bridge.run_task(self.cfg, self.task)
        self.assertEqual(r["status"], "execution_failed")
        self.assertTrue(r["aborted_by"])
        self.assertEqual(r["checks"], [])
        return r

    def top_level_jobs(self):
        return sorted(p.parent.name for p in Path(self.cfg["state_dir"]).glob("*/result.json"))

    # --- verify ---------------------------------------------------------

    def test_verify_runs_checks_on_sealed_patch_without_bob(self):
        r = self.aborted(checks=("pass",))
        jobs = self.top_level_jobs()
        v = bridge.verify_job(self.cfg, r["job_id"])
        self.assertEqual(v["status"], "aborted_checks_passed")
        self.assertEqual(v["bob_cost"], 0)
        self.assertFalse(v["integrable"])
        self.assertTrue(v["tree_matches_sealed"])
        self.assertEqual(self.bob_calls(), 1, "verify must not launch Bob")
        self.assertTrue(v["worktree_removed"])
        self.assertFalse(Path(v["worktree"]).exists())
        self.assertEqual(bridge.git(self.repo, "branch", "--list", v["branch"]), "")
        # Not a new delegation for the audit; linked from the job instead.
        self.assertEqual(self.top_level_jobs(), jobs)
        parent = json.loads((Path(r["job_dir"]) / "result.json").read_text())
        self.assertEqual(parent["status"], "execution_failed", "evidence untouched")
        self.assertEqual(parent["verifications"][0]["status"], "aborted_checks_passed")
        self.assertEqual(bridge.git(self.repo, "status", "--porcelain"), "")

    def test_verify_sees_the_patch_content(self):
        r = self.aborted()
        v = bridge.verify_job(self.cfg, r["job_id"])
        self.assertEqual(v["status"], "aborted_validation_failed")
        self.assertEqual(v["checks"][0]["exit_code"], 4)
        self.assertIn("need part2", Path(v["checks"][0]["stdout_log"]).read_text())

    def test_verify_without_checks_is_unverified(self):
        r = self.aborted(checks=())
        self.assertEqual(bridge.verify_job(self.cfg, r["job_id"])["status"], "aborted_unverified")

    def test_verify_isolates_check_side_effects(self):
        self.add_check("mutator", "open('new.txt','w').write('tampered')")
        r = self.aborted(checks=("mutator",))
        v = bridge.verify_job(self.cfg, r["job_id"])
        self.assertEqual(v["status"], "aborted_checks_modified_workspace")
        self.assertEqual(v["check_modified_paths"], ["new.txt"])
        self.assertTrue(Path(v["check_changes_patch"]).is_file())

    def test_verify_patch_that_does_not_apply(self):
        r = self.aborted()
        Path(r["patch"]).write_text("diff --git a/x b/x\ngarbage\n")
        v = bridge.verify_job(self.cfg, r["job_id"])
        self.assertEqual(v["status"], "aborted_patch_failed")
        self.assertTrue(v["worktree_removed"])

    def test_verify_keep_worktree(self):
        r = self.aborted(checks=("pass",))
        v = bridge.verify_job(self.cfg, r["job_id"], keep_worktree=True)
        self.assertEqual((Path(v["worktree"]) / "new.txt").read_text(), "part1\n")

    def test_verify_twice_numbers_runs(self):
        r = self.aborted(checks=("pass",))
        a = bridge.verify_job(self.cfg, r["job_id"])
        b = bridge.verify_job(self.cfg, r["job_id"])
        self.assertNotEqual(a["verify_id"], b["verify_id"])
        parent = json.loads((Path(r["job_dir"]) / "result.json").read_text())
        self.assertEqual(len(parent["verifications"]), 2)

    def test_verify_rejects_jobs_that_were_not_aborted(self):
        self.success()
        r = bridge.run_task(self.cfg, self.task)
        with self.assertRaisesRegex(ValueError, "aborted_by"):
            bridge.verify_job(self.cfg, r["job_id"])
        with self.assertRaisesRegex(ValueError, "Invalid job_id"):
            bridge.verify_job(self.cfg, "../" + r["job_id"])

    def test_main_verify_never_exits_0(self):
        r = self.aborted(checks=("pass",))
        cfg_file = self.root / "cfg.json"
        cfg_file.write_text(json.dumps(self.cfg))
        with patch.object(sys, "argv", ["bridge", "--config", str(cfg_file), "verify", r["job_id"]]), \
                patch("sys.stdout", new_callable=__import__("io").StringIO) as out:
            code = bridge.main()
        self.assertEqual(code, 1)
        self.assertEqual(json.loads(out.getvalue())["status"], "aborted_checks_passed")

    # --- continue -------------------------------------------------------

    def test_continue_builds_on_patch_and_stays_cumulative(self):
        r = self.aborted()
        c = bridge.continue_job(self.cfg, r["job_id"])
        self.assertEqual(c["status"], "checks_passed")
        self.assertEqual(self.bob_calls(), 2)
        self.assertEqual(c["base_commit"], r["base_commit"])
        # changes.patch is against base_commit and carries both runs' work.
        cumulative = Path(c["patch"]).read_text()
        self.assertIn("new file mode", cumulative)
        self.assertIn("+part1", cumulative)
        self.assertIn("+part2", cumulative)
        bridge.git(self.repo, "apply", "--check", c["patch"])
        increment = Path(c["increment_patch"]).read_text()
        self.assertIn("+part2", increment)
        self.assertNotIn("+part1", increment)
        # Chain links and cost.
        ch = c["chain"]
        self.assertEqual((ch["root_job"], ch["parent_job"], ch["index"]),
                         (r["job_id"], r["job_id"], 1))
        self.assertEqual(ch["spent_before"], 2.1)
        self.assertEqual(ch["cumulative_cost"], 2.5)
        self.assertEqual(ch["chain_total_cost"], 2.5)
        parent = json.loads((Path(r["job_dir"]) / "result.json").read_text())
        self.assertEqual(parent["chain"]["children"], [c["job_id"]])
        self.assertEqual(parent["chain"]["cumulative_cost"], 2.5)
        self.assertEqual(parent["status"], "execution_failed")
        task = json.loads((Path(c["job_dir"]) / "task.json").read_text())
        self.assertEqual(task["continuation_of"], r["job_id"])

    def test_continuation_prompt_is_reduced(self):
        long_message = "HISTORY-START " + "y" * 5000 + " LAST-WORDS"
        r = self.aborted(last_message=long_message)
        c = bridge.continue_job(self.cfg, r["job_id"])
        prompt = json.loads((Path(c["job_dir"]) / "request.json").read_text())["prompt"]
        self.assertIn("Objective:\nImplement", prompt)
        self.assertIn("Acceptance criteria:\nValidate", prompt)
        self.assertIn("new.txt", prompt)               # files touched / diff --stat
        self.assertIn("complete: FAIL (exit 4)", prompt)
        self.assertIn("need part2", prompt)            # failing check output
        self.assertIn("cost limit", prompt)            # why it stopped
        self.assertIn("LAST-WORDS", prompt)            # tail of last message
        self.assertNotIn("HISTORY-START", prompt)      # ...but not all of it
        self.assertLess(len(prompt), 6000)

    def test_continue_not_needed_when_checks_already_pass(self):
        r = self.aborted(checks=("pass",))
        jobs = self.top_level_jobs()
        c = bridge.continue_job(self.cfg, r["job_id"])
        self.assertEqual(c["status"], "continuation_not_needed")
        self.assertEqual(c["bob_cost"], 0)
        self.assertEqual(self.bob_calls(), 1)
        self.assertEqual(self.top_level_jobs(), jobs)
        forced = bridge.continue_job(self.cfg, r["job_id"], {"force": True})
        self.assertEqual(forced["status"], "checks_passed")
        self.assertEqual(self.bob_calls(), 2)

    def test_continue_reuses_existing_verification(self):
        r = self.aborted()
        bridge.verify_job(self.cfg, r["job_id"])
        c = bridge.continue_job(self.cfg, r["job_id"])
        parent = json.loads((Path(r["job_dir"]) / "result.json").read_text())
        self.assertEqual(len(parent["verifications"]), 1)
        self.assertEqual(c["chain"]["verification"], parent["verifications"][0]["verify_id"])

    def test_max_continuations_defaults_to_one(self):
        r = self.aborted(cont_aborts=True, cont_cost=0.5)
        c = bridge.continue_job(self.cfg, r["job_id"])
        self.assertEqual(c["status"], "execution_failed")
        with self.assertRaisesRegex(ValueError, "max_continuations reached"):
            bridge.continue_job(self.cfg, c["job_id"])
        # Also from the root: fan-out cannot get around the count.
        with self.assertRaisesRegex(ValueError, "max_continuations reached"):
            bridge.continue_job(self.cfg, r["job_id"], {"force": True})
        self.assertEqual(self.bob_calls(), 2)

    def test_second_continuation_is_cumulative_against_base(self):
        self.task["max_continuations"] = 2
        r = self.aborted(cont_aborts=True, cont_cost=0.5)
        c1 = bridge.continue_job(self.cfg, r["job_id"])
        # The fake writes part2 again, then (no longer a first run) the check passes.
        self.fake_bob(f"open({str(self.calls)!r},'a').write('x')\n"
                      "p=pathlib.Path('new.txt')\nassert p.read_text()=='part1\\npart2\\n'\n"
                      "p.write_text('part1\\npart2\\npart3\\n')\n" + self.emit(cost=0.3))
        # part2 already satisfies the check, so without force the bridge would
        # (rightly) answer continuation_not_needed; force exercises the chain.
        c2 = bridge.continue_job(self.cfg, c1["job_id"], {"force": True})
        self.assertEqual(c2["status"], "checks_passed")
        self.assertEqual(c2["chain"]["root_job"], r["job_id"])
        self.assertEqual(c2["chain"]["index"], 2)
        self.assertEqual(c2["chain"]["spent_before"], 2.6)
        self.assertEqual(c2["chain"]["cumulative_cost"], 2.9)
        text = Path(c2["patch"]).read_text()
        for part in ("+part1", "+part2", "+part3"):
            self.assertIn(part, text)

    def test_chain_budget_cuts_this_runs_cap(self):
        self.task["chain_max_cost"] = 2.5
        r = self.aborted()
        c = bridge.continue_job(self.cfg, r["job_id"])
        flags = c["bob_flags"]
        self.assertEqual(float(flags[flags.index("--max-cost") + 1]), 0.4)
        self.assertEqual(c["chain"]["remaining_before"], 0.4)

    def test_chain_budget_exhausted_refuses(self):
        self.task["chain_max_cost"] = 2.15
        r = self.aborted()
        with self.assertRaisesRegex(ValueError, "Chain budget exhausted"):
            bridge.continue_job(self.cfg, r["job_id"])
        self.assertEqual(self.bob_calls(), 1)

    def test_default_chain_cap_for_legacy_tasks(self):
        # Task without chain fields (like the A/B/C jobs): 2 x max_cost, and
        # never above the ceiling (2 x limits.max_cost unless configured).
        r = self.aborted()
        c = bridge.continue_job(self.cfg, r["job_id"])
        self.assertEqual(c["chain"]["chain_max_cost"], 4)
        self.assertEqual(c["chain"]["max_continuations"], 1)

    def test_option_may_lower_but_not_raise_task_limits(self):
        self.task["chain_max_cost"] = 2.5
        r = self.aborted()
        with self.assertRaisesRegex(ValueError, "lower"):
            bridge.continue_job(self.cfg, r["job_id"], {"chain_max_cost": 3})
        with self.assertRaisesRegex(ValueError, "exhausted"):
            bridge.continue_job(self.cfg, r["job_id"], {"chain_max_cost": 2.15})

    def test_chain_fields_validated_when_the_task_runs(self):
        self.success()
        for field, value in (("chain_max_cost", 100), ("chain_max_cost", 1),
                             ("max_continuations", 9), ("max_continuations", 1.5)):
            task = dict(self.task, **{field: value})
            with self.assertRaises(ValueError, msg=f"{field}={value}"):
                bridge.run_task(self.cfg, task)

    def test_max_continuations_zero_forbids_continuing(self):
        self.task["max_continuations"] = 0
        r = self.aborted()
        with self.assertRaisesRegex(ValueError, "max_continuations reached"):
            bridge.continue_job(self.cfg, r["job_id"])

    def test_continue_from_validation_failed_uses_its_check_output(self):
        self.fake_bob(f"open({str(self.calls)!r},'a').write('x')\n"
                      "p=pathlib.Path('new.txt')\n"
                      "if 'Continuation of a previous run' in prompt:\n"
                      "    assert 'need part2' in prompt\n"
                      "    p.write_text('part1\\npart2\\n')\n"
                      "else:\n    p.write_text('part1\\n')\n" + self.emit())
        self.task["checks"] = ["complete"]
        r = bridge.run_task(self.cfg, self.task)
        self.assertEqual(r["status"], "validation_failed")
        c = bridge.continue_job(self.cfg, r["job_id"])
        self.assertEqual(c["status"], "checks_passed")
        self.assertIsNone(c["chain"]["verification"])

    def test_continue_rejects_completed_and_unchanged_jobs(self):
        self.success()
        self.task["checks"] = ["pass"]
        r = bridge.run_task(self.cfg, self.task)
        with self.assertRaisesRegex(ValueError, "continue applies"):
            bridge.continue_job(self.cfg, r["job_id"])
        self.fake_bob(BridgeTests.diag(self.COST_DIAG) + self.emit())
        r = bridge.run_task(self.cfg, self.task)
        with self.assertRaisesRegex(ValueError, "no changes"):
            bridge.continue_job(self.cfg, r["job_id"])

    def test_continue_keeps_clean_source_guard(self):
        r = self.aborted()
        (self.repo / "app.txt").write_text("dirty")
        with self.assertRaisesRegex(ValueError, "clean"):
            bridge.continue_job(self.cfg, r["job_id"])
        self.assertEqual(self.bob_calls(), 1)

    def test_continuation_starts_from_parent_base_even_if_source_moved(self):
        r = self.aborted()
        (self.repo / "later.txt").write_text("later\n")
        bridge.git(self.repo, "add", "-A")
        bridge.git(self.repo, "commit", "-qm", "later")
        c = bridge.continue_job(self.cfg, r["job_id"])
        self.assertEqual(c["base_commit"], r["base_commit"])
        self.assertEqual(c["source_head"], bridge.git(self.repo, "rev-parse", "HEAD"))
        self.assertNotIn("later.txt", Path(c["patch"]).read_text())

    def test_live_chain_lock_blocks_a_second_continue(self):
        r = self.aborted()
        (Path(r["job_dir"]) / "chain.lock").write_text(str(os.getpid()))
        with self.assertRaisesRegex(ValueError, "running"):
            bridge.continue_job(self.cfg, r["job_id"])
        self.assertEqual(self.bob_calls(), 1)

    def test_stale_chain_lock_is_taken_over_and_released(self):
        r = self.aborted()
        dead = subprocess.Popen([sys.executable, "-c", "pass"])
        dead.wait()
        (Path(r["job_dir"]) / "chain.lock").write_text(str(dead.pid))
        c = bridge.continue_job(self.cfg, r["job_id"])
        self.assertEqual(c["status"], "checks_passed")
        self.assertFalse((Path(r["job_dir"]) / "chain.lock").exists())

    def test_parent_patch_that_no_longer_applies_costs_nothing(self):
        # A validation_failed parent skips verify, so run_task hits the bad patch.
        self.fake_bob(f"open({str(self.calls)!r},'a').write('x')\n"
                      "pathlib.Path('new.txt').write_text('part1\\n')\n" + self.emit())
        self.task["checks"] = ["complete"]
        r = bridge.run_task(self.cfg, self.task)
        Path(r["patch"]).write_text("diff --git a/x b/x\ngarbage\n")
        c = bridge.continue_job(self.cfg, r["job_id"])
        self.assertEqual(c["status"], "patch_apply_failed")
        self.assertEqual(c["bob_cost"], 0)
        self.assertTrue(c["worktree_removed"])
        self.assertEqual(self.bob_calls(), 1)
        # It does not use up the chain's single continuation: a second try is
        # not refused for max_continuations (it fails the same way, still free).
        self.assertFalse(bridge.counts_as_continuation(c))
        again = bridge.continue_job(self.cfg, r["job_id"])
        self.assertEqual(again["status"], "patch_apply_failed")
        self.assertEqual(self.bob_calls(), 1)

    def test_main_continue_passes_options(self):
        r = self.aborted()
        cfg_file = self.root / "cfg.json"
        cfg_file.write_text(json.dumps(self.cfg))
        argv = ["bridge", "--config", str(cfg_file), "continue", r["job_id"],
                "--max-cost", "0.3", "--max-turns", "5"]
        with patch.object(sys, "argv", argv), \
                patch("sys.stdout", new_callable=__import__("io").StringIO) as out:
            code = bridge.main()
        res = json.loads(out.getvalue())
        self.assertEqual(code, 0)
        self.assertEqual(res["status"], "checks_passed")
        flags = res["bob_flags"]
        self.assertEqual(flags[flags.index("--max-cost") + 1], "0.3")
        self.assertEqual(flags[flags.index("--max-turns") + 1], "5")
