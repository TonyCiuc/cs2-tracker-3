# cs2tracker

A CS2 skin market tracker and investment Portfolio for one owner's Steam accounts, run on a Raspberry Pi. This file is the domain glossary only: no implementation detail.

## The book

**Workbook**:
The owner's record of what they hold, how many and what each cost, dated 5 Aug 2026. The Portfolio follows it; Steam's inventory reads are matched to it.
_Avoid_: spreadsheet, sheet

**Holding**:
One item name on one account in the Portfolio, with its count of Copies; its cost each is the average of its Copies' costs.
_Avoid_: item, position, row

**Copy**:
One physical item behind a Holding: a Steam inventory item (named by Steam's asset id) or a Workbook entry not yet matched to one. Each Copy has its own cost, or No cost yet.
_Avoid_: asset (Steam's id names a Copy, it is not the term), unit

**Recorded cost**:
A Copy's cost read from a record of that very Copy: its Redemption, its Steam Market or marketplace purchase, or an opening's or trade-up's parts that all have one. It fills a Copy with no cost by itself, and is shown beside a cost you gave it rather than replacing it (unless yours is the same to the penny).
_Avoid_: proposal, suggestion (nothing waits for a tap), market price (that is Worth)

**No cost yet**:
A counted Copy with no cost: it is in the Worth, never in what was paid or the profit. Listed, folded, at the bottom of the Portfolio and counted nowhere until opened.
_Avoid_: unknown, zero (a cost of £0 is a cost)

**Primary marketplace**:
The one marketplace every figure is on (since 21 Oct 2026): Worth, profit, Home, the Portfolio, the Inventory, Tokens and the item chart. An item it has no price for is unpriced and left out of the totals, never priced from another marketplace. The small marketplace logos on each item show one other marketplace at a time.
_Avoid_: default marketplace, main market, best price (that was the Worth before 21 Oct)

**Historic Purchases**:
The tab of your trade history (Timeline and Graphs): what you bought, sold, traded and opened. Called Changes until 21 Oct 2026; its route is still `changes`.
_Avoid_: Changes, history tab

**Origin**:
How a Copy came to the owner: a Redemption, a Market purchase, a marketplace purchase, unboxed, a trade-up, a trade, a drop, or the Workbook.
_Avoid_: source (a price source is a different thing), where from, came from

**Counted**:
A Copy that counts in its Holding's number and worth, once (one asset id on one account; an item taken out of a Storage Unit replaces its stored Copy). A Copy can be known to the Portfolio and still not counted: its "Keep" undone (not in the Workbook), answered Not mine, or not marketable and hidden on 9 Oct.
_Avoid_: in the Portfolio (ambiguous: a known Copy may not count), tracked

**Add to Portfolio**:
Counting Copies the Inventory shows at a price the owner types, which becomes each added Copy's cost; one Add is one answer, undone whole in the Inventory.
_Avoid_: import, keep (Keep is the answer, given by itself, that counts a Copy not in the Workbook)

**Watched account**:
Someone else's Steam account you follow in the Inventory tab, by its public inventory; never one of yours, never part of the Portfolio, its Worth, Historic Purchases or Tokens.
_Avoid_: public account (the old "add a public account" is gone), friend, tracked account

**Hidden item**:
An item name the owner hid from the Portfolio list, on every account. It stays in the Portfolio; whether worth, paid and profit count it is the owner's switch. The chart always counts it, and it is never listed as a mover.
_Avoid_: removed, deleted, Not mine (Not mine takes a Copy out for real)

**Price read**:
One price the app read for an item from a marketplace, at a time (a row of price_points). CSFloat reads each held item every few hours; Skinport's whole market is read about once a day. A day's price (the charts, the ticker) is the last read of that day.
_Avoid_: tick, quote, snapshot

**Price move**:
How a held item's price changed over 24 h, 7 days or 30 days, read by read on the Primary marketplace: from the last Price read before the span (at most one more span back) to the newest one. Its money is the price change times the Copies held, before fees. Listed in the Portfolio's Moves tab and Home's Biggest moves card. Not the moves ticker or "What moved since…", which use a day's price and the after-fees worth. It is read on the marketplace that values the item in the Portfolio: the Primary marketplace, or the one that fills its gap.
_Avoid_: mover (the daily lists), change (the Portfolio's "since your last look")

**First seen**:
The day the app first found an item in one of your accounts (its earliest Copy's holding). The Moves tab's default span: the item's price that day, or the nearest day after it with one, to its price now, times the Copies held. Not when you bought it (that is its cost's date), and not the first Price read the app ever stored (some history was read in from before your accounts were linked).
_Avoid_: bought on, added, since purchase

**Biggest jump**:
The largest step between two Price reads within a Price move, in its direction; it is timed by the read that saw it, and the price changed between that read and the one before.
_Avoid_: spike, the time it went up (the time is when it was read)

## Tokens

**Token**:
A CS2 Major tournament token bought on the Steam store (e.g. "100 Cologne 2026 Tokens") and spent in the game's Major shop.
_Avoid_: credit, coin, star

**Token purchase**:
One Steam store transaction that bought Tokens, with what was paid in money.
_Avoid_: top-up, Purchase (that is a Steam Market purchase)

**Redemption**:
Tokens spent on one item in the Major shop, giving one Copy; a later refund reduces the Tokens it cost.
_Avoid_: purchase, buy

**Held by name**:
A Redemption whose Copy no inventory read matched by asset ID, while the account still holds that item (a Copy moved into a Storage Unit gets a new asset ID, so Workbook copies never match). Counted as held, never as proven; earliest Redemptions first, and never more than the copies held.
_Avoid_: matched, owned

**Token cost**:
What a Redemption cost in money: its Tokens (less any refund) times the rate actually paid for that tournament's Tokens (money paid divided by Tokens bought), kept to a fraction of a penny.
_Avoid_: token price, flat rate

**Tokens left**:
An account's Token balance as Steam itself states it after the latest Redemption; bought minus spent is only a cross-check.
_Avoid_: balance (on its own), remaining credits

**Unpaid tokens**:
Tokens redeemed beyond those the owner bought (rewards, gifts); counted separately so they never dilute the Token cost of paid ones.
_Avoid_: free tokens, bonus tokens

**Item kind**:
What a redeemed item is: Sticker, Charm, Souvenir weapon, or a kind Steam names that the app has not met before (kept, never forced into "other").
_Avoid_: type, skin type, category

**Finish**:
A Sticker's look: Paper, Glitter, Holo, Foil, Gold or Embroidered. "Ranked" and "Champion" are tags on top of a Finish, not Finishes.
_Avoid_: rarity, quality

**Souvenir weapon**:
A weapon skin with the Souvenir prefix, from a souvenir package or from the Major shop.
_Avoid_: souvenir gun, souvenir skin

## Patterns

**Pattern**:
The number that fixes one Copy's look: a weapon skin's pattern template (0 to 1000) or a charm's pattern number.
_Avoid_: seed, paint seed, template (in anything the owner reads)

**Pattern Archive**:
The app's own reference of skins whose value depends on their Pattern, with each skin's tiers of Patterns and how sure each tier is.
_Avoid_: pattern database, index

**Pattern-sensitive skin**:
A skin the Pattern Archive covers: two Copies of it can be worth very different amounts because of their Patterns.
_Avoid_: pattern skin, rare skin

**Notable pattern**:
A Pattern the Pattern Archive ranks in one of that skin's tiers.
_Avoid_: rare pattern, good seed

**Typed pattern**:
A Pattern the owner entered by hand for a Copy Steam cannot show (in a Storage Unit, or a Workbook entry), always marked as typed.
_Avoid_: manual seed, guessed pattern

## The first screen

**Worth**:
What all the Holdings in view would bring if sold today: each at its own best place to sell, after that marketplace's fee. The Portfolio's big number, and Home's.
_Avoid_: value (on its own), total, balance

**Last look**:
The day the owner last opened the Portfolio or Home. "Since your last look" compares Worth with that day; later looks the same day keep comparing with it.
_Avoid_: last visit, since yesterday (unless it was)

**Bulk item**:
An item held 10 or more times across the accounts in view, looked at as one stack: where to sell it, its break-even and whether that many can sell.
_Avoid_: stack (on its own), bulk holding

**Market value**:
What the last 30 days of Skinport sales of its ~1,700 most-traded items are worth at one day's sale prices, in pounds. Every reading prices the same items in the same numbers, so a change is a change in price. Read once a day; a day without new Skinport sales is left out. Home's market card.
_Avoid_: market cap (nobody knows how many of each item exist), market index (the old "94": the market's last 30 days against its last 90, still behind the "vs mkt" chips)

## Storage

**Backup**:
A copy of one of the two databases, checked and compressed, made every 2 weeks or by Back up now; the newest 6 are kept. It is made only when the SD card has room for it.
_Avoid_: snapshot (the one-off copies taken before a Workbook step), update copy

**Update copy**:
The copy of the app folder taken just before an update, without the Backups; the way back if an update goes wrong.
_Avoid_: backup (on its own)

**Thinning**:
Keeping one price a week instead of one a day, once prices are over 90 days old, for items neither held nor watched.
_Avoid_: pruning (that deletes outright), compacting (folding raw price reads into days)

## Storage Units, trades and Snipes

**Storage Unit read**:
One read of every Storage Unit on one account through CS2's Game Coordinator, pressed by you; it counts each copy found in a unit, retires that account's Stand-ins, and is undone as one.
_Avoid_: storage scan, storage sync

**Stand-in**:
A Workbook copy counted in place of a copy Steam could not show (a stored copy); a real copy of the same item retires it, linked, so Undo can bring it back.
_Avoid_: placeholder, fake copy

**Trade cost**:
A Copy's Recorded cost from your own trades: a marketplace purchase first, a Steam Market purchase otherwise.
_Avoid_: market price (that is Worth)

**Snipe target**:
One item you are waiting for, with the float window, Patterns or phases, price range and good-buy price you want; checked on CSFloat in the background.
_Avoid_: watch, alert (an alert is what a Good buy raises)

**Good buy**:
A live listing that fits a Snipe target at or below its good-buy price.
_Avoid_: deal, steal

## Your trade history

**Timeline**:
Everything that came in or went out, newest first, built from the histories already read (Market, inventory history, trades, marketplaces, tokens, Storage Unit reads); one row is one event.
_Avoid_: log, activity feed

**Event**:
One row of the Timeline: a purchase, sale, trade, opening, trade-up, drop, token or read, with the items on each side and its money.
_Avoid_: transaction (a trade has no money), change (a Change is one Copy that left or arrived)

**Answered by themselves**:
Each Copy that left or arrived given the answer you would tap, as soon as it is found; its Event's window says "Answered automatically", with its Undo, and an answer you undo is never given again by itself.
_Avoid_: auto-confirm, auto-approve

**Price that day**:
The recorded daily price of an Event's item on its day (or the nearest earlier day within a week), its marketplace named; never today's price, which is always labelled an estimate.
_Avoid_: historical value, price then (too vague)


## Market Search

**Market Search**:
The Home card that searches every item any ticked marketplace prices, shown as item cards, each with every ticked marketplace's latest price for it underneath.
_Avoid_: global search (the top bar's box opens one item), price comparison

**Asking price**:
The cheapest tradable listing of an item on one marketplace, as of that marketplace's last Confirmed read; "none listed" when it has none. Never a sold price. Skinport's are its tradable listings from 24 Oct 2026 (before, trade-locked ones only, about 5% cheaper).
_Avoid_: lowest ask (in prose), price (alone), min price

**Inspect (a listing)**:
Open one real Steam Market listing in CS2 with its Inspect in Game link, from any Steam account; the item is not owned. Market Search's Inspect lists the cheapest such listings of an item with their float, pattern, stickers and Steam's pictures. Never a made-up item.
_Avoid_: preview, gen code, 3D view

**Item picture**:
An item's picture, by its name, the same in every section: the copy kept on the Pi, else Steam's own picture address. A Waxpeer picture is shown only as a kept copy; the app keeps one of every picture it knows (filled in the background). Steam's picture for every item comes weekly from the **item list** (a public list of every CS2 item, built from the game files) and replaces a Waxpeer one. One module answers it (steam/icons.pictures); the page has one helper (itemPic).
_Avoid_: icon (in prose), image, thumbnail

**Cheapest price**:
On a Market Search card: the lowest up-to-date Asking price among the ticked marketplaces, skipping one over 40% below every other. What you would pay, not what you would receive.
_Avoid_: best price, worth

**Saving**:
How much less the Cheapest price is than the next up-to-date marketplace's price for the same item; none when two marketplaces share the cheapest price.
_Avoid_: profit, gap (a Price Gap is buying on one marketplace and selling on another)

**Confirmed**:
When a marketplace's read last answered with an item's price, changed or not. Market Search dates each price by it, so a price that hasn't moved isn't shown as old.
_Avoid_: updated, changed (a price can be confirmed without changing)

## Smart

**Call**:
What the item window advises for one item: Buy, Sell, Wait (or Hold), Check first, or No call. It comes from the cash marketplaces' prices and Skinport's real sales, never from Steam's wallet prices, and says why.
_Avoid_: score, signal, rating

**Usual price**:
An item's usual cheapest listing: the median day of the last 30 days the app recorded, over the cash marketplaces that price it now. Buy and Check first measure how far today's cheapest listing is under it.
_Avoid_: average price, fair price, Worth (that is what you would get for it)

**Shelf**:
One of Smart's four lists of the market: Buy, Sell, Wait and Check first, each holding every item whose Call puts it there, strongest Call first. An item with No call is on no shelf and only counted.
_Avoid_: category, bucket, tab

**Trending**:
An item whose Skinport sales this week are at least 20% over its usual weekly rate this month, with at least 5 sales this week. A switch on every Shelf.
_Avoid_: hot, popular, Steam Trending (Home's card: Steam's 24h units sold)
