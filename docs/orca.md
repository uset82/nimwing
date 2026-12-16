# Using Nimwing with Orca

[Orca](https://github.com/stablyai/orca/tree/2d92cb402d2a825323d798b5a3fac80e14e900a0) can coordinate parallel coding work and let you follow an agent from its mobile app. Nimwing runs on the interactive Windows computer with the connected devices. These instructions follow [Orca's MCP configuration](https://github.com/stablyai/orca/blob/2d92cb402d2a825323d798b5a3fac80e14e900a0/docs/site/content/docs/agents/mcp-servers.mdx). Integration inside Orca is unverified.

## One operator, several workers

1. Select the local Windows host in Orca. Keep the PC awake and unlocked while using Nimwing. Pick one agent and workspace to operate devices. Other agents can review code and write tests in parallel.
2. Look under **Settings → MCP servers → In your agents**. If that agent already has a working `nimwing` server, keep its configuration and skip adding a second copy. Moving a server to Orca changes the original agent settings and can affect standalone IDE use.
3. For a new setup, run the following in PowerShell after [installing Nimwing 4](installation.md). To keep a 3.0 installation in place, use the second runtime line instead from a checkout with a working Nimwing 4 virtual environment. The example prints a configuration block without changing IDE settings.

```powershell
$runtime = Join-Path $env:LOCALAPPDATA 'Programs\Nimwing\runtime\python\python.exe'
# $runtime = (Resolve-Path .\.venv\Scripts\python.exe).Path
if (!(Test-Path -LiteralPath $runtime -PathType Leaf)) { throw 'Check the Nimwing runtime path.' }
if ((& $runtime -I -B -m nimwing --version) -ne 'Nimwing 4.1.0') { throw 'Select the 4.1.0 runtime first.' }
@{
  mcpServers = @{
    nimwing = @{
      command = $runtime
      args = @('-I', '-m', 'nimwing', 'mcp')
    }
  }
} | ConvertTo-Json -Depth 5
```

4. Paste the output into **Add a server → Custom server**. Orca defaults to all installed agents. Before starting work, restrict the server to the intended agent and workspace. Exclude future workspaces and disable **Share one process across agents**. Leave Nimwing out of unattended bots and remote runtimes. Check other agents' own configurations separately.
5. Open a fresh chat. Verify the tool list contains 15 `nimwing_*` tools. Ask the selected operator to call `nimwing_status` and confirm version 4.1.0 and the Android and iPhone transport options. A disconnected status is normal before a task.

## Try a supervised task

> Use one operator for Nimwing and give a second worker the test specification only. On my authorized Android phone, connect in dry-run mode and highlight the number 5 in Calculator if it is already open. Stop without tapping. Have the worker check the result against the specification. Return one combined report.

Orca's [coordinator loop](https://github.com/stablyai/orca/blob/2d92cb402d2a825323d798b5a3fac80e14e900a0/src/cli/skills/guides/orchestration/references/coordinator-loop.md) can manage worker dependencies. Give workers only the context they need. Keep phone screenshots, typed data and identifiers out of shared task notes. Orca and your chosen IDE or model can have separate usage costs and data policies.

A chat reply or a remote approval cannot substitute for Nimwing's physical **F8** and local **Resume**. The mobile app can follow work away from your desk. Live device control still requires someone at the Windows host. See [phone setup and limitations](mobile.md).
