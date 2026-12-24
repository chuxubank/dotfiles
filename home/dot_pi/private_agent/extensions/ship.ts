import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";

export default function shipExtension(pi: ExtensionAPI) {
	pi.registerCommand("ship", {
		description: "Commit staged changes and push the current branch (git llm ship)",
		handler: async (args, ctx) => {
			const extra = args
				.trim()
				.split(/\s+/)
				.filter(Boolean);
			const result = await pi.exec("git", ["llm", "ship", ...extra], { cwd: ctx.cwd });
			const output = [result.stdout.trim(), result.stderr.trim()].filter(Boolean).join("\n");
			ctx.ui.notify(
				output || `git llm ship exited with code ${result.code}`,
				result.code === 0 ? "info" : "error",
			);
		},
	});
}
