export default ({ exec }) => ({
  name: "ship",
  description: "Commit staged changes and push the current branch (git llm ship)",
  async execute(args, { cwd, signal, ui }) {
    const options = { cwd, signal };
    const result = await exec("git", ["llm", "ship", ...args], options);
    const output = [result.stdout.trim(), result.stderr.trim()].filter(Boolean).join("\n");
    ui.notify(output || `git llm ship exited with code ${result.code}`, result.code === 0 ? "info" : "error");
  },
});
