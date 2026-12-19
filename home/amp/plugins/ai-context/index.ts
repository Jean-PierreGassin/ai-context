import type { PluginAPI, ToolCallEvent } from '@ampcode/plugin'
import guard from './guard'
import lock from './jobs'

export const description = 'Runs the ai-context guard on commands, and keeps a scheduled job thread reading until it hands in.'

type Handler = (event: ToolCallEvent, ctx: unknown) => unknown

export default function (amp: PluginAPI) {
	const on = (name: string, handler: Handler) =>
		amp.on(name as 'tool.call', (name === 'tool.call' ? async (event, ctx) => lock(event) ?? handler(event, ctx) : handler) as never)
	guard(new Proxy(amp, { get: (target, key) => (key === 'on' ? on : Reflect.get(target, key)) }))
}
