import json
from pathlib import Path
from unittest.mock import patch

from par.mcp.chat import ChatTools
from par.mcp.tools import Tools, UnknownTool
from tests import agy_samples as samples
from tests.unit.test_agy_kernel import AgyWorld, healthy


class Dialogue(AgyWorld):
    def setUp(self):
        super().setUp()
        self.fake.configure(stream=True)
        self.enterContext(patch.object(self.kernel, "coordinator_lease", return_value={"coordinator": "codex"}))
        self.tools = ChatTools(self.kernel, "w_agy")
        self.addCleanup(self.tools.shutdown)

    def send(self, message="hello", turn=1, thread="test", **extra):
        return self.tools.call("chat_turn", dict(message=message, turn=turn, thread=thread, **extra))

    def read(self, result):
        self.assertFalse(result["isError"], result)
        return json.loads(result["content"][0]["text"])

    def test_replay_without_workspace_and_no_duplicate_billing(self):
        before = self.project_digest()
        self.play(healthy("蓝灯"))
        self.assertEqual(self.read(self.send("编号37"))["reply"], "蓝灯")
        self.assertTrue(self.read(self.send("编号37"))["cached"])
        self.assertTrue(self.send("other")["isError"])
        self.play(healthy("蓝灯37"))
        self.assertTrue(self.read(self.send("合并", 2))["native_reuse"])
        self.assertEqual(len(self.fake.runs()), 2)
        call = self.last_run()
        self.assertEqual(self.fake.runs()[0]["cwd"], call["cwd"])
        self.assertNotIn("蓝灯", call["stdin"])
        self.assertIn("合并", call["stdin"])
        self.assertEqual(call["home_settings"]["toolPermission"], "strict")
        self.assertEqual(before, self.project_digest())
        self.assertNotIn("蓝灯", str(self.kernel.store.events()))
        self.read(self.send(thread="other"))
        self.assertNotIn("蓝灯", self.last_run()["stdin"])
        self.read(self.tools.call("chat_close", {"thread": "test"}))
        self.assertTrue(self.send()["isError"])
        self.assertNotIn("test", self.tools.history)
        self.assertFalse(Path(call["cwd"]).exists())

    def test_invalid_calls_never_spawn(self):
        for args in ({"turn": True}, {"turn": 2}, {"turn": 9}, {"worker": "x"}, {"thread": "../x"},
                     {"message": "/private/tmp/x"}, {"message": ""}, {"message": "a"*4001}, {"message": "a\x00b"}):
            self.assertTrue(self.send(**args)["isError"], args)
        with patch.object(self.kernel, "coordinator_lease", return_value={"coordinator": "other"}):
            self.assertTrue(self.send()["isError"])
        self.tools.worker = "w_code"
        self.assertTrue(self.send()["isError"])
        self.tools.worker = "w_agy"
        self.tools.remaining = 0
        self.assertTrue(self.send()["isError"])
        self.assertFalse(self.fake.runs())

    def test_opt_in_and_inspection(self):
        with self.assertRaises(UnknownTool):
            Tools(self.kernel, "codex").call("chat_turn", {})
        self.assertIn("chat_turn", [item["name"] for item in self.tools.list_tools()])
        with patch.object(self.kernel, "inspection_only", True):
            self.assertNotIn("chat_turn", [item["name"] for item in self.tools.list_tools()])
            with self.assertRaises(UnknownTool):
                self.send()

    def test_untrusted_results_do_not_advance_history(self):
        self.play(healthy(), permission_mode="always-proceed")
        self.assertTrue(self.send()["isError"])
        self.play(healthy("answer", samples.tool("run_command")), permission_mode="strict")
        self.assertTrue(self.send()["isError"])
        self.play(healthy("a"*4100))
        self.assertTrue(self.send()["isError"])
        self.assertEqual(self.tools.history, {})
        self.assertEqual(len(self.fake.runs()), 3)
        self.assertEqual(self.tools.remaining, 13)

    def test_snapshot_restore_reads_and_deletes_only_own_private_files(self):
        with self.assertRaises(UnknownTool):
            self.tools.call("chat_save", {"thread": "test"})
        tool = ChatTools(self.kernel, "w_agy", saving=True)
        self.addCleanup(tool.shutdown)
        self.play(healthy("blue"))
        self.read(tool.call("chat_turn", dict(thread="one", turn=1, message="color", mode="independent")))
        token = self.read(tool.call("chat_save", {"thread": "one"}))["snapshot"]
        path = self.kernel.data_dir / ("dialogue-" + token + ".json")
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        tool.shutdown()
        second = ChatTools(self.kernel, "w_agy", saving=True)
        self.addCleanup(second.shutdown)
        restore = dict(thread="two", snapshot=token)
        path.chmod(0o644)
        self.assertTrue(second.call("chat_restore", restore)["isError"])
        path.chmod(0o600)
        self.read(second.call("chat_restore", restore))
        self.assertEqual(self.read(second.call("chat_read", dict(thread="two", turn=1)))["message"]["text"], "blue")
        self.read(second.call("chat_delete", dict(snapshot=token)))
        self.assertFalse(path.exists())
        path.symlink_to(self.kernel.data_dir / "missing")
        self.assertTrue(second.call("chat_delete", dict(snapshot=token))["isError"])
        self.assertTrue(path.is_symlink())
        self.assertFalse(self.read(second.call("chat_turn", dict(thread="two", turn=2, message="why", mode="review")))["native_reuse"])
        self.assertIn("blue", self.last_run()["stdin"])
        self.assertIn("Cross-check", self.last_run()["stdin"])

    def test_background_and_cancel(self):
        self.play(healthy("reply"))
        self.read(self.send(background=True))
        self.tools.pending.future.result(timeout=5)
        self.assertEqual(self.read(self.tools.call("chat_poll", {"thread": "test"}))["reply"], "reply")
        self.play([{"$sleep": 8}])
        self.read(self.send(turn=2, background=True))
        self.assertTrue(self.send(turn=2)["isError"])
        self.read(self.tools.call("chat_close", {"thread": "test"}))
        self.assertFalse(self.tools.pending)
        self.assertFalse(Path(self.last_run()["cwd"]).exists())

    def test_timeout_cold_resume_and_models(self):
        self.assertIn("models", self.read(self.tools.call("chat_models", {})))
        self.play(healthy("first"))
        self.read(self.send())
        self.tools.sessions["test"].close()
        self.assertFalse(self.read(self.send("again", 2))["native_reuse"])
        self.assertIn("first", self.last_run()["stdin"])
        self.assertTrue(self.send("wrong", 3, mode="independent")["isError"])
        self.play([{"$sleep": 8}])
        with patch("par.execution.dialogue.TURN_SECONDS", 0.2):
            self.assertIn("timed out", str(self.send(turn=3)))
        self.assertEqual(len(self.tools.history["test"]), 4)
        self.assertFalse(Path(self.last_run()["cwd"]).exists())

    def test_private_process_group_and_turn_identity(self):
        import os
        self.play(healthy("first"))
        self.read(self.send())
        proc = self.tools.sessions["test"].proc
        self.assertEqual(os.getpgid(proc.pid), proc.pid)
        self.assertFalse(os.get_blocking(proc.stdin.fileno()))
        wrong = samples.result("wrong session")
        wrong["result"]["conversation_id"] = "unrelated"
        self.play([wrong])
        self.assertTrue(self.send("next", 2)["isError"])
        self.assertIsNotNone(proc.poll())
        self.assertEqual(len(self.tools.history["test"]), 2)
