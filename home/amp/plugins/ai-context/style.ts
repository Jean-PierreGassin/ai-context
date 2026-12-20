import { spawn } from 'node:child_process'
import { homedir } from 'node:os'
import { join } from 'node:path'
import type { PluginAPI } from '@ampcode/plugin'

const edited = join(homedir(), '.agents', 'tools', 'commit.py')
const timeout = 20_000

function check(file: string): Promise<string> {
	const child = spawn('python3', ['-B', edited, file], { detached: true, stdio: ['ignore', 'pipe', 'ignore'] })
	const chunks: Buffer[] = []
	child.stdout.on('data', (chunk) => chunks.push(chunk))
	const timer = setTimeout(() => process.kill(-child.pid!, 'SIGKILL'), timeout)

	return new Promise((done) =>
		child.on('close', () => {
			clearTimeout(timer)
			done(Buffer.concat(chunks).toString().trim())
		}),
	)
}

export default function (amp: PluginAPI) {
	amp.on('tool.result', async (event) => {
		const files = event.status === 'done' ? (amp.helpers.filesModifiedByToolCall(event) ?? []) : []
		const found = (await Promise.all(files.map((file) => check(amp.helpers.filePathFromURI(file))))).filter(Boolean)

		if (!found.length) {
			return
		}
		const note = `Fix before the commit check refuses it:\n${found.join('\n')}`
		const output =
			typeof event.output === 'string' ? `${event.output}\n\n${note}` : { ...(event.output as object), styleCheck: note }
		return { status: 'done', output }
	})
}
