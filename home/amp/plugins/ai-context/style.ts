import { spawnSync } from 'node:child_process'
import { homedir } from 'node:os'
import { join } from 'node:path'
import type { PluginAPI } from '@ampcode/plugin'

const edited = join(homedir(), '.agents', 'tools', 'commit.py')
const timeout = 20_000

export default function (amp: PluginAPI) {
	amp.on('tool.result', async (event) => {
		const files = event.status === 'done' ? (amp.helpers.filesModifiedByToolCall(event) ?? []) : []
		const checked = files.map((file) => spawnSync('python3', ['-B', edited, amp.helpers.filePathFromURI(file)], { timeout }))
		const found = checked.map((done) => done.stdout?.toString().trim()).filter(Boolean)

		if (!found.length) {
			return
		}
		const note = `Fix before the commit check refuses it:\n${found.join('\n')}`
		const output = typeof event.output === 'string' ? `${event.output}\n\n${note}` : { ...(event.output as object), styleCheck: note }
		return { status: 'done', output }
	})
}
