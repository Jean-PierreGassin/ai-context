import { spawnSync } from 'node:child_process'
import { homedir } from 'node:os'
import { join } from 'node:path'
import type { PluginAPI } from '@ampcode/plugin'

export const description = 'Runs the ai-context guard on every shell command and pull request tool.'

const guard = join(homedir(), '.agents', 'tools', 'guard.py')
const opensRequest = /^mcp__.*(create|update|merge|ready).*(pull|merge)_request/

export default function (amp: PluginAPI) {
	amp.on('tool.call', async (event, ctx) => {
		if (String(event.input.path ?? '').endsWith('/.config/agents/style-allowed')) {
			return { action: 'reject-and-continue', message: 'Only the user keeps a style finding: run style.py allow.' }
		}
		const shell = amp.helpers.shellCommandFromToolCall(event)
		if (!shell && !opensRequest.test(event.tool)) {
			return { action: 'allow' }
		}

		const root = amp.system.workspaceRoot
		const cwd = String(
			shell?.dir || event.input.workdir || event.input.cwd || (root ? amp.helpers.filePathFromURI(root) : process.cwd()),
		)
		const asked = JSON.stringify({ tool_name: event.tool, tool_input: { command: shell?.command ?? '' }, cwd })
		const done = spawnSync('python3', ['-B', guard, 'amp'], { input: asked, timeout: 60_000 })
		if (done.status !== 0) {
			return { action: 'reject-and-continue', message: 'The guard is broken. Ask the user.' }
		}

		const output = done.stdout.toString().trim()
		const { permissionDecision: decision, permissionDecisionReason: reason } = output
			? JSON.parse(output).hookSpecificOutput
			: { permissionDecision: 'allow', permissionDecisionReason: '' }
		if (decision !== 'ask') {
			return decision === 'deny' ? { action: 'reject-and-continue', message: reason } : { action: 'allow' }
		}

		try {
			const message = `${reason}\n\n\`\`\`sh\n${shell?.command ?? event.tool}\n\`\`\``
			const yes = await ctx.ui.confirm({ title: 'Run this command?', message, requireHuman: true })
			return yes ? { action: 'allow' } : { action: 'reject-and-continue', message: 'The user said no.' }
		} catch (error) {
			if (!amp.helpers.isPluginUINotAvailableError(error)) {
				throw error
			}

			return { action: 'reject-and-continue', message: `${reason} Give the user the exact command to run.` }
		}
	})
}
