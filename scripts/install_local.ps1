# One-step Windows PowerShell installer for openfoam-fire-mcp + Antigravity MCP config + Skill
$ErrorActionPreference = "Stop"

$RepoDir = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$WorkspaceDir = if ($env:OPENFOAM_WORKSPACE) { $env:OPENFOAM_WORKSPACE } else { Join-Path $HOME "openfoam-fire-cases" }
$ConfigDir = Join-Path $HOME ".gemini\config"
$McpConfig = Join-Path $ConfigDir "mcp_config.json"
$SkillDest = Join-Path $ConfigDir "skills\openfoam-fire-cfd"

Write-Host "==> Installing openfoam-fire-mcp from: $RepoDir"
New-Item -ItemType Directory -Force -Path $WorkspaceDir, $ConfigDir, $SkillDest | Out-Null

$VenvDir = Join-Path $RepoDir ".venv"
$VenvPy = Join-Path $VenvDir "Scripts\python.exe"

if (Get-Command uv -ErrorAction SilentlyContinue) {
    uv venv $VenvDir
    uv pip install --python $VenvPy -e "$RepoDir[viz]"
} else {
    python -m venv $VenvDir
    & $VenvPy -m pip install --upgrade pip
    & $VenvPy -m pip install -e "$RepoDir[viz]"
}

# Safely merge into %USERPROFILE%\.gemini\config\mcp_config.json
if (Test-Path $McpConfig) {
    $Backup = "$McpConfig.bak.$([DateTimeOffset]::UtcNow.ToUnixTimeSeconds())"
    Copy-Item $McpConfig $Backup
    Write-Host "==> Backed up existing mcp_config.json to: $Backup"
    $Data = Get-Content $McpConfig -Raw | ConvertFrom-Json
} else {
    $Data = [PSCustomObject]@{}
}

if (-not ($Data.PSObject.Properties.Name -contains "mcpServers")) {
    $Data | Add-Member -NotePropertyName "mcpServers" -NotePropertyValue ([PSCustomObject]@{})
}

$ServerEntry = [PSCustomObject]@{
    command = $VenvPy
    args    = @("-m", "openfoam_fire_mcp.server")
    env     = [PSCustomObject]@{
        OPENFOAM_MODE         = "docker"
        OPENFOAM_WORKSPACE    = $WorkspaceDir
        OPENFOAM_DOCKER_IMAGE = "opencfd/openfoam-default"
    }
}

if ($Data.mcpServers.PSObject.Properties.Name -contains "openfoam-fire") {
    $Data.mcpServers."openfoam-fire" = $ServerEntry
} else {
    $Data.mcpServers | Add-Member -NotePropertyName "openfoam-fire" -NotePropertyValue $ServerEntry
}

$Data | ConvertTo-Json -Depth 10 | Set-Content -Path $McpConfig -Encoding UTF8
Write-Host "==> Updated Antigravity MCP config: $McpConfig"

Copy-Item (Join-Path $RepoDir "antigravity-skill\SKILL.md") (Join-Path $SkillDest "SKILL.md") -Force
Write-Host "==> Installed Antigravity skill to: $SkillDest\SKILL.md"

Write-Host ""
Write-Host "Setup complete! Next steps:"
Write-Host "  1. Start Docker Desktop and run: docker pull opencfd/openfoam-default"
Write-Host "     (Or run scripts/install_local.sh inside WSL2 if using native Linux OpenFOAM in WSL2)"
Write-Host "  2. Reload MCP servers in Antigravity: Additional Options (...) > MCP Servers"
Write-Host "  3. Ask Antigravity to check your OpenFOAM environment and run a Jet, Flash, or Pool Fire case!"
