export default ({ exec }) => ({
  name: "ship",
  description: "Commit and push (--all to stage everything, --staged to skip prompts)",
  async execute(args, { cwd, signal, ui, hasUI }) {
    const options = { cwd, signal };
    const command = ["llm", "ship", ...args];
    if (hasUI) command.push("--agent-ui");
    let result = await exec("git", command, options);
    const request = /^git-llm-confirm ([a-f0-9]{64})$/.exec(result.stdout.trim());
    if (hasUI && result.code === 3 && request) {
      if (!await ui.confirm("Stage all listed changes, commit and push?", result.stderr.trim())) return;
      result = await exec("git", [...command, "--confirmed-status", request[1]], options);
    }
    const output = [result.stdout.trim(), result.stderr.trim()].filter(Boolean).join("\n");
    ui.notify(output || `git llm ship exited with code ${result.code}`, result.code === 0 ? "info" : "error");
  },
});
