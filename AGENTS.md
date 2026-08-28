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
7. Use the Open Platform "agent app" as the Feishu entry for the MVP; do not introduce Aily unless the product direction changes.
8. The human organizer always joins the session as a normal player; the AI agent hosts the game, while the deterministic runtime remains the referee and source of truth.

## MVP success criteria

- Two to six players, including the organizer, opt in by messaging the bot; the organizer enters a theme and content scale, and the AI agent hosts the game.
- The system produces a validated three-act `GamePlan`.
- Participants receive different private role cards.
- At least one player action causes dynamic group creation or membership change.
- At least one player action unlocks a restricted document clue.
- A local timed event updates the shared world-state card.
- The game ends with a generated timeline/ending document and a cleanup action.

## Working conventions

- Keep product and architecture decisions in Markdown under `docs/` when that directory is introduced.
- Do not commit secrets, Feishu app credentials, access tokens, participant IDs, or real workspace content.
- The one-click Open Platform agent-app flow currently cannot be created in a test enterprise. Use a personal production space or a free formal team with consenting test players; verify cross-user group membership before building the game layer.
- Add tests for secrecy boundaries, state transitions, idempotency, and cleanup before expanding narrative features.
- Minimize Codex token usage: batch related checks, cap command output, avoid repeated status reads, and keep progress updates concise without weakening correctness or safety.
- Communicate in cohesive, human-readable prose. Avoid dense bullet dumps, excessive symbols, and fragmented facts; explain the main thread and how ideas relate before listing details.
