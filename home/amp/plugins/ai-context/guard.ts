import { spawnSync } from 'node:child_process'
import { homedir } from 'node:os'
import { join } from 'node:path'
import type { PluginAPI } from '@ampcode/plugin'

const guard = join(homedir(), '.agents', 'tools', 'guard.py')
const opensRequest = /^mcp__.*(create|update|merge|ready).*(pull|merge)_request/

type Verdict = { action: 'allow' } | { action: 'reject-and-continue'; message: string }
type Asker = { ui: { confirm(options: object): Promise<boolean> } }

async function settle(amp: PluginAPI, ctx: Asker, decision: string, reason: string, shown: string): Promise<Verdict> {
	if (decision !== 'ask') {
		return decision === 'deny' ? { action: 'reject-and-continue', message: reason } : { action: 'allow' }
	}

	try {
		const message = `${reason}\n\n\`\`\`sh\n${shown}\n\`\`\``
		const yes = await ctx.ui.confirm({ title: 'Run this command?', message, requireHuman: true })
		return yes ? { action: 'allow' } : { action: 'reject-and-continue', message: 'The user said no.' }
	} catch (error) {
		if (!amp.helpers.isPluginUINotAvailableError(error)) {
			throw error
		}

		return { action: 'reject-and-continue', message: `${reason} Give the user the exact command to run.` }
	}
}

export default function (amp: PluginAPI) {
	amp.on('tool.call', async (event, ctx) => {
		const shell = amp.helpers.shellCommandFromToolCall(event)

		if (!shell && !opensRequest.test(event.tool)) {
			return { action: 'allow' }
		}

		const root = amp.system.workspaceRoot
		const cwd = String(
			shell?.dir || event.input.workdir || event.input.cwd || (root ? amp.helpers.filePathFromURI(root) : process.cwd()),
		)
		const command = { command: shell?.command ?? '' }
		const asked = JSON.stringify({ tool_name: event.tool, tool_input: command, cwd, session_id: event.thread?.id })
		const done = spawnSync('python3', ['-B', guard, 'amp'], { input: asked, timeout: 60_000 })

		if (done.status !== 0) {
			const why = done.error?.message ?? (done.signal ? `killed by ${done.signal}` : `exit ${done.status}`)
			const tail = String(done.stderr ?? '').slice(-2000)
			return { action: 'reject-and-continue', message: `The guard is broken (${why}). Ask the user.\n\n${tail}` }
		}

		const output = done.stdout.toString().trim()
		const { permissionDecision: decision, permissionDecisionReason: reason } = output
			? JSON.parse(output).hookSpecificOutput
			: { permissionDecision: 'allow', permissionDecisionReason: '' }

		return settle(amp, ctx, decision, reason, shell?.command ?? event.tool)
	})
}
