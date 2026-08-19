# AutoTrivo Social

Auto-posts content from folders on your PC to **Facebook Pages, Threads, X, Tumblr
and Reddit** using each platform's official API. No browser, no Selenium, nothing
to break when a site redesigns its buttons.

You prepare folders of content, press START, and it posts on a schedule across
every page you manage — with the link and hashtags dropped into the first comment
and cross-shares between your own accounts.

It also **engages**: when a post goes out, your other accounts on that platform
like and repost it automatically, through each platform's official API.

For the Facebook actions no API exposes — story views and reactions, page likes,
friend requests, reels comments — the **FB Engine** page drives real Chrome
profiles through ixBrowser instead. Both engines live in the same window and can
run at the same time.

---

## Quick start

```bash
pip install -r requirements.txt
```

```bash
python run_gui.py
```

The tool starts in **dry run** mode: it shows you exactly what it would post
without touching any account. Leave it that way until the previews look right.

---

## Check it works (no tokens needed)

You can test everything except the actual posting before signing up for a single
API. Run these in order.

**1. Does it read your content?**

```bash
python -m autopost scan
```

Lists every folder it found with the title, link, hashtags and target platforms
it parsed out. If a post looks wrong here, fix the `post.txt` before going further.

**2. Does the dashboard open?**

```bash
python run_gui.py
```

You should get the dark dashboard. With no `accounts.json` yet it says
"No accounts configured" — that's expected. Press **Scan** to see your content.

**3. What would it actually post, and where?**

Copy the demo accounts file — fake credentials, six pretend accounts across all
five platforms:

```bash
copy accounts.demo.json accounts.json
```

```bash
python -m autopost run --dry-run
```

This finishes in about a second and prints the complete plan: every post, which
account it goes to, the first comment, and the cross-shares. Nothing is sent.
Read it and check the captions and links look right.

**4. Confirm nothing was actually posted**

```bash
python -m autopost history
```

Every line says `dry-run`, never `ok`. Dry-run activity never blocks the real
run later.

**5. Reset when you're done previewing**

```bash
del accounts.json
```

```bash
del data\state.sqlite3
```

Then set up your real accounts below. `python -m autopost verify` tells you
whether each token actually works — run it before your first live post.

---

## 1. Prepare your content

One folder per post inside `content/`:

```
content/
    my-first-post/
        photo.jpg
        post.txt
    my-second-post/
        a.jpg
        b.jpg
        post.txt
```

`post.txt` — everything above `---` is settings, everything below is the caption:

```
title: 7 Free Tools Every Small Business Should Be Using
link: https://your-site.com/free-tools
tags: #smallbusiness #productivity #freetools
targets: facebook, threads, x, tumblr, reddit
subreddits: smallbusiness, entrepreneur
comment: Full breakdown with screenshots: {link} {tags}
---
Most small businesses pay for software they could get free.

We tested 40+ tools this month and these 7 came out on top.
```

Every header is optional. Full reference: [content/README.txt](content/README.txt).

**What happens automatically**

| | |
|---|---|
| One image in the folder | posted as a photo |
| Several images | album (Facebook), carousel (Threads), gallery (Reddit) |
| Long caption on X | trimmed to 280 chars — **the link and hashtags are never cut** |
| `comment:` line | posted as the first comment on your own post |
| `share_to` in accounts.json | your other pages re-share the post |
| Folder already posted | never posted to that account again, even after a restart |

---

## 2. Connect your accounts

Copy `accounts.example.json` to `accounts.json` and fill in the platforms you use.
Delete the entries you don't need. Then check everything works:

```bash
python -m autopost verify
```

Keep secrets out of the file by writing `${ENV_NAME}` instead of the token —
the tool reads it from that environment variable.

### Facebook Pages

```bash
python tools/get_meta_tokens.py
```

1. Create a **Business** app at <https://developers.facebook.com/apps>, add the
   **Facebook Login** product.
2. Open the [Graph API Explorer](https://developers.facebook.com/tools/explorer/),
   select your app, tick `pages_show_list`, `pages_read_engagement`,
   `pages_manage_posts`, press **Generate Access Token**.
3. Paste that token into the script. It returns a **permanent token for every
   Page you manage** — that is what goes in `accounts.json`.

To post to Pages you don't own, the app needs App Review. For your own Pages it
does not.

### Threads

```bash
python tools/get_meta_tokens.py     # option 2
```

Add the **Threads API** product with `threads_basic`, `threads_content_publish`
and `threads_manage_replies`.

> **Threads tokens expire every 60 days.** Re-run the script with option 3 to
> refresh yours before it lapses, or posting silently starts failing.

> **Threads images need a public URL.** Threads fetches images itself and will
> not accept a file upload. Set `image_host` in `config.json` — use
> `base_url` if you already publish images on your own site (best), otherwise
> `catbox` or `imgur`. Without it, Threads posts still work but image posts are
> skipped with a clear message in the log.

### X (Twitter)

No script needed:

1. <https://developer.x.com/en/portal/dashboard> → create a Project + App.
2. **User authentication settings** → enable OAuth 1.0a, permissions **Read and
   Write**.
3. **Keys and tokens** → copy the API Key/Secret, then *Generate* the Access
   Token and Secret.

> **Cost.** Posting is a paid write endpoint. The free tier allows only a
> handful of posts per month — nowhere near enough for multi-page automation.
> Budget for a paid tier, or leave X disabled and use the other four.

### Tumblr

```bash
python tools/get_tumblr_token.py
```

Register at <https://www.tumblr.com/oauth/apps> and set the callback URL to
exactly `http://localhost:8731/callback`. The script opens your browser and
writes the finished entry out for you.

### Reddit

No script needed:

1. <https://www.reddit.com/prefs/apps> → **create another app** → type **script**.
2. Copy the client id (under the app name) and the secret.
3. Put your Reddit username and password in `accounts.json`.

Set target subreddits per post with `subreddits:` in `post.txt`, or per account
via `options.subreddits`.

---

## Running many accounts

Every account is one entry in `accounts.json`, and the engine posts each bundle
to all of them, so scale is a matter of getting the entries in. How easy that is
depends entirely on the platform:

| Platform | What one sign-in buys you |
|---|---|
| **Facebook** | A permanent token for **every Page you manage**, in one go. |
| **Tumblr** | One token covers **every blog** on the account. |
| **Threads** | One token per account, expiring every 60 days. |
| **Reddit** | One script app + username/password per account. |
| **X** | Its own developer app *and* paid write quota, per account. |

So a hundred Facebook Pages is one sign-in; a hundred X accounts is a hundred
apps and a hundred bills. Plan around that rather than against it.

### Import in bulk

```bash
python tools/bulk_accounts.py template
```

Writes `accounts.template.csv` — one row per account, one column per credential.
Fill it in, leave the columns you don't need blank, separate lists with `|`, then:

```bash
python tools/bulk_accounts.py csv accounts.template.csv
```

Bad rows are reported and skipped; ids that already exist are never silently
overwritten (pass `--replace` if that is what you want), and the previous
`accounts.json` is kept as `accounts.json.bak`.

Two shortcuts that skip the CSV entirely:

```bash
python tools/get_meta_tokens.py
python tools/bulk_accounts.py merge
```

pulls in every Facebook Page you manage, and

```bash
python tools/bulk_accounts.py tumblr-blogs
```

turns one Tumblr authorisation into one entry per blog, each already set to
engage with the others. `python tools/bulk_accounts.py list` shows what you have.

> Those CSVs hold tokens and passwords in plain text. They are in `.gitignore`;
> delete them once imported.

### Shared settings

A `defaults` block saves repeating yourself across a hundred entries. Anything
on an account itself still wins, and a platform name scopes a default to just
that platform:

```json
{
  "defaults": {
    "auto_comment": "Full article: {link}
{tags}",
    "limits": { "per_day": 10, "min_interval_seconds": 1800 },
    "reddit": { "limits": { "per_day": 2 } }
  },
  "accounts": [ ... ]
}
```

Dicts merge key by key, so the Reddit accounts above keep the shared
`min_interval_seconds` while overriding only `per_day`.

### What actually limits throughput

Not the tool — the platforms. Each account carries its own `per_day` and
`min_interval_seconds`, and `target_gap_seconds` spaces out accounts within one
bundle, so 100 accounts at a 20-second gap is about 33 minutes per post. Raise
the caps slowly; the table in the next section is a safe starting point.

---

## 3. Tune the throttle

In `config.json` (or the GUI):

```json
"interval_min_seconds": 1800,
"interval_max_seconds": 5400,
"target_gap_seconds": 20,
"dry_run": true
```

Each post waits a **random** 30–90 minutes before the next one, so the timing
never looks mechanical. Per-account caps live in `accounts.json`:

```json
"limits": { "per_day": 10, "min_interval_seconds": 1800 }
```

Suggested starting points — raise them slowly once accounts are established:

| Platform | Posts/day | Notes |
|---|---|---|
| Facebook Page | 5–10 | more than ~10 suppresses reach |
| Threads | 10–15 | API cap is 250/day |
| X | 5–10 | watch your plan's quota |
| Tumblr | 10–15 | tolerant |
| **Reddit** | **1–3** | strictest filters — see below |

---

## 4. Turn off dry run

When the previews look right, untick **Dry run** and press START. Dry-run
activity is recorded as `dry-run`, never as posted, so nothing gets skipped when
you go live.

To run unattended, add this to Windows Task Scheduler:

```bash
python -m autopost run --live
```

---

## About comments, sharing and traffic

The tool automates the engagement that platforms actually permit:

- **First comment on your own posts.** Putting the link in comment #1 instead of
  the caption is a genuine reach tactic — Facebook demotes posts with outbound
  links in the body. This is fully automatic.
- **Cross-sharing your own posts** between your pages and accounts. Same-platform
  uses the native repost/retweet/reblog/crosspost; across platforms it posts a
  link back to the original.
- **Replies to other people's posts** go through the **Approvals** tab. You paste
  the post, write the comment, and approve it before anything sends.

That last one is a queue rather than a firehose on purpose. Automated
link-dropping on third-party posts is classified as spam by all five platforms,
and the practical result is worse than the policy: the comments get auto-hidden
within minutes so they generate almost no traffic, and the failure mode is
**domain-level** — once Meta or Reddit flags your website URL as spam, you can no
longer post that link anywhere, including on your own pages. Reddit is the
fastest to act, and a shadowban is invisible until you notice nothing ranks.

For the organic traffic you're after, what actually works with this tool:
post consistently to your own pages, put the link in the first comment, keep the
caption self-contained so people engage without leaving, and use the approval
queue for a small number of genuinely useful replies in communities you take
part in.

---

## Engagement

Posting is only half of it. Each client can also act on a post, using the same
credentials you already set up — no extra login, no browser.

| | Like | Repost | Follow | Reply |
|---|:---:|:---:|:---:|:---:|
| **X** | ✓ | retweet | ✓ | ✓ |
| **Tumblr** | ✓ | reblog | ✓ | — reblog instead |
| **Reddit** | upvote | — | subscribe / friend | ✓ |
| **Threads** | — | ✓ | — | ✓ |
| **Facebook** | — | — | — | ✓ |

Blanks are not missing features — they are endpoints the platform does not
publish. Threads has no like endpoint, Tumblr has no comment endpoint, and the
Graph API deliberately exposes none of this for Facebook, which is the entire
reason the FB Engine page exists. Each one says so when you try it.

**Between your own accounts — automatic.** List the partner accounts on the
poster and they like and repost each new post as it goes out:

```json
"id": "x_main",
"engage_with": ["x_second", "x_third"]
```

Only same-platform partners act — there is no way to like an X post from Tumblr.
If an account is already in `share_to`, the repost is left to the cross-share
step so the same post is not reposted twice.

**On anyone else's posts — approval only.** Paste the URL on the **Approvals**
page, pick like, repost, follow or reply, and nothing happens until you press
Approve. The URL is resolved through the platform client, so a link that is not
a post on that platform is rejected as you queue it rather than failing later.

**Throttle** it in `config.json`, separately from posting — a like does not cost
what a post costs:

```json
"engagement": {
  "enabled": true,
  "own_accounts": true,
  "third_party_auto": false,
  "actions": ["like", "repost"],
  "per_day": 50,
  "min_interval_seconds": 60
}
```

> Automated engagement is the fastest way to get an account flagged. The
> defaults above keep automation to accounts you own and route everything else
> through Approvals. Reddit in particular treats automated voting as a bannable
> offence — leave `like` out of `actions` for Reddit accounts unless you know
> what you are doing.

---

## The FB Engine page

Everything above posts through official APIs. The **FB Engine** page is the other
half: it attaches to Chrome profiles you already run in
[ixBrowser](https://www.ixbrowser.com/) and works Facebook the way a person
would. Use it for the things the Graph API simply does not offer.

| Task | What it does |
|---|---|
| Story View | Opens stories and reacts (Like / Care / Love / Wow / Haha, or random) |
| Page Like | Likes the pages in your page list |
| Accept Fnd Req | Confirms pending friend requests |
| Post Text | Posts text to the profile's own timeline |
| Upload Photo / Text Story | Publishes a story from the profile's content folder |
| Video view + like + comment | Watches reels, then likes and comments |
| Post like + comment | Likes and comments on the posts of the pages you list |
| Page Text Post | Switches to the page and posts a text status on a colour background |
| Post Video | Uploads a video from the profile's content folder |

START checks the settings a task actually needs before it opens anything — the
page list, content mapping, text list and reference images the chosen task depends
on — and reports every missing one in a single message rather than running to no
effect. Tasks that need nothing extra start straight away.

**Setup**

1. In ixBrowser, create one profile per account and log each one in.
2. Buy the ixBrowser business plan and enable its **local API**.
3. **FB Engine → Settings** — enter the same port (default `53200`).
4. **FB Engine → Profiles** — paste the profile IDs, space separated, and set how
   many browsers run at once. Roughly 100 profiles per PC is the practical limit.
5. **FB Engine → Tasks** — pick what each profile does.
6. **FB Engine → Content** — point *Content Root Folder* at a folder holding one
   subfolder per profile ID (`<root>/123456/` feeds profile `123456`).
7. **FB Engine → Assets** — import any reference images your chosen task needs
   (see below). Story View, Page Like and friend requests need none.
8. **FB Engine → Dashboard** — press START and watch the activity log.

**Schedule** turns the whole thing hands-free: auto-start when the app opens,
repeat every N minutes, and start with Windows. With any of those on, the page
loads itself at launch so its timers run whether or not you open the tab.

Settings and run reports live in `data/fbtool/` — separate from `config.json`,
which only covers the API side. Failures are written to
`data/fbtool/failed_profiles.txt` with reasons alongside.

**Reference images.** Facebook gives several controls no stable name, so the
story, reels and composer tasks find them by matching a cropped screenshot. The
**Assets** page lists all eleven, shows which are present, and imports your own:

| Task | Images it needs |
|---|---|
| Story View, Page Like, Accept Fnd Req | none |
| Post Text, Page Text Post | `1.png`, `whats_on_your_mind.png`, `2.png` |
| Upload Photo Story | `photostory1.png`, `story_share.png` |
| Upload Text Story | `story_textbox.png`, `story_share.png` |
| Post Video | `vidbtn1.png`, `cross.png`, `2.png` |
| Video view + like + comment | `like_reels.png`, `comment_reels.png` |
| Post like + comment | `like.png` |

Crop each control tightly, at the zoom your profiles actually run at, and save it
as a PNG. Imported files go to `data/fbtool/assets/` and take precedence over any
bundled copy, so they survive an update.

START checks this before it opens a browser and names any missing files, rather
than failing once per profile part-way through a run.

> Stopping the engine calls ixBrowser's `profile-close-all`, then force-kills
> `chrome.exe` as a fallback. That fallback closes **any** Chrome window you have
> open, not just the automated ones.

---

## Troubleshooting

| Symptom | Fix |
|---|---|
| `Invalid OAuth access token` | Token expired or is a user token, not a Page token. Re-run `tools/get_meta_tokens.py`. |
| Threads posts fine, images skipped | `image_host.provider` is still `none` in `config.json`. |
| Reddit `SUBREDDIT_NOTALLOWED` | That account can't post there — low karma, or the sub is restricted. |
| Reddit `RATELIMIT` | Lower `per_day` and raise `min_interval_seconds`. New accounts are heavily limited. |
| Reddit posts vanish | Caught by a spam filter. Post to fewer subs, less often, and take part in them normally. |
| X returns 429 or 403 | Free-tier write quota exhausted; a paid plan is needed. |
| Nothing posts, no errors | Everything already published. Check the **History** tab. |
| Want to re-post everything | Delete `data/state.sqlite3`. |
| Bulk import skipped a row | It says why - usually a missing credential for that platform, or an id that already exists. |
| Imported accounts do nothing | Run `python -m autopost verify` - it tests every token at once. |
| Engagement never fires | The partner must be on the *same platform* and listed in `engage_with`. Check `engagement.enabled`. |
| "X cannot like through its API" | That platform publishes no such endpoint - see the table above. |
| Reddit account suddenly restricted | Automated voting. Remove `like` from `engagement.actions`. |
| FB Engine tab says it could not load | Install the browser-side deps: `pip install -r requirements.txt`. |
| FB Engine profiles never open | Wrong ixBrowser API port, or its local API is off. Check FB Engine -> Settings. |
| FB Engine says reference images are missing | Import them on the FB Engine -> Assets page, or pick a task that needs none. |
| FB Engine finds the button on one profile but not another | The crop was taken at a different zoom. Re-crop at the zoom your profiles run at and re-import. |

Full logs: `logs/autopost.log`.

---

## Layout

```
run_gui.py               dashboard entry point
config.json              schedule and image-host settings
autotrivo_theme.json     shared CustomTkinter theme
accounts.json            your accounts and tokens  (never commit this)
accounts.example.json    template to copy
accounts.template.csv    bulk import sheet (tools/bulk_accounts.py template)
content/                 one subfolder per post
data/state.sqlite3       what has been posted — prevents duplicates
data/fbtool/             FB Engine settings and run reports
data/fbtool/assets/      reference images you imported (override the bundled set)
logs/autopost.log        full history
autopost/
    engine.py            scheduling, retries, auto-comment, cross-share
    content.py           folder/post.txt loader
    config.py            settings and account loading
    state.py             SQLite state and approval queue
    imagehost.py         local image -> public URL (for Threads)
    platform_auth.py     AutoTrivo sign-in and licence check
    theme.py             palette shared by both engines
    gui.py               dashboard shell and pages
    platforms/           one client per platform
fbtool/
    fbengine.py          ixBrowser engine; build() renders the FB Engine page
    assets/              reference screenshots (not in this repo)
tools/
    get_meta_tokens.py   Facebook Page + Threads tokens
    get_tumblr_token.py  Tumblr OAuth
    bulk_accounts.py     bulk import, merge, list
```

The browser-driven Selenium tool that used to ship separately is now `fbtool/`,
reached through the FB Engine page. `python fbtool/fbengine.py` still opens it in
a window of its own if you need to debug it in isolation.
