// Test fixture only: a deterministic local OpenAI-compatible endpoint, no real model.
import { Model, Plugin, Provider } from '@opencode/plugin'
export default Plugin.define({
  id: 'telegram-proto-mock-provider',
  async setup(ctx) {
    const providerID = Provider.ID.make('telegram-proto')
    const modelID = Model.ID.make('mock')
    await ctx.provider.transform(editor => editor.add({
      info: { ...Provider.Info.empty(providerID), name: 'Local prototype fixture', activation: 'enabled', package: '@opencode/ai/providers/openai-compatible', settings: { baseURL: ctx.options.baseURL } },
      models: [{ ...Model.Info.default(providerID, modelID), name: 'Deterministic fixture', capabilities: { ...Model.Info.default(providerID, modelID).capabilities, tools: true } }],
    }))
    await ctx.session.hook('http.request', event => { event.request.headers.set('x-proto-session', event.sessionID) })
    await ctx.session.hook('title', event => { event.result = 'Prototype session' })
  },
})
