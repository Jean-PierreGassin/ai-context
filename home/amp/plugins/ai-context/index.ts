// @amp-agent-mode {"key":"ai-context","label":"ai-context"}
import { spawnSync } from 'node:child_process'
import { readFileSync, writeFileSync } from 'node:fs'
import { homedir } from 'node:os'
import { join } from 'node:path'
import type { PluginAPI, ToolCallEvent, ToolCallResult } from '@ampcode/plugin'
import guard from './guard'
import style from './style'

export const description =
	'Runs the ai-context guard on commands, style checks each edited file, and gives jobs their read-only agent mode.'

const { AI_CONTEXT_ANSWER: answer, AI_CONTEXT_SCHEMA: schema, AI_CONTEXT_WAY: way = '' } = process.env
const readsOnly = way.includes('read')
const reading = ['Read', 'Grep', 'glob', 'view_media', 'shell_command', 'submit_answer']
const onlyReads = join(homedir(), '.agents', 'tools', 'read_only.py')

function judge(event: ToolCallEvent): ToolCallResult {
	if (event.tool === 'submit_answer') {
		return { action: 'allow' }
	}
	const tool_name = event.tool === 'shell_command' ? 'Bash' : 'Read'
	const asked = JSON.stringify({ tool_name, tool_input: event.input, cwd: event.input.workdir ?? process.cwd() })
	const done = spawnSync('python3', ['-B', onlyReads], { input: asked, timeout: 30_000 })
	const output = done.status === 0 ? done.stdout.toString() : ''
	const allowed = output.includes('"allow"')

	return allowed ? { action: 'allow' } : { action: 'reject-and-continue', message: 'Only read. Put it in your answer.' }
}

export default function (amp: PluginAPI) {
	guard(amp)
	style(amp)
	const agent = amp.createAgent({
		model: way.includes('cheap') ? 'anthropic/claude-sonnet-5-5' : 'anthropic/claude-opus-5-5',
		reasoningEffort: way.includes('cheap') ? 'low' : undefined,
		instructions: 'Finish by calling submit_answer once with your whole answer. Start no other agents.',
		tools: readsOnly
			? { include: reading, exclude: ['code_exec', 'tool_search'] }
			: { exclude: ['Task', 'create_thread', 'send_thread_message'] },
	})
	amp.registerAgentMode({ key: 'ai-context', label: 'ai-context', agent: agent.definition })

	if (!answer || !schema) {
		return
	}
	amp.registerTool({
		name: 'submit_answer',
		defer: false,
		description: 'Submit your whole answer. Call it once, at the end.',
		inputSchema: JSON.parse(readFileSync(schema, 'utf8')),
		async execute(input) {
			writeFileSync(answer, JSON.stringify(input))
			return 'Saved. Stop here.'
		},
	})
	if (readsOnly) {
		amp.on('tool.call', async (event) => judge(event))
	}
}
