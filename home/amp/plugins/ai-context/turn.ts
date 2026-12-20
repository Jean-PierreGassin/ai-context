import { spawn } from 'node:child_process'
import { homedir } from 'node:os'
import { join } from 'node:path'
import type { PluginAPI } from '@ampcode/plugin'

const harness = join(homedir(), '.agents', 'tools', 'harness.py')
const timeout = 60_000
const marker = 'Before you finish, fix what your changes caused:'

function check(): Promise<string> {
	const child = spawn('python3', ['-B', harness, 'amp', 'turn'], { detached: true, stdio: ['ignore', 'pipe', 'ignore'] })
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
	amp.on('agent.end', async (event) => {
		if (event.status !== 'done' || event.message.startsWith(marker)) {
			return
		}
		const found = await check()
		return found ? { action: 'continue', userMessage: found, maxContinuations: 1 } : undefined
	})
}
