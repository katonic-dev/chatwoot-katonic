# Chatwoot to Katonic relay

Let an agent built on [Katonic](https://www.katonic.ai) answer the conversations that reach your [Chatwoot](https://www.chatwoot.com) inbox, on WhatsApp, the website chat widget, email or any other channel Chatwoot connects, and hand the conversation to a person when it should.

Chatwoot owns the channels and the inbox. Katonic owns the agent: its model, tools, knowledge and guardrails all run on your Katonic platform, on your own infrastructure. This small service is the bridge, using Chatwoot's [Agent Bot](https://www.chatwoot.com/hc/user-guide/articles/1677497472-how-to-use-agent-bots) mechanism.

> **Status.** Unit tested, and run end to end against a live Katonic platform and a self-hosted Chatwoot 4.20.3 through a website chat inbox and an API inbox: replies, memory per conversation, the handoff phrase, handoff when Katonic refuses the call, and the signature check. Not yet run with a WhatsApp or email inbox or with Chatwoot's hosted service, and the Docker image has not been built by us on a server.

## What it does

- Receives Chatwoot Agent Bot events on `POST /webhook`.
- Answers only new messages from the contact, and only while the conversation is in bot status (`pending`). It ignores outgoing messages, private notes, messages from agents or bots, and conversations a person has taken.
- Sends each message to the Katonic agent you name and posts the answer in the same conversation.
- Keeps one Katonic conversation per Chatwoot conversation, so the agent remembers earlier messages. The map lives in memory, and in a small SQLite file if you set `SESSION_DB`, so a restart keeps context. When a conversation is resolved its Katonic conversation is dropped.
- Hands off to a person when the contact asks for one (the word `human` by default) or when Katonic cannot answer: it posts a short notice and sets the conversation to `open`, so it appears in your agents' queue.

## How it works

```
WhatsApp / web chat / email -> Chatwoot -> Agent Bot webhook -> this relay -> Katonic public API -> your agent
                               Chatwoot <- messages API      <- this relay <-
```

For each contact message the relay makes one call:

```
POST {KATONIC_URL}/public/v1/chat
Authorization: Bearer <Katonic API key>

{"agent_id": "<agent id>",
 "messages": [{"role": "user", "content": "<the contact's message>"}],
 "session_id": "<kept per Chatwoot conversation>"}
```

and posts the answer with the bot's token:

```
POST {CHATWOOT_URL}/api/v1/accounts/{account_id}/conversations/{conversation_id}/messages
api_access_token: <Agent Bot token>
{"content": "<answer>", "message_type": "outgoing", "private": false}
```

To hand off it calls `POST .../conversations/{conversation_id}/toggle_status` with `{"status": "open"}`.

Chatwoot waits only about 5 seconds for a bot's webhook, and opens the conversation to people if the call fails. An agent can take longer, so the relay answers the webhook at once and posts the reply when Katonic has finished.

## Before you start

| You need | Where to get it |
|---|---|
| Chatwoot, self-hosted or cloud, with admin access | [chatwoot.com](https://www.chatwoot.com) |
| A published agent on Katonic, and its ID | Katonic Studio, the agent's page |
| A Katonic API key with the **Chat** scope | Katonic Developer Hub, API keys |
| A place to run the relay that Chatwoot can reach over HTTPS, and that can reach Katonic | Any container host |

## Set it up

1. **Run the relay.** Copy `.env.example` to `.env`, fill it in, then:
   ```
   docker build -t chatwoot-katonic .
   docker run -d --env-file .env -p 8080:8080 -v chatwoot-katonic:/data chatwoot-katonic
   ```
   Or without Docker: `pip install -r requirements.txt` then `python -m relay.app`. Put it behind HTTPS.
2. **Create the Agent Bot in Chatwoot.** Settings, Bots, **Add Bot**. Give it a name and avatar, and set the webhook URL to `https://<your relay>/webhook/<WEBHOOK_SECRET>`. Copy the bot's **access token** into `CHATWOOT_BOT_TOKEN`, and the bot's secret into `CHATWOOT_SIGNING_SECRET` if your Chatwoot shows one. Restart the relay.
   On older self-hosted Chatwoot releases without the Bots screen, create the bot with the Agent Bots API (`POST /api/v1/accounts/{account_id}/agent_bots` with `name` and `outgoing_url`) or the platform API, as in [Chatwoot's Rasa demo](https://github.com/chatwoot/rasa-agent-bot-demo).
3. **Connect it to an inbox.** Open the inbox's settings, **Bot Configuration**, choose the bot, **Save**. New conversations in that inbox now start in `pending` and reach the relay.
4. Send a test message from the inbox's channel (the website widget is quickest).

Agents can hand a conversation back to the bot by setting its status to `pending` again.

## Settings

| Variable | Meaning | Default |
|---|---|---|
| `KATONIC_URL` | Address of your Katonic platform, for example `https://katonic.example.com` | required |
| `KATONIC_API_KEY` | Katonic key with the Chat scope | required |
| `KATONIC_AGENT_ID` | ID of the published Katonic agent that should answer | required |
| `KATONIC_TIMEOUT` | Seconds to wait for the agent | `120` |
| `KATONIC_VERIFY_TLS` | Set `false` only for a test install with a self-signed certificate | `true` |
| `CHATWOOT_URL` | Address of your Chatwoot | required |
| `CHATWOOT_BOT_TOKEN` | The Agent Bot's access token | required |
| `CHATWOOT_TIMEOUT` | Seconds to wait for Chatwoot's API | `15` |
| `WEBHOOK_SECRET` | If set, every webhook must carry it as the last part of the URL path or in an `X-Webhook-Token` header | none |
| `CHATWOOT_SIGNING_SECRET` | If set, the `X-Chatwoot-Signature` HMAC on each webhook is checked (timestamps older than 5 minutes are refused) | none |
| `HANDOFF_PHRASE` | Word or phrase, or a comma-separated list, that sends the contact to a person. Matched as whole words, any case | `human` |
| `HANDOFF_MESSAGE` | Posted when the contact asks for a person | `Connecting you with a member of our team. Please hold on.` |
| `ERROR_MESSAGE` | Posted when Katonic cannot answer, before handing off | `Sorry, I could not answer that. A member of our team will reply shortly.` |
| `TEXT_ONLY_MESSAGE` | Posted when a message has no text (an image or file only) | `I can only read text messages. Please type your question.` |
| `REPLY_STATUSES` | Conversation statuses the bot answers in | `pending` |
| `RESET_ON_RESOLVE` | Start a fresh Katonic conversation after a Chatwoot conversation is resolved | `true` |
| `SESSION_DB` | Path to a SQLite file that keeps the conversation map across restarts; empty keeps it in memory | none (`/data/sessions.db` in `.env.example`) |
| `PORT`, `HOST`, `LOG_LEVEL` | Where it listens, and how much it logs | `8080`, `0.0.0.0`, `INFO` |

## What it does not do yet

- **Text only.** Images, voice notes and files are not passed to Katonic; the contact gets `TEXT_ONLY_MESSAGE`.
- **No streaming.** The answer arrives whole when the agent has finished.
- **One identity.** Every contact reaches Katonic as the owner of the API key. Katonic's per-user access rules and audit see that one identity, not the contact. Give the key's owner access only to what the public may see.
- **One agent per relay.** Run one relay per Katonic agent, each with its own Agent Bot.
- **One process.** The conversation map and duplicate-delivery guard are per process. Run a single replica.

## When something goes wrong

In each case below the relay posts `ERROR_MESSAGE` and opens the conversation to a person. The reason is in the relay's log.

| What the log shows | What it means |
|---|---|
| `Katonic refused the call (401): Invalid or expired API key` | The key is wrong, revoked or expired |
| `Katonic refused the call (403)` | The key lacks the Chat scope, or its owner may not use this agent |
| `Katonic refused the call (404): Agent not found` | The agent ID is wrong, or the agent is not published |
| `Katonic refused the call (429)` | A usage budget on Katonic has been reached |
| `Katonic did not answer in time` | The agent took longer than `KATONIC_TIMEOUT` |
| `Could not reach Katonic` | The relay has no network path to `KATONIC_URL` |
| `Chatwoot refused the call (401)` | `CHATWOOT_BOT_TOKEN` is wrong |
| Webhooks answered `401 bad token` | The webhook URL does not end in `WEBHOOK_SECRET` |
| Conversations open for people at once and the relay log shows nothing | Chatwoot could not reach the relay. Chatwoot refuses webhook addresses on a private network (its log says `has no public ip addresses`). Give the relay a public address, or on a self-hosted Chatwoot set `SAFE_FETCH_ALLOW_PRIVATE_NETWORK=true` on the Chatwoot web and worker containers |

## Security notes

- Keep `KATONIC_API_KEY`, `CHATWOOT_BOT_TOKEN` and both secrets in your secret store or `.env`, never in the image or the repository.
- Set `WEBHOOK_SECRET` (and `CHATWOOT_SIGNING_SECRET` where available) so only your Chatwoot can make the relay call Katonic. Without them anyone who finds the URL can spend your Katonic budget.
- The relay does not log message text or keys. Its HTTP access log is off because the webhook URL carries the secret.
- Anyone who can write to your inbox can talk to the agent. Treat the agent as public: scope its tools and knowledge accordingly, and use Katonic guardrails.
- Message text goes from Chatwoot to the relay to Katonic. If all three run in your environment, it stays there; channels such as WhatsApp are the vendor's service.

## Payloads

The relay reads only `event`, `message_type`, `private`, `content`, `id`, `sender.type`, `conversation.id`, `conversation.status` and `account.id`. Shapes taken from Chatwoot's source, `develop` branch:

- events sent to bots: [`app/listeners/agent_bot_listener.rb`](https://github.com/chatwoot/chatwoot/blob/develop/app/listeners/agent_bot_listener.rb)
- message body: `Message#webhook_data` in [`app/models/message.rb`](https://github.com/chatwoot/chatwoot/blob/develop/app/models/message.rb)
- conversation body (`id` is the display id used in API paths): [`app/presenters/conversations/event_data_presenter.rb`](https://github.com/chatwoot/chatwoot/blob/develop/app/presenters/conversations/event_data_presenter.rb)
- delivery, signature header and the 5 second timeout: [`lib/webhooks/trigger.rb`](https://github.com/chatwoot/chatwoot/blob/develop/lib/webhooks/trigger.rb)

Test fixtures in `tests/payloads.py` follow these.

## Tests

```
pip install -r requirements-dev.txt
pytest
```

Live check of the Katonic half (Chatwoot faked; needs an env file with `KATONIC_BASE_URL` and `KATONIC_API_KEY`):

```
python scripts/live_katonic_check.py --env path/to/file.env --agent <agent id>
```

## Licence

Apache License 2.0. See [LICENSE](LICENSE).
