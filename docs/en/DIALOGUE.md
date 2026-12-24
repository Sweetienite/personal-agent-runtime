# Ask Antigravity for a second opinion from Codex

Use a separate thread to collect an independent answer, challenge the answer, then ask for a summary that preserves disagreements. Codex chooses each question. PAR holds one official Antigravity CLI process per live thread. It does not connect to an open editor tab.

## Setup on macOS

Use a trusted machine and the signed Antigravity CLI. Run these commands from the source checkout with your virtual environment active. The helper only prints configuration. The CLI checks the signature before use.

```sh
python -m pip install -e .
par init
python examples/dialogue_setup.py --agy "$(command -v agy)"
```

If the binary is outside PATH, pass its absolute path instead. The helper prints **three separate sections**. For a fresh installation, put the first two into the named PAR files. The sample uses human approval for tasks. Existing users should merge only the missing provider and worker entries and keep their profile, approval mode and other workers. Verify that Codex holds the coordinator lease with `par coordinator status`.

1. Run `par provider login antigravity`. Complete the vendor sign-in. If prompted, paste the fresh authorization code into the CLI, then exit with `/exit`. Never send login details to an agent.
2. Run `par health --probe`. Choose an offered model from the Antigravity catalog and replace the placeholder in the worker entry. Repeat the probe if your provider changes model names. The probe can contact vendors via their CLIs. It does not send a model prompt.
3. Add the last section to Codex config.toml or append `"--chat-worker", "agy_chat"` to the existing Codex PAR arguments. Keep a single PAR entry. Reconnect and check for 26 tools, including `chat_models`. Without dialogue the count remains 21. Only add `--chat-save` if local plaintext persistence is acceptable.

## Try one conversation

> Use PAR to get an independent answer about a fictional ferry with 95 minutes and 22 minutes per trip. Ask for a review after adding four minutes between trips. Ask whether four extra minutes restore the original plan. Report any disagreement. Use only these facts, at most three model calls, then close the thread.

The answer changes from four trips to three. Four trips take 100 minutes with three stops. At 99 minutes the schedule is still one minute short. Use `mode=independent` in a **fresh** thread before revealing your view. Use `review` for checking a proposal, `debate` for counterarguments and `synthesize` to distinguish consensus from assumptions. These modes guide the agent, they do not validate its answer.

## Control and limits

- Each new turn can spend account quota. One outstanding turn per bridge, eight turns per thread, eight open threads and sixteen attempts per process. The adapter disables extra AI credits. No automatic model substitution or retries.
- With `background=true`, collect the answer using `chat_poll` or cancel via `chat_close`. The default call blocks the bridge until completion. A CLI turn has a 90 second deadline after preflight. An idle process exits after 180 seconds. The next turn starts a new session with the previous text. Only a warm turn sends just the new question and instructions.
- `chat_read` reads a single message. Closing discards memory. With saving enabled, `chat_save` creates a local **unencrypted** copy. Keep the returned ID private. Restore into a new thread with `chat_restore`. Delete the saved copy separately with `chat_delete`. Restoration does not contact the vendor until you send another turn.
- Do not send credentials, private information or project files. Replies are untrusted. Read the [security boundaries](../SECURITY.md) and [protocol](../specs/MCP_BRIDGE_SPEC.md). The [vendor FAQ](https://antigravity.google/docs/faq/) permits supported calls to the unmodified CLI and prohibits raw model proxying, bypasses and entitlement sharing.
