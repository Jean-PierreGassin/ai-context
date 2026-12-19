import type { PluginAPI } from '@ampcode/plugin'
import guard from './guard'
import lock from './jobs'

export const description = 'Runs the ai-context guard on commands, and keeps a scheduled job thread reading until it hands in.'

export default function (amp: PluginAPI) {
	guard(amp)
	amp.on('tool.call', async (event) => lock(event) ?? { action: 'allow' })
}
