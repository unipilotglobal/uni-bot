# UniPilot Scholarship Bot

A Telegram bot that runs UniPilot Global's daily Facebook content. Each day it makes 5–6 posts, each with a branded Bengali poster and caption, sent to you for approval.

## What it does every day

**1. Finds opportunities from trusted sources (no fixed limit):**
- **Official programme pages:** 31 funders and governments (Chevening, Commonwealth, DAAD, MEXT, GKS, Türkiye Burslari, Stipendium Hungaricum, Fulbright, Australia Awards, Swedish Institute, Eiffel, KAUST …). Each comes back after a 45-day cooldown.
- **Catalogues, read completely:** e.g. the **Erasmus Mundus catalogue**. Every programme (180+) goes into the reading queue and gets its own post over the following weeks. The bot walks catalogues once a week.
- **PhD and research job boards, scanned daily:** EURAXESS (MSCA doctoral positions), FindAPhD, jobs.ac.uk and Academic Positions.
- **Web search:** Claude searches the internet daily with rotating queries for new scholarships, MSCA and PhD openings. Results are kept only if they are official (see *Trust*).
- **Anything you send:**
  - Paste a link, and the bot reads it and makes a post.
  - LinkedIn can't be read automatically because it needs a login. For a professor's LinkedIn post, copy the text and paste it with the link.

**2. Checks every page:** Claude records only facts written on the page, with quotes as evidence. The bot skips:
- unofficial websites
- closed calls and passed deadlines
- calls that exclude Bangladesh
- anything posted in the last 45 days

**3. Writes in Bengali.** A second Claude pass fact-checks each caption against the evidence, and any mismatch appears as a ⚠️ on the draft.

**4. Designs posters** in the UniPilot navy and gold, with the logo and website pill at the bottom. There are 11 designs:

| Post type | Designs |
|---|---|
| Scholarship / programme | spotlight, deadline countdown, checklist, country, benefits, apply steps |
| PhD / MSCA position | spotlight-style position card, deadline countdown, requirements checklist |
| Free guide / template tips | guide |
| Myth vs fact | myth-fact |
| Poll / quiz | poll (A–D options, "comment your answer") |
| Weekly deadline roundup | roundup (next 30 days, all verified) |
| Real student story | story (only stories you send, with permission) |

**5. Plans a daily mix.** The default for 6 posts is 3 scholarships, 1 PhD/research position, 1 guide and 1 engagement post. On Fridays, one scholarship post becomes the weekly deadline roundup. Change the mix in `.env`.

**6. Sends you every draft on Telegram.** Nothing is published until you tap a button:
- ✅ **Approve:** schedules the post on your Page in the next evening slot, or sends you the file to post manually.
- 🔁 New caption · 🎨 Different design · ✏️ Edit · ❌ Skip

Example posters: `samples/`.

---

## 0. Free setup (no payment, no computer left on)

The bot can run at zero cost:

| Part | Free option |
|---|---|
| AI that reads pages and writes Bengali posts | **Gemini free tier** (`AI_PROVIDER=gemini`): a free key from aistudio.google.com/apikey, no card. (GitHub Models was retired by GitHub on 30 July 2026.) |
| Server | **GitHub Actions**: GitHub runs the bot on a timetable. |
| Telegram, Facebook posting, posters | Already free. |

**What you give up compared with paid Claude:** no web search (the bot still reads the 36 official sources, all Erasmus Mundus programmes, EURAXESS, FindAPhD, jobs.ac.uk, Academic Positions and any link you send it); daily and per-minute limits (enough for 6 posts a day; the bot waits and retries when it hits them). Google can change the free limits at any time.

**How it behaves on GitHub:** every morning at 07:30 Dhaka time it makes the day's drafts and sends them to your Telegram. It "wakes up" every hour from 08:05 to 23:05 to answer your messages and button taps (✅ approve, 🔁, 🎨, ✏️). So an approval is handled within an hour, or immediately if you press **Run workflow** on the "Telegram inbox" workflow.

### Steps
1. Create a free account at github.com.
2. Click **+ → New repository**, name it `unipilot-bot`, choose **Public** (Actions minutes are unlimited for public repos; private repos get 2,000 free minutes a month, which is tight for hourly runs), then **Create**.
3. On the new repo page click **uploading an existing file**, drag in everything from the unzipped folder **including the `.github` folder** (if your file manager hides it, turn on hidden files), then **Commit changes**. Never upload a `.env` file.
4. **Settings → Secrets and variables → Actions → New repository secret**, add:
   - `TELEGRAM_BOT_TOKEN`: from @BotFather
   - `ADMIN_CHAT_IDS`: your Telegram id (step 6 shows how to get it; you can add this secret later)
   - `GEMINI_API_KEY`: from aistudio.google.com/apikey (Create API key)
   - optional: `FB_PAGE_ID`, `FB_PAGE_TOKEN` (see section 4)
5. **Settings → Actions → General → Workflow permissions →** choose **Read and write permissions** → Save.
6. Send `/myid` to your bot in Telegram. Open **Actions → Telegram inbox → Run workflow**. After 2–3 minutes the bot replies with your id. Save it as the `ADMIN_CHAT_IDS` secret.
7. **Actions → Daily posts → Run workflow** to make today's posts now. From then on it runs by itself every morning.

Change posts per day or the mix in **Settings → Secrets and variables → Actions → Variables** (`POSTS_PER_DAY`, `DAILY_MIX`, `AI_PROVIDER`). To change the morning time, edit the `cron` line in `.github/workflows/daily.yml` (time in UTC = Dhaka minus 6 hours).

Good to know:
- The bot saves its memory (`data/bot.db`: what it already posted, queued programmes) back into the repo after each run. In a public repo anyone can see that file. It holds only post drafts and links, no tokens or passwords.
- GitHub pauses timetabled workflows in public repos after 60 days without repository activity. The bot's own memory saves count as commits; if a workflow is ever paused, open Actions and click **Enable workflow**.
- `/settime` does not work in GitHub mode (edit the cron line instead). Everything else works.


### Free web search (recommended): Tavily
Some job boards (FindAPhD, jobs.ac.uk, Academic Positions) block the bot's own requests, and LinkedIn cannot be read directly.
With a free **Tavily** key the bot searches the web every day (USA/Canada RA/TA/GA positions, PhD boards, professors' LinkedIn posts)
and Tavily's servers read those pages for it. LinkedIn posts are only leads: the bot opens the official page the post links to and checks the facts there.
1. Sign up at **app.tavily.com** (free plan: 1,000 searches a month, no card) and copy your API key (starts with `tvly-`).
2. GitHub → Settings → Secrets and variables → Actions → New repository secret: `TAVILY_API_KEY`.
The bot uses about 20 of the 1,000 monthly credits a day. Search topics are in `config/discovery.yaml` (section `free_search`).

### Automatic Facebook posting after ✅
When `FB_PAGE_ID` and `FB_PAGE_TOKEN` are set, tapping ✅ in Telegram schedules the post on your Page at the next free time slot
(12:30, 15:30, 19:30, 21:00, 22:30 Dhaka time). See section 4 for how to get a Page token that does not expire.

### Free on your own PC instead
Put `AI_PROVIDER=gemini` and your `GEMINI_API_KEY` in `.env`. Then run `python run.py` as in section 2. Replies are instant, but the PC has to stay on.

## 1. What you need (paid Claude version, or PC)

| What | Where | Cost |
|---|---|---|
| Telegram bot token | **@BotFather** on Telegram → `/newbot` | free |
| Anthropic API key | https://console.anthropic.com | pay per use: reading pages, writing posts, plus a few web searches a day. Check usage in the console. |
| Facebook Page token (optional) | Meta for Developers (section 4) | free |
| A computer that stays on | your PC or a small VPS | VPS costs about the same as a small monthly plan |

## 2. Set up

```bash
cp .env.example .env            # fill TELEGRAM_BOT_TOKEN and your AI choice (AI_PROVIDER + token/key)

# With Docker (recommended on a server)
docker compose up -d --build

# Or with Python 3.11+
python -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements.txt
playwright install chromium        # Linux server: playwright install --with-deps chromium
python run.py
```

1. Send **/myid** to your bot, put the number in `ADMIN_CHAT_IDS` in `.env`, and restart.
2. Send **/discover**. The first run fills the queue, including the whole Erasmus catalogue.
3. Send **/today 3** for a test batch.

After that it runs by itself every day at `DAILY_TIME` (Dhaka time).

## 3. Telegram commands

| Command | What it does |
|---|---|
| `/today [n]` | Make today's set now |
| `/post guide` · `myth` · `poll` · `quiz` · `roundup` | Make one post of that type (e.g. `/post guide How to email a professor`) |
| `/story <text>` | Turn a **real** student story into a post. Ask the student's permission first. |
| *any link, or pasted post text + link* | Make a post from it (e.g. a professor's LinkedIn post, an MSCA call) |
| `/queue` | Drafts waiting for approval |
| `/scheduled` | Posts scheduled or published on Facebook |
| `/backlog` | How many opportunities are waiting to be read |
| `/discover` | Search for new opportunities now |
| `/sources` · `/addsource URL name` · `/removesource n` | Manage sources |
| `/setcount 6` · `/settime 08:00` · `/status` | Settings |

## 4. Facebook Page (optional)

1. Go to https://developers.facebook.com, create an app (type *Business*), and add your Page.
2. In **Graph API Explorer**, request `pages_manage_posts`, `pages_read_engagement` and `pages_show_list`.
3. Generate a **Page access token** and extend it to a long-lived one in the Access Token Debugger.
4. Put the values in `.env` as `FB_PAGE_ID` and `FB_PAGE_TOKEN`, then restart.
5. Test one post first. If Facebook complains about the API version, update `FB_GRAPH_VERSION`.

Approved posts go into the `FB_POST_SLOTS` evening times, so 5–6 posts spread across the day.

## 5. Trust and accuracy

- **Trusted sources only** (`config/trusted.yaml`). A page is accepted if it is on the allow list, on a government, university or EU address (.gov, .edu, .ac.uk, europa.eu …), or if Claude judges from the page that it is the official page of a university, government, funder or research institute.
- **Aggregators and copy-paste blogs are always blocked.** Add more to `block:`.
- **No guessing.** Missing facts are left out, and deadlines appear only when a full date for the current call is on the page.
- **Links point to the official page the bot actually read.** For posts you supply (e.g. LinkedIn), the caption shows the official link and the original post separately.
- **Evergreen posts** (guides, myths, polls, quizzes) contain general advice only: no years, no invented numbers, no invented people.
- **Stories** come only from you.
- **You approve everything.** Every draft shows the page it came from and any fact-check warnings.
- **Broken sources are reported.** If a website moves a page, the daily report tells you.

## 6. Customise

| What | Where |
|---|---|
| Sources | `config/sources.yaml`, or `/addsource` and `/removesource` |
| Search queries | `config/discovery.yaml` |
| Guide, myth, poll and quiz topics | `config/topics.yaml` (topics rotate and don't repeat within 30 days) |
| Daily mix | `DAILY_MIX` in `.env` |
| Logo | `assets/logo.png`: use a larger square PNG for sharper posters |
| Designs | `templates/`; preview all 11 without API keys: `python -m scripts.demo_render` → `data/demo/` |
| Writing style | `STYLE_BN` and the prompts in `bot/ai.py` |

## Project layout

```
run.py                  start the bot
bot/telegram_bot.py     commands, buttons, links you send, daily schedule
bot/pipeline.py         daily flow and post building
bot/discovery.py        fills the reading queue: sources, catalogues, job boards, web search
bot/sources.py          fetching, link harvesting, HTML → text
bot/trust.py            which websites count as official
bot/ai.py               Claude: search, fact extraction, Bengali writing, fact-check
bot/content.py          guides, myths, polls, quizzes, roundup, stories
bot/poster.py           poster rendering (headless Chromium)
bot/facebook.py         publish / schedule on the Page
bot/db.py               SQLite (data/bot.db): queue, facts, posts, settings
templates/              11 poster designs
config/                 sources, trusted sites, search queries, topics
assets/                 logo + Bengali fonts (Anek Bangla, Hind Siliguri; SIL Open Font License)
```
