# M16-B Agent Interaction Reliability and Conversation Surface Design

**Date:** 2026-07-14  
**Scope:** Agent conversation loading, first-message handoff, runtime failure diagnosis, and conversation timeline presentation  
**PRD:** F-012, F-016, F-017, P-010, R-001 through R-004

## 1. Problem Statement

The M16-B workspace has the correct route and persistence foundations, but its
first-use behavior does not communicate the real server state clearly:

- an empty conversation index renders four row-shaped skeletons that can be
  mistaken for real conversations and can remain visible while a request hangs;
- the new-conversation composer waits for both conversation creation and message
  acceptance before navigating, leaving the entry screen visually unchanged;
- a production Agent turn can fail during the initial model-backed skill
  selection even though the HTTP conversation routes and persistence layer work;
- the current live Agent test replaces `select_skill`, so it does not verify the
  first production model operation that failed in the observed conversation;
- the conversation timeline uses an oversized dark user bubble and a full-width
  red error panel, which makes a research workspace read like a generic alert
  dashboard instead of a calm, traceable conversation.

## 2. Chosen Approach

Keep the existing conversation API contract. Add a frontend-only submission
handoff state, improve server-state reconciliation, and make model failures
diagnosable through safe backend error categories. Do not add a combined
create-and-send endpoint in this slice.

This preserves the M15 durability boundary:

```text
create conversation (201)
  -> navigate immediately
  -> submit message (202)
  -> persisted message + turn status
  -> SSE lifecycle/tool/approval/assistant events
  -> persistent API reconciliation
```

The handoff state is temporary UI state, never a second conversation truth
source. A refresh discards it and reconstructs the screen from the backend.

## 3. Conversation Index States

The sidebar uses four explicit states:

1. `loading`: one compact connection plate with a short line animation and
   accessible status text; no fake conversation rows or `C-01` identifiers.
2. `empty`: a stable `C-00` empty state with one new-conversation action.
3. `error`: safe configuration, offline/timeout, or typed API recovery content.
4. `success`: persisted conversation rows only.

Ordinary API requests receive a bounded client timeout. A timeout is presented
as a retryable transport failure without showing the configured URL or raw
browser error. SSE keeps its independent reconnect policy.

## 4. First-Message Handoff

When the user sends from `/agent/new`:

1. The composer immediately enters `creating` and exposes visible status.
2. After the conversation is created, the route changes immediately to the new
   conversation.
3. A Zustand handoff record keyed by conversation ID carries the submitted text,
   idempotency key, and `submitting | accepted | failed` UI status.
4. The conversation timeline renders the handoff as an optimistic user entry
   plus a compact processing indicator.
5. The existing message mutation continues with the same idempotency key.
6. Persisted messages and SSE events replace the handoff; no duplicate user
   entry remains.
7. An HTTP submission failure keeps the text recoverable and provides a retry
   action using the same idempotency key.

An accepted turn may later fail at the model or tool layer. That is a server
turn failure, not an HTTP submission failure, and is rendered from persisted
conversation state.

## 5. Runtime Failure Diagnosis

`ModelGateway` converts provider exceptions into safe categories while logging
only the category and profile ID:

- `MODEL_AUTH_FAILED`
- `MODEL_REQUEST_INVALID`
- `MODEL_NOT_FOUND`
- `MODEL_TIMEOUT`
- `MODEL_UPSTREAM_UNAVAILABLE`
- `MODEL_RESPONSE_INVALID`
- fallback `MODEL_CALL_FAILED`

No provider response body, API key, base URL, stack, or local path is persisted
or returned. `AgentTurnRuntime` stores the safe category on the turn and the
existing conversation read model maps it to actionable, non-secret copy.

Tests must cover the actual `GatewayAgentModelClient.select_skill` contract and
the production runtime failure mapping. The opt-in live lane must stop replacing
`select_skill`; any real call remains gated by the existing live marker and
explicit R-004 approval.

## 6. Conversation Surface

The timeline becomes a centered research reading column instead of a sequence
of wide cards:

- maximum readable content width is constrained independently from the page;
- user messages are compact right-aligned blocks with a pale cobalt treatment,
  not a nearly full-width black bar;
- assistant replies are mostly unboxed editorial content with a small identity
  marker and clear Markdown rhythm;
- tool and approval records remain typed operational cards;
- failures are compact inline recovery notices attached to the turn, not a
  full-width page banner;
- active processing uses a restrained three-dot/line indicator and explicit
  text; animation never acts as the only status signal;
- mobile keeps the same ordering and semantics without horizontal overflow;
- reduced motion replaces drawing/translation with static opacity.

## 7. Test Strategy

Frontend tests cover:

- no row-shaped skeletons during initial loading;
- empty, timeout, typed error, and success sidebar states;
- immediate navigation after conversation creation;
- optimistic handoff, accepted reconciliation, failed retry, and no duplicates;
- processing state visibility before assistant output;
- compact timeline semantics and error recovery action;
- API URL assertions under both configured and relative base URLs.

Backend tests cover:

- safe provider exception categorization;
- skill selection routing and JSON contract;
- runtime persistence of the safe failure code;
- public failure presentation without secret fields;
- the live-lane structure no longer bypasses production skill selection.

The completion gate is focused tests, full frontend tests, TypeScript, lint,
production build, focused backend tests, default backend regression, and browser
QA at desktop/mobile/reduced-motion sizes. A real model probe is performed only
after explicit R-004 approval.

## 8. Non-Goals

- No M16-C ResearchArtifact or Report V3 UI work.
- No M16-D Welcome/WebGL work.
- No generic tool execution endpoint.
- No optimistic approval or assistant completion.
- No exposure of raw tool payloads, provider responses, model configuration
  values, secrets, stack traces, or local paths.
