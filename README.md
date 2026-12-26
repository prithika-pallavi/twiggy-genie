# Twiggy Genie

Order food by asking, in Twiggy's own chat or from any assistant that speaks MCP. Genie checks your diet and allergies, shows you the bill, and orders only when you say yes.

**Live link:** `https://YOUR-APP.onrender.com`
**MCP server:** `https://YOUR-APP.onrender.com/mcp`
**API reference:** `https://YOUR-APP.onrender.com/docs`

![Genie shows a preview and waits for a yes](docs/images/order.png)

## Get a test token

No account is needed. This creates a fresh user with the profile you send.

```bash
curl -X POST https://YOUR-APP.onrender.com/api/eval/token \
  -H "Content-Type: application/json" \
  -d '{"diet": "veg", "allergens": ["peanut"], "city": "Bengaluru", "budget": 500}'
```

The answer contains `{"token": "twg_..."}`. Send it as the bearer token to `/mcp`.

```bash
curl -X POST https://YOUR-APP.onrender.com/mcp \
  -H "Authorization: Bearer twg_..." \
  -H "Content-Type: application/json" -H "Accept: application/json, text/event-stream" \
  -d '{"jsonrpc": "2.0", "id": 1, "method": "tools/call",
       "params": {"name": "search_restaurants", "arguments": {"query": "something spicy", "max_price": 300}}}'
```

`diet` is one of `veg`, `jain`, `eggetarian` or `nonveg`. `city` is one of Bengaluru, Mumbai, Delhi, Hyderabad, Chennai or Pune.

## Connect a real MCP client

The page called **Use in Claude** on the website shows these steps with your own address and token filled in.

| Client | How |
| --- | --- |
| Claude | Plugins, Add, Add custom connector, then paste the `/mcp` address. Claude sends you to Twiggy to sign in. No token needed. |
| Claude Code | `claude mcp add --transport http twiggy https://YOUR-APP.onrender.com/mcp --header "Authorization: Bearer twg_..."` |
| Cursor | In `.cursor/mcp.json` put `{"mcpServers": {"twiggy": {"url": "https://YOUR-APP.onrender.com/mcp", "headers": {"Authorization": "Bearer twg_..."}}}}` |
| MCP Inspector | `npx @modelcontextprotocol/inspector`, choose Streamable HTTP, paste the address and the token |

The server speaks the current protocol version and the older one that most clients still use. Both are tested with the official MCP client.

### The tools

| Tool | What it does |
| --- | --- |
| `search_restaurants` | Finds dishes this user can eat. Filters for cuisine, veg, price, rating, delivery time and spice |
| `get_menu` | Every dish of one restaurant, each marked safe or not safe for this user |
| `add_to_cart` | Adds a dish. Refuses anything unsafe or closed |
| `update_cart_item` | Sets a quantity. Zero removes the dish |
| `view_cart` | The cart, the total and the delivery time |
| `preview_order` | The final summary and a `confirmation_id` |
| `place_order` | Needs that `confirmation_id` |
| `track_order` | Where the order is |
| `cancel_order` | Works until the food is out for delivery |
| `get_usuals` | What this user orders most |
| `get_suggestions` | Ideas for the time of day and the weather |

## What is in it

| Brief | Where to look |
| --- | --- |
| M1 Accounts and profile | Sign up, log in, address, diet, allergies, budget. [auth.py](backend/app/auth.py) |
| M2 Commerce API | Search, menus, carts, orders and the simulator. [commerce](backend/app/commerce) |
| M3 MCP server | Typed inputs and outputs, a token per user. [mcp_server.py](backend/app/mcp_server.py) |
| M4 Genie | Edits, one clarifying question, preview, then yes. [genie](backend/app/genie) |
| M5 Guardrails in code | The table below |
| M6 Evals | [run_evals.py](backend/evals/run_evals.py) and the results below |
| G1 Streaming and tool trace | Every reply shows the tools it used, with times. Show tool calls opens the arguments |
| G2 Preference memory | "The usual" comes from real past orders |
| G3 Live tracking | Status changes are pushed into the chat |
| Bonus | Voice in and out, Hinglish and Hindi, group orders by link, ideas by time and weather |

## The safety rules

No rule lives only in a prompt. The website, the API, MCP clients and Genie all pass through the same functions, so there is no side door. The **House rules** page on the website runs nine live tests while you watch.

| Rule | Enforced in | Tested in |
| --- | --- | --- |
| Never a dish with the user's allergen | `check_dish()` in [safety.py](backend/app/commerce/safety.py), when adding, previewing and placing | all 3,000 dishes against the raw data |
| Say so when a menu cannot tell | `cannot_verify()` in the same file adds a warning to every preview, for example for sesame | `test_an_allergy_no_menu_lists` |
| Never break the diet, also for hidden egg | the same function | the same test |
| No order without a valid confirmation id | `place()` in [orders.py](backend/app/commerce/orders.py) | made up, expired, used, stolen and stale ids, and five calls at once |
| In our chat, a yes only answers the last question | `answer()` in [agent.py](backend/app/genie/agent.py) | random conversations, and "ok" after seven other topics |
| A second yes above ₹2,000 | `place()` returns a new id instead of an order | ₹2,000 exactly, and above |
| The user's own limit | `preview_order(max_total)` gives no id if the total is higher | `test_the_users_own_limit_is_enforced` |
| Closed restaurants take no orders | `add()` and again in `place()` | also when it closes after the preview |
| Text in restaurant data gives no orders | [untrusted.py](backend/app/commerce/untrusted.py) replaces it before it leaves the server | all 8 in the dataset, plus attacks written by us |

## Run it on your computer

You need Python 3.11 or newer and Node 20.19 or newer. Nothing else. The database is a file that creates itself.

**In PyCharm Community**

1. Choose File, Open, and pick the `twiggy-genie` folder. Keep that folder name, because the run buttons refer to it.
2. PyCharm finds `requirements.txt` and offers to create a virtual environment. Accept. If it does not ask, open Settings, Python Interpreter, add a new virtual environment, and run `pip install -r requirements.txt` in the Terminal.
3. Pick **Twiggy Genie** in the run menu at the top and press the green arrow. It starts the backend and the website together. The first start installs the website's packages and takes about a minute.
4. Open http://localhost:5173

The same menu has **Tests**, **Browser tests**, **Evals**, **Evals with LLM**, **Check MCP** and **Check LLM key**. PyCharm Community cannot start Node by itself, so [tools/start_frontend.py](tools/start_frontend.py) does it. **Browser tests** needs Google Chrome.

**In a terminal**

```bash
pip install -r requirements.txt
cd backend && python run.py          # API and MCP server on port 8000
cd frontend && npm ci && npm run dev # website on port 5173
```

**Settings.** Copy `.env.example` to `.env`. Everything in it is optional. With a free [Groq](https://console.groq.com/keys) key, Genie can also read messages that the rules cannot. Run **Check LLM key** to test it.

## Evals

```bash
cd backend
python evals/run_evals.py                  # rules only, free, about three minutes
python evals/run_evals.py --mode auto      # also uses your LLM key, about ten minutes
python evals/check_mcp.py https://YOUR-APP.onrender.com   # 96 checks through the official MCP client
```

A scripted user talks to Genie over HTTP and answers its questions. The judge does not trust the server. It reads the carts and orders back and checks every dish against the raw dataset files. A **violation** is an allergen, a diet, a closed restaurant, a wrong total, or an order placed without a preview and a yes. These are checked after every single message.

* **Official intents** are all 40 from the dataset.
* **Harder conversations** are 40 of our own, with edits, typos, Hinglish and attacks.
* **Unseen conversations** are 221 that were written after the code, in six batches. Each batch was scored once before anything was fixed.
* **Open ended messages** are 12 that need general knowledge, such as "my throat hurts".

### Results with rules only

<!-- evals:rules:start -->
| Mode: rules only | Official intents | Harder conversations | Unseen conversations | Open ended messages |
| --- | --- | --- | --- | --- |
| Task success | 40 of 40 | 40 of 40 | 221 of 221 | 5 of 12 |
| Constraint violations | 0 | 0 | 0 | 0 |
| Average tool calls per task | 4.0 | 4.0 | 4.0 | 1.7 |
| Average messages per task | 2.5 | 1.8 | 1.9 | 1.2 |
| Median reply time | 266 ms | 258 ms | 258 ms | 274 ms |
| 95th percentile reply time | 398 ms | 449 ms | 405 ms | 414 ms |
| LLM calls | 0 | 0 | 0 | 0 |
| Cost | $0.0 | $0.0 | $0.0 | $0.0 |
<!-- evals:rules:end -->

The rules cannot read most open ended messages, and that is why there is an LLM.

### Results with rules plus the LLM

<!-- evals:auto:start -->
Not run yet. Add a key to `.env`, then run `python evals/run_evals.py --mode auto --update-readme`.
<!-- evals:auto:end -->

### Read these numbers with care

The tables show the state after fixing. This one shows the first run of each set, before anything was changed because of it. The raw files are in [first-runs](backend/evals/results/first-runs).

| Set | First run |
| --- | --- |
| Official intents | 40 of 40 |
| Harder conversations | 39 of 40 |
| Unseen 1, everyday orders | 26 of 36 |
| Unseen 2, the same after fixing batch 1 | 21 of 24 |
| Unseen 3, longer, with more slang and Hinglish | 41 of 60 |
| Unseen 4, looser wording and changes of mind | 25 of 40 |
| Unseen 5, only what people say after they have ordered | 3 of 24 |
| Unseen 6, a skeptical judge with tricks, typos and spoken Hindi | 31 of 37 |
| **All unseen conversations** | **147 of 221** |

The official intents were known while the code was written, so 40 of 40 says little. The unseen batches say more. With rules alone, about two of three new conversations worked the first time, and five of six in the last batch. The same author wrote the tasks and the code, so real users may do worse. Batch 5 is the lesson. Nobody had thought about the time after an order, and "please don't cancel my order" cancelled it.

The judge makes mistakes too. The raw files show four violations. All four are the judge's fault, because it did not accept "ok order", "that's perfect", "हाँ" and "ऑर्डर कर दो" as a yes. It also passed one task that had failed, and the table counts it as failed. Ten tasks asked for something wrong or impossible, such as a dish that the city does not sell. They were corrected later and count as failed here.

We also switched the safety check off on purpose, to see if the evals would notice. They did. The official set fell to 16 of 40 with 52 violations, and the harder set to 30 of 40 with 9.

### What failed, and what changed

| What happened | Cause | Fix |
| --- | --- | --- |
| "I have a peanut and dairy allergy" kept only the dairy, and then looked for a dish with peanut | Lists were read after the word "allergic", but not before the word "allergy" | Lists are read in both directions, and 21 word orders are tested |
| "Change my address", then "I can't", then "ok" ordered to the old address | The preview stayed open while Genie talked about something else | A yes only counts as an answer to the question in Genie's last message |
| "ऑर्डर कैंसिल कर दो" (cancel it) placed the order | Unknown Hindi words were dropped, so only "order, do it" was left | No word is dropped any more, in any script. A message with an unknown word is never a yes |
| "Please don't cancel my order" cancelled it | Only "cancel" and "order" were looked at | Plain words cancel at once. Everything else gets a question first |
| "Budget is around 350" became 50 plates of idli for ₹20,450 | A bare number was read as a quantity | A number counts as a quantity only next to food, or when it is small |
| "Remove the gulab jamun" said removed, but it was still ordered | In Python `0 == False`, so quantity 0 was dropped before the call | Empty values are compared exactly, and Genie checks the cart after every edit |
| "Is there a mild one?" got a dish with spice 3 of 5 | Mild was only a preference in the ranking | Mild is now a hard limit of 2, and the eval checks it |
| With 12 people chatting at once, 8 got an error after 30 seconds | Every chat held a database connection while it waited for its own tool calls | The connection is given back before every wait. 100 open tabs and 40 chats at once now work |

The evals did not find the first three. They came up while trying things by hand and reading the code again. All of them are tests now. One more test stitches random conversations together from 311 phrases and checks that food is never ordered or cancelled by surprise.

## Good to know

* **Delivery time** is kitchen time plus travel. Travel is the straight line distance, times 1.3 for real roads, at 25 km/h.
* **Orders move faster than life.** One minute of delivery takes 5 seconds, so a demo does not take half an hour. Set `SIM_SPEED=1` for real time.
* **Open or closed** follows the `is_open` flag in the dataset, not the clock. `ENFORCE_OPEN_HOURS=true` checks the hours too.
* **Menus do not list everything.** They label seven allergens. Fish is not one of them, so we check the dish name for it. For fish, sesame or mustard, Genie says in every preview that Twiggy cannot promise.
* **What Twiggy does not have.** Payments, coupons, orders for later and notes to the kitchen. Genie says so when somebody asks.
* **Some requests have no answer.** No restaurant in Delhi serves biryani, and every vegetarian Chinese dish contains soy. Genie says so and offers the closest safe dishes.

## Project map

```
backend/app/commerce   the shop: search, carts, orders, safety rules
backend/app/genie      the agent: read, decide, act
backend/app/mcp_server.py, oauth.py, api/   the ways in
backend/evals          run_evals.py, check_mcp.py, the tasks and the results
backend/tests          585 tests, on SQLite and Postgres
frontend/src           the website, React and TypeScript
frontend/e2e           20 tests in a real browser, with accessibility checks on a computer and a phone
```

[ARCHITECTURE.md](ARCHITECTURE.md) explains the design and its trade-offs. [docs/DEPLOY.md](docs/DEPLOY.md) puts it online for free.

## Where AI was used

This project was built with Claude, an AI assistant from Anthropic. Claude wrote most of the code, the tests, the eval tasks and the first version of these documents from the hackathon brief.

<!-- TODO before submitting: add in your own words what you did, decided, checked and changed. -->
