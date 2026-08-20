# Project Instructions

## Product direction

- Project name: FeishuARG（工作名：飞书异界）
- Positioning: a workspace-native alternate reality game compiler, not a generic chatbot or ordinary AI murder-mystery bot.
- Core promise: one prompt compiles a temporary multiplayer world from native Feishu resources.

## Non-negotiable design principles

1. The deterministic runtime owns game truth; the language model never directly mutates authoritative state.
2. The model generates narrative, NPC dialogue, pacing, hints, and a proposed `GamePlan`; code validates every transition.
3. No game secret may be inferred from or mixed with participants' real private work data.
4. Every participant must opt in before being invited or receiving game content.
5. All created Feishu resources must be tagged with a game session ID and support explicit cleanup.
6. Build the smallest end-to-end demo before adding additional genres or modules.

## MVP success criteria

- A host enters a theme, duration, and 3-6 participants.
- The system produces a validated three-act `GamePlan`.
- Participants receive different private role cards.
- At least one player action causes dynamic group creation or membership change.
- At least one player action unlocks a restricted document clue.
- A timed event updates the shared world-state card.
- The game ends with a generated timeline/ending document and a cleanup action.

## Working conventions

- Keep product and architecture decisions in Markdown under `docs/` when that directory is introduced.
- Do not commit secrets, Feishu app credentials, access tokens, participant IDs, or real workspace content.
- Prefer a test tenant and synthetic players for development and demos.
- Add tests for secrecy boundaries, state transitions, idempotency, and cleanup before expanding narrative features.

