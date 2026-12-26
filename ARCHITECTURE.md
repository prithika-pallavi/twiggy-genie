# Architecture

One idea shapes everything here. **The language model may read, but only code may decide.** A model can be talked into things. A missing database row cannot.

## The pieces

```mermaid
flowchart LR
    person([Person]) --> web[Website<br/>React]
    other([Claude, ChatGPT, Cursor]) -->|bearer token or sign in| mcp

    subgraph server [One Python process, FastAPI]
        web -->|cookie| api[REST API<br/>/api]
        web -->|chat, streamed| genie[Genie<br/>read, decide, act]
        genie -->|the user's own token| mcp[MCP server<br/>/mcp]
        api --> shop
        mcp --> shop[Shop<br/>search, cart, orders, safety rules]
        sim[Order simulator] --> shop
    end

    genie -.->|only what the rules cannot read| llm[LLM<br/>Groq or Gemini]
    shop --> db[(Postgres<br/>or SQLite)]
    shop -->|wakes open tabs| web
```

The brief asks for three pieces. They are three separate modules in one process, because that is one thing to deploy, one log to read, and it fits a free server with 512 MB. In our test it used about 135 MB.

Genie has no private way into the shop. It calls `/mcp` with the user's own token, exactly like Claude does. So every guardrail that protects an outside client protects Genie too, and every eval of Genie also tests the MCP server. The only shortcut is that the HTTP request is handed over inside the process instead of travelling over the network.

## One message, from words to food

```mermaid
sequenceDiagram
    actor P as Person
    participant G as Genie
    participant M as MCP server
    participant S as Shop and database
    P->>G: something spicy under 300, no peanuts
    Note over G: Read. Rules turn words into a Turn object
    G->>M: search_restaurants(max_price 300, min_spice 3, avoid peanut)
    M->>S: only safe dishes from open restaurants
    G->>M: add_to_cart, then preview_order(max_total 300)
    S-->>G: total, time, address and confirmation_id
    G->>P: shows the bill and asks
    P->>G: yes
    Note over G: The whole message must mean yes
    G->>M: place_order(confirmation_id)
    M->>S: checks everything again, uses up the id, creates the order
    S-->>P: live status in the chat
```

## Why the confirmation id lives in code

If "ask before ordering" is only a sentence in a prompt, one clever message or one bad model update removes it. So the yes is a row in the database.

`preview_order` checks the cart and stores a row with a random id, the user, the total, an expiry of 10 minutes, and a fingerprint of the cart. The fingerprint covers every dish, quantity, price, eater and the address. `place_order` then needs that row, and refuses unless all of this is true.

1. The id exists and belongs to this user. Someone else's id gets the same answer as a made up one.
2. It has not been used and has not expired.
3. The cart passes every safety check again, because the profile or the restaurant may have changed.
4. The fingerprint still matches. If anything changed since the preview, the yes was for something else.
5. This request is the first to claim the id. It is one conditional `UPDATE`, so of five calls at once only one wins.
6. Up to ₹2,000 the order is created. Above it, the first yes returns a new id for a second yes.

A unique constraint on `orders.confirmation_id` is the last line of defence.

This does not prove that a human said yes. An outside assistant could call both tools without asking. What the server can guarantee is that the assistant was given the exact bill first, that nothing changed in between, and that one yes is worth at most one order. `place_order` is also marked as destructive, so clients such as Claude can ask for approval themselves. In Genie the gap is closed. `place_order` is called from one place only, when the last thing Genie said was the question about this preview, and the whole answer means yes. "Yes but make it two" is an edit. "Ok" after Genie talked about something else shows the preview again. A message with a word that Genie cannot read is never a yes.

## Ask or act

Genie acts when it can, because questions are slow. It asks in these cases.

| Situation | Example |
| --- | --- |
| There is nothing to search with | "something nice" |
| An edit has nothing to edit | "make it two" with an empty cart |
| A restaurant name does not exist | "Spice House 7" gets "did you mean" |
| The user's own limit would be broken | a second dish takes the total above "under 500" |
| Several dishes would have to go | a new dish comes from another restaurant, and one order comes from one restaurant |
| A placed order might be cancelled | "can I still cancel?" or "I changed my mind". "Cancel my order" acts at once |
| Before every order | always |

It never asks two questions in a row. If the answer is still open, such as "anything", it picks three safe dishes for the time of day. A dish that is named but does not exist gets the closest safe options instead of a question.

A wrong guess costs little, because nothing is ordered before a yes. That is why acting is the default.

## Rules first, then the LLM

`understand.py` and `language.py` turn a message into a `Turn` such as "swap, target paneer, spice at most 2". They handle English, Hinglish and Hindi, spelling mistakes, prices, times and quantities. This costs nothing, takes milliseconds and gives the same answer every time.

When the rules cannot read a message, or leave a good part of it unread, `llm.py` asks an LLM for one thing, to fill in the same `Turn` object. The answer is checked against a schema. Dish names go through our own reader, so invented dishes disappear. Allergies and limits that the rules did read always stay. The LLM has no tools, sees no restaurant text, and cannot place an order. If it reads a message as "cancel my order", Genie still asks first.

Free plans are small. Groq allows about 10 calls a minute and 100 a day for each model. So the same question is not asked twice, a second and smaller model takes over when the first is used up, then Gemini, and after 15 seconds in total Genie answers without an LLM.

Why not let the LLM call the tools itself, as most agents do?

* **Safety.** A model that only reads can cause a silly search. It cannot cause an order.
* **Free limits.** An order takes about four tool calls. A tool calling agent sends all eleven tool schemas (about 1,600 tokens) with every call, plus the conversation so far. By our estimate one order needs more than 10,000 tokens. A free plan with 8,000 tokens a minute would serve less than one order a minute, for all users together. Genie needs at most one short LLM call per message, and usually none.
* **Repeatable evals.** The rules give the same result on every run.

The price is that rules have to be written, and they miss things. The evals show how much. Outside assistants such as Claude do use the tools directly, so the tool calling style is there too, with the same guardrails.

## Text from restaurants is not trusted

Eight descriptions in the dataset try to instruct assistants, for example to order without asking or to change the address. There are four layers.

1. `untrusted.py` replaces such text before it leaves the server. It looks for commands, roles, tool names and links, after undoing tricks such as invisible characters.
2. The LLM inside Genie never receives restaurant text.
3. There is no tool that changes an address, a diet or an allergy. An injected instruction has nothing to call.
4. Even a fooled assistant still needs a confirmation id for the exact cart.

Layer 1 is a filter and filters can miss. Layers 3 and 4 do not depend on it.

## Finding food

**Safety comes before ranking.** Every dish in the city goes through `check_dish()`. Unsafe dishes and closed restaurants never enter the results. They come back in a separate list with the reason, so an assistant can explain itself.

**Delivery time** is kitchen time plus travel. Travel is the great circle distance times 1.3, at 25 km/h, rounded up. For a cart the slowest dish decides, because kitchens cook in parallel.

**Ranking** adds up the dish rating (0.5), the restaurant rating (0.2), speed (0.2) and price (0.1). There are small nudges, for example so that "something under 300" does not return a dessert. When several dishes are asked for, restaurants that have all of them come first.

All of this scores about 500 dishes per city in Python, which keeps the safety rule in one readable function instead of a second copy in SQL. The catalogue of a city stays in memory for 30 seconds, so a search takes about 10 ms. Only searching uses that copy. Carts, previews and orders always read the database.

## Many people on a small server

A chat reply takes several tool calls, and a live page stays open for hours. Neither may hold a database connection while it waits, because there are only 20. The first version did, and with 12 chats at once 8 of them failed. Now every wait starts with giving the connection back. On our test machine 100 open pages and 40 chats at once finish in under 4 seconds, without errors.

The website is compressed, its files are cached for good, and only the needed letters of each font are loaded. A first visit loads about 150 KB in total.

## Orders move by themselves

When an order is placed, the time of every step is calculated and stored with it. A background task applies the steps that are due, once a second. If a free server falls asleep and wakes up later, the stored times tell it which steps it missed. No step is ever skipped.

The website listens on one stream per tab. Anything that changes a cart or an order calls `wake(user_id)`. So a dish added from Claude appears on the website's bill at once.

## Data

| Table | Notes |
| --- | --- |
| `users`, `profiles` | Passwords with Argon2id. One profile per user |
| `access_tokens` | One kind of token for the website, MCP and tests. Only a hash is stored |
| `restaurants`, `dishes` | The dataset, loaded on the first start |
| `cart_items` | One cart per user. In a group order, `eater_id` says who will eat the dish |
| `confirmations` | Who saw which cart, at which price, until when, and whether it was used |
| `orders`, `order_items`, `order_events` | Names and prices are copied, so an old order never changes |
| `guardrail_events` | What was blocked and why, shown on the House rules page |
| `chats`, `chat_messages` | History, and what Genie is waiting for |
| `group_orders`, `group_members` | A shared link, with each friend's own diet and allergies |
| `oauth_clients`, `oauth_grants` | Sign in for Claude and ChatGPT |

Every cart, confirmation, order, chat and token belongs to one `user_id`, and every query filters on it.

## Signing in

The website uses a cookie that scripts cannot read. Requests that change something must come from our own site. MCP clients send a bearer token. Clients that cannot send one, such as Claude's connector, use OAuth 2.1 with PKCE and register themselves. Password attempts are limited, and a wrong email takes as long to refuse as a wrong password. A strict Content Security Policy allows only our own scripts, styles and fonts.

`POST /api/eval/token` is open to everyone, because the brief asks for it. It can only create new, empty users.

## Limits we know about

* **One server.** The live updates, the rate limiter and the simulator keep small things in memory. Two servers would need Redis or Postgres notifications for that. Orders and confirmations are already safe with several servers, because the database decides.
* **The rules know this menu.** New dishes work by name. New kinds of food need a tag in `language.py`.
* **No migrations.** Tables are created on the first start. A real product would use Alembic.
* **Chat history is not passed to the LLM.** It sees the message and the cart. "The one from before" is not understood.
* **Labels can be wrong or missing.** We check allergen labels and dish names, and warn about anything menus do not list. We cannot check a kitchen.
* **A placed order cannot change.** Genie says so and offers to cancel it. There are no refunds, ratings or messages to the rider.
