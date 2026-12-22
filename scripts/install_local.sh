#!/usr/bin/env bash
set -euo pipefail

# One-step local installer for openfoam-fire-mcp + Antigravity MCP config + Skill
REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
WORKSPACE_DIR="${OPENFOAM_WORKSPACE:-$HOME/openfoam-fire-cases}"
CONFIG_DIR="$HOME/.gemini/config"
MCP_CONFIG="$CONFIG_DIR/mcp_config.json"
SKILL_DEST="$CONFIG_DIR/skills/openfoam-fire-cfd"

echo "==> Installing openfoam-fire-mcp from: $REPO_DIR"
mkdir -p "$WORKSPACE_DIR" "$CONFIG_DIR" "$SKILL_DEST"

# 1. Create virtualenv and install package
if command -v uv >/dev/null 2>&1; then
    uv venv "$REPO_DIR/.venv"
    uv pip install --python "$REPO_DIR/.venv/bin/python" -e "$REPO_DIR[viz]"
else
    python3 -m venv "$REPO_DIR/.venv"
    "$REPO_DIR/.venv/bin/pip" install --upgrade pip
    "$REPO_DIR/.venv/bin/pip" install -e "$REPO_DIR[viz]"
fi

# 2. Detect OpenFOAM bashrc if present
FOUND_BASHRC=""
for cand in /usr/lib/openfoam/openfoam*/etc/bashrc /opt/openfoam*/etc/bashrc /usr/share/openfoam/etc/bashrc; do
    if [ -f "$cand" ]; then
        FOUND_BASHRC="$cand"
        break
    fi
done

# 3. Merge into ~/.gemini/config/mcp_config.json safely
"$REPO_DIR/.venv/bin/python" - <<PYEOF
import json, pathlib, shutil, time

cfg_path = pathlib.Path("$MCP_CONFIG")
if cfg_path.is_file():
    backup = cfg_path.with_suffix(f".json.bak.{int(time.time())}")
    shutil.copy2(cfg_path, backup)
    print(f"==> Backed up existing mcp_config.json to: {backup}")
    data = json.loads(cfg_path.read_text(encoding="utf-8"))
else:
    data = {}

data.setdefault("mcpServers", {})
env = {
    "OPENFOAM_MODE": "auto",
    "OPENFOAM_WORKSPACE": "$WORKSPACE_DIR",
    "OPENFOAM_DOCKER_IMAGE": "opencfd/openfoam-default",
}
if "$FOUND_BASHRC":
    env["OPENFOAM_BASHRC"] = "$FOUND_BASHRC"

data["mcpServers"]["openfoam-fire"] = {
    "command": "$REPO_DIR/.venv/bin/python",
    "args": ["-m", "openfoam_fire_mcp.server"],
    "env": env,
}

cfg_path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
print(f"==> Updated Antigravity MCP config: {cfg_path}")
PYEOF

# 4. Install companion Antigravity skill
cp "$REPO_DIR/antigravity-skill/SKILL.md" "$SKILL_DEST/SKILL.md"
echo "==> Installed Antigravity skill to: $SKILL_DEST/SKILL.md"

echo ""
echo "Setup complete! Next steps:"
echo "  1. Ensure OpenFOAM is installed locally OR pull Docker image: docker pull opencfd/openfoam-default"
echo "  2. Restart Antigravity (or reload MCP servers via Additional Options (...) > MCP Servers)"
echo "  3. Ask Antigravity: 'Check my OpenFOAM environment and run a methane pool fire simulation'"
