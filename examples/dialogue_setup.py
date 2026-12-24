"""Print a minimal PAR and Codex configuration. Never edits files or calls a model."""
import argparse
import json
from pathlib import Path
import re
import sys

from par.paths import default_data_dir


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--agy", type=Path, required=True, help="absolute path to the signed Antigravity CLI")
    parser.add_argument("--model", default="<RUN-TIME-VERIFIED-SLUG>", help="slug from par health --probe")
    args = parser.parse_args()
    if not args.agy.is_absolute() or not args.agy.is_file():
        parser.error("--agy must name an existing file by absolute path")
    if args.model != parser.get_default("model") and not re.fullmatch("[a-zA-Z0-9._:-]{1,100}", args.model):
        parser.error("invalid model")
    data = default_data_dir()
    print(f"""# {data}/config/providers.toml
schema_version = 1
[providers.antigravity]
kind = "antigravity"
enabled = true
executable = {json.dumps(str(args.agy), ensure_ascii=False)}

# {data}/config/profiles.toml
schema_version = 1
active_profile = "dialogue"
[profiles.dialogue]
coordinator = "codex"
default_worker = "agy_chat"
approval_mode = "human_only"
[workers.agy_chat]
provider = "antigravity"
model = "{args.model}"
capabilities = ["read"]

# Codex config.toml
[mcp_servers.par]
command = {json.dumps(sys.executable, ensure_ascii=False)}
args = {json.dumps(["-B", "-m", "par", "mcp", "serve", "--data-dir", str(data), "--coordinator", "codex", "--chat-worker", "agy_chat"], ensure_ascii=False)}
tool_timeout_sec = 180""")


if __name__ == "__main__":
    main()
