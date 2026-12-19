import { spawnSync } from 'node:child_process'
import { readFileSync } from 'node:fs'
import { homedir } from 'node:os'
import { join } from 'node:path'
import type { ToolCallEvent, ToolCallResult } from '@ampcode/plugin'

const onlyReads = join(homedir(), '.agents', 'tools', 'read_only.py')
const reading = join(process.env.XDG_STATE_HOME || join(homedir(), '.local', 'state'), 'agents', 'jobs', 'reading')
const asRead: Record<string, string> = { Read: 'Read', Grep: 'Grep', glob: 'Glob', view_media: 'Read', shell_command: 'Bash' }
const runJob = ['~', homedir()].map((home) => `python3 ${home}/.agents/tools/run_job.py `)
const restart = /^[\w-]+(?=.* --prompt( |$))( --(draft|prompt|budget [\d.]+))+$/

function restarts(command: string): boolean {
	const prefix = runJob.find((start) => command.startsWith(start))

	return prefix !== undefined && restart.test(command.slice(prefix.length))
}

function jobOf(thread: string | undefined): { answer: string; finish: string } | undefined {
	try {
		return JSON.parse(readFileSync(join(reading, `${thread}.json`), 'utf8'))
	} catch {
		return undefined
	}
}

export default function lock(event: ToolCallEvent): ToolCallResult | undefined {
	const job = jobOf(event.thread?.id)
	const command = event.tool === 'shell_command' ? String(event.input.command).trim() : undefined

	if (
		!job ||
		command === job.finish ||
		(event.tool === 'create_file' && event.input.path === job.answer) ||
		event.tool === 'Task' ||
		restarts(command ?? '')
	) {
		return undefined
	}

	const asked = JSON.stringify({
		tool_name: asRead[event.tool] ?? event.tool,
		tool_input: event.input,
		cwd: event.input.workdir ?? process.cwd(),
	})
	const done = spawnSync('python3', ['-B', onlyReads], { input: asked, timeout: 30_000 })
	const allowed = done.status === 0 && done.stdout.toString().includes('"allow"')

	return allowed ? undefined : { action: 'reject-and-continue', message: 'Only read until you hand in.' }
}
