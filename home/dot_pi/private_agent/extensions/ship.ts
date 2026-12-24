import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";

export default function shipExtension(pi: ExtensionAPI) {
	pi.registerCommand("ship", {
		description: "Commit and push (--all to stage everything, --staged to skip prompts)",
		handler: async (args, ctx) => {
			const extra = args
				.trim()
				.split(/\s+/)
				.filter(Boolean);
			const command = ["llm", "ship", ...extra];
			if (ctx.hasUI) command.push("--agent-ui");
			const options = { cwd: ctx.cwd };
			let result = await pi.exec("git", command, options);
			const request = /^git-llm-confirm ([a-f0-9]{64})$/.exec(result.stdout.trim());
			if (ctx.hasUI && result.code === 3 && request) {
				if (!await ctx.ui.confirm("Stage all listed changes, commit and push?", result.stderr.trim())) return;
				result = await pi.exec("git", [...command, "--confirmed-status", request[1]], options);
			}
			const output = [result.stdout.trim(), result.stderr.trim()].filter(Boolean).join("\n");
			ctx.ui.notify(
				output || `git llm ship exited with code ${result.code}`,
				result.code === 0 ? "info" : "error",
			);
		},
	});
}
