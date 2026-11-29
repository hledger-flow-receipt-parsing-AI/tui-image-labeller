# TUI requirements

Requirements of the terminal screens of tui-image-labeller. The AI
suggestions inside the receipt labeller (prefill, highlights, …) are in
`hledger-ai/ai_strategy_requirements.md` (UI-\*).
Backup and restore of a finance root (BK-\*) are in
`hledger-preprocessor/requirements.md`.

IDs are stable: never renumber, and retire an ID instead of reusing it.
*(design choice)* marks a decision made while building, not asked for; it
may change.

## Tag backlog (TB)

`hledger_preprocessor --tag-backlog --config config.yaml`: put what is
labelled already in events, give it tags and mark it followable. Screen:
`tui_labeller/tuis/urwid/transactions/tag_backlog_app.py`; state:
`hledger_core.tag_backlog`; files: `hledger_core.transaction_tags`,
`hledger_core.tagging`; runner: `hledger_preprocessor.categorisation.tag_backlog_runner`.

The keys were set by the user on 2026-11-28 (their text is the section
"TUI keys" below); the requirements here follow it. Retired IDs stay in
the list at the end.

### The screen

- **TB-36** The screen holds the column names, the list and one line of
  keys. Nothing else: no panel under the list that repeats what the list
  shows, no title bar, no other windows than the ones a key opens.
  *(design choice: the one line of keys; it shows an error instead when a
  change could not be saved)*
- **TB-1** One TUI goes through the labelled receipts and the bank (CSV)
  transactions, to put them in events, give them tags and mark them
  followable.
- **TB-2** A receipt paid by card and its bank row are one line, so a
  purchase is tagged once. *(design choice)* The bank row is found by
  account, day and amount, unique on both sides.
- **TB-3** A second label of the same receipt (two photos labelled
  separately) is left out. *(design choice)*
- **TB-44** The list holds every item, oldest first. *(design choice)*

### A line of the list

- **TB-6** A line reads `<date> <event> | <bookkeeping category> | <tags> <amount> <csv> <eye> <receipt> <description>`. What `e`, `t`, `f` and
  `c` did is seen on the line itself.
- **TB-7** The event column draws each event as a bar over the lines of its
  days, followed by the event's name (`short:` in `tags.yaml`, else the
  name). A line that is in the event has a short line to the bar, like the
  leaf of a tree (`─┤`); the bar starts with `┐` and ends with `┘`. A line
  put in an event outside its days has the short line and the name
  (`─╴ name`). *(design choice)* Events whose days overlap get bars beside
  each other; without events there is no event column.
- **TB-37** The tags column lists the line's tags one after the other
  (`a, b`). An event is not a tag: it is never in the tags column or in
  the tag window, though `tags.yaml` and the labels store it as one.
- **TB-40** An eye (`👁`) marks a followable line, a receipt (`🧾`) a line
  with a receipt photo.
- **TB-48** A separate icon marks a line that comes from a CSV; the icons
  stand in the order CSV, followable, receipt. *(design choice)* The CSV
  icon is a bank (`🏦`); a receipt with its bank row has it too.
- **TB-8** The bookkeeping category is what the journal books: a bank
  row's one rule of `categorisation_rules.yaml` (`(no rule)`,
  `(several rules)`), a cash receipt's own category, the bank rule for a
  card receipt. *(design choice)*
- **TB-9** Long values are cut with `…` so the columns stay put.
  *(design choice)*
- **TB-10** The highlighted line stays in the middle of the list while
  moving (at the very top and bottom the list does not leave empty rows).

### Events (`e`)

- **TB-12** Events are the entries of `tags.yaml` with a start and end date
  (`from`, `to`).
- **TB-13** `e` opens a window with *new event* and the existing events.
  An event whose days hold the line's date, and that the line is not in,
  is on top with the cursor on it: `e` Enter puts the line in it. Without
  such an event *new event* is on top. *(design choice)* The other events
  follow, the nearest in time first.
- **TB-38** `e` on a line that is in an event takes it out again, without
  a window. *(design choice)* A line that is in several events gets the
  window, with those events on top.
- **TB-14** *New event* asks name, from and to (the dates start as the
  line's date), adds the event to `tags.yaml`, keeping what the file
  holds, comments too, and puts the line in it. *(design choice)* The form
  is under the list, so the list stays in sight.
- **TB-39** While the event is typed, Ctrl+↑/↓ scroll the list, to see the
  transactions that were off screen (the last one of the event, for its end
  date). The line the event is made for stays marked. *(design choice)*
  PgUp/PgDn scroll ten lines.
- **TB-17** A line can be put in an event whatever its date (the event's
  dates may be shorter or longer than the purchases that belong to it):
  every event is in the window.
- **TB-49** In the event window, Shift+Enter on an existing event opens a
  submenu to edit the event, or to delete it with `d`. *(design choice)* A
  terminal cannot tell Shift+Enter from Enter, so `→` opens the submenu
  (Alt+Enter too). Edit asks name and dates in the form of TB-14; with
  another name the lines in the event follow. `d` asks for `d` once more,
  then takes the lines out of the event and the event out of `tags.yaml`.

### Tags (`t`)

- **TB-18** `t` opens a separate window with *new* and the existing tags
  (those of `tags.yaml` and those in use, with how many lines have each).
  Enter puts the tag on the line. *(design choice)* Enter on a tag the
  line has (marked `✓`) takes it off.
- **TB-50** A letter typed in the tag list keeps only the tags that
  contain it, like an autocomplete. *(design choice)* Backspace takes a
  letter back; what matches no tag becomes the name of the new tag.
- **TB-41** The tag list is sorted by alphabet or by frequency; Alt+←/→
  switch, an icon in the window's top right corner shows which.
  *(design choice)* The order is remembered.
- **TB-19** *New* asks the name and adds the tag to `tags.yaml`.
- **TB-42** The tag window can delete a tag. *(design choice)* Delete, and
  Delete once more to confirm, takes the tag off every line and out of
  `tags.yaml`.

### Followable (`f`)

- **TB-22** `f` marks a line followable (traceable): whether others (a
  bank, an insurer) can see the payment. It is a boolean; `f` again removes
  the mark. *(design choice)* A bank row is followable and cash is not
  until the user says otherwise, so the eye shows what holds for the line.

### Category (`c`)

- **TB-51** `c` changes the category of the line. *(design choice)* A
  window lists the categories of `categories.yaml`, found by typing as in
  TB-50; what matches nothing can be made as a new category.
- **TB-52** *(design choice)* The change is made where the journal takes
  the category from: a cash receipt's label; for a bank row (also the row
  of a card receipt) the rule of `categorisation_rules.yaml` that books
  it. When that rule books other lines too, a second window asks "This
  line only" (the line gets a rule of its own, the old rule is narrowed) or
  "All N lines its rule books". The rules stay one rule per transaction.
  A line that several rules match is left to `--categorise-transactions`.

### Editing the receipt (`r`)

- **TB-53** `r` edits the receipt of the line. *(design choice)* The
  labeller opens for that receipt, filled in as it is
  (`--edit-receipt PHOTO`), in the same terminal; when it ends the list
  comes back and is read again. Ctrl+C in the labeller only ends the
  labeller.

### Search (Ctrl+F)

- **TB-23** Ctrl+F puts a search bar above the list, for the selected
  column (the description at first).
- **TB-24** Typing filters the list as each key is typed: only the lines
  whose column matches stay. `*` stands for any characters (`fr*e` finds
  `France`); case does not matter; with several words every word must
  match. *(design choice: the words)*
- **TB-25** Esc goes out of the search; so does Backspace on a bar that is
  empty already.
- **TB-54** After a search, ↑/↓ go through the transactions that are left,
  with the normal keys (`e`, `t`, `f`, `c`, `r`, Enter). *(design choice)*
  The search stays on and its bar stays in sight; Enter does the same
  without moving; Ctrl+F types in the bar again; Esc ends the search.
- **TB-27** The event column is searched by the events' full and short
  names (the events of the line's days and those it is in). *(design
  choice)*

### Columns

- **TB-43** Alt+←/→ select a column; the column names mark it. It is the
  column Ctrl+F searches.
- **TB-45** With a column selected, Shift+←/→ move the line after it: the
  column gets narrower or wider. The position is stored and comes back at
  the next start. *(design choice)* Event, category and tags can be
  resized; date and amount are fixed and the description takes the rest.
  Stored in `.tag_backlog_view.json` in the finance root.
- **TB-46** *(design choice)* The selected column and the line the cursor
  was on come back at the next start too.

### The receipt (Enter)

- **TB-28** Enter on a line with the receipt icon opens the photo of its
  receipt (the cropped photo, else the photo as taken) in the labeller's
  preview window; Esc goes back: typed in the terminal or in the window,
  it closes the photo. The window stays responsive while the list has the
  keys and closes when the TUI ends. Nothing opens in a headless run.

### Saving

- **TB-29** A receipt's tags and events (and `traceable`/`untraceable`)
  are written into its label; only the label's `tags` key changes.
- **TB-30** Tags, events and followable of a bank row without receipt are
  kept in `transaction_tags.yaml` in the finance root. The pipeline adds
  them to the journal (`; tag:, traceable:no`), so hledger and the
  dashboard see them.
- **TB-31** Every change is written when it is made. A save that fails
  says so and keeps the line as it was.

### Keys and speed

- **TB-34** `q` quits. *(design choice)* Esc never quits: it closes the
  receipt, else ends the search.
- **TB-32** Keys typed fast or pasted arrive together: a key that opens a
  window or the search sends the keys after it there, not to the list.
- **TB-33** Moving, `e`, `t`, `f` and typing a search answer at once on a
  backlog of a few thousand lines. *(design choice: the numbers)*
- **TB-55** The first page is there in about a tenth of a second, and
  the list goes on loading, and coming into the screen, while it is in use.
  *(design choice)* The page as it was left is painted before the program
  is loaded; the list as it was read last time takes over within a second
  (keys typed meanwhile are kept); the receipts, CSVs and rules are read
  again by another process, only when one of them changed, and what it
  finds comes into the list with the cursor staying on its line. Kept in
  the finance root: `.tag_backlog_items.json`, `.tag_backlog_page.json`.
  The very first start has no list to show until the first reading is done.
- **TB-47** VS Code's terminal keeps Ctrl+F, Alt+←/→ and Ctrl+↑/↓ for
  itself by default; they reach the TUI with
  `"terminal.integrated.sendKeybindingsToShell": true`. There are no other
  keys for them.

### Retired

Dropped on 2026-11-28 with the user's key list ("no other tui, no other
pollution"):

- **TB-4** Reviewed items leave the list, Enter marks reviewed, `r` shows
  them. (The list holds everything: TB-44.)
- **TB-5** `c`: receipts only / bank rows only.
- **TB-11** Sorting per column (`o`, `O`).
- **TB-15** The event's tag proposed on its own days.
- **TB-16** An active event that Ctrl+e toggles; the list narrowed to an
  event's days and 20% around them (was part of TB-13).
- **TB-20** An active tag that Ctrl+t toggles.
- **TB-21** Quick tags `1`–`9` and the tag editor on Alt+t.
- **TB-26** A search shows reviewed items too.
- **TB-35** Plain keys beside the Ctrl keys (Space, `a`, `/`).

## TUI keys

I don't want a separate window in the bottom (with the same info as in the list.).
e: opens window that asks: new event or \<list of pre-existing events>. User creates that event and the tnx is added to it, or the tnx is added to that event. If an event already exists in that span and the tnx is not assigned to that event that event that spans the tnx is on top of the list so it becomes: e>\<enter> to add it. (and e to take it out again). If event is being typed ctrl+updown allows scrolling through original full list to see the transactions so you can see the latest transaction of an event while you are creating the event if it was still off screen while you started creating the event.
t: asks user to add a tag to transaction. Separate popup with: \<new> or list of existing tags (sorted on alphabet or frequency (alt left right)(icon in top right of that temporary new window)). Also allows deleting tags.
an event is not a tag. (though in the backend it may be stored like that).
f: Followable (tracable or not) just a boolean. (f again removes that followable mark)

For each of these you see it directly in the tui list as:
tags (horizontal list in column)
an eye icon for f
a line (like tree leaf) towards the bar that spans the duration of the event that is followed by the event name.
ctrl F puts search bar on top. Esc goes out of that search menue (or backspace untill no char in search space and backspace is pressed again).
alt left right selects columns
if columnline is selected shift left right moves that column line to make the column wider less wide. That position is stored for later reloads of the tui.

a receipt icon indicates the transaction has an image receipt.
enter on that line opens the image of the receipt (esc goes back to tui again).

q is quit.

That is all no other tui no other pollution.

## Categorise transactions (CT)

`hledger_preprocessor --categorise-transactions --config config.yaml` (or
`-q`): give the uncategorised bank rows a rule each, one rule per
transaction (one-hot). Screen:
`tui_labeller/tuis/urwid/transactions/categorise_app.py`; state:
`hledger_core.categorisation.rules.session`; explanations:
`hledger_core.categorisation.rules.explain`.

The user's text of 2026-11-29 is the section "The user's text" below;
the requirements here follow it. Keys that were there before
(Enter, Tab, Alt+a.., Alt+n, Alt+x, Alt+s, Alt+p, Esc) are in the manual
(H.1) and stay as they were.

### The rule

- **CT-1** The rule being made is on screen as a sentence:
  `Rule: expense where <field> <op> <value>`, one line per condition
  (`and <field> <op> <value>`), with the category under it
  (`Category: …`). Everything the rule will hold is in it.
- **CT-2** The rule is changed in place, on its lines, without Alt keys:
  ← at the start of the value moves the cursor onto the op
  (‹contains›), ← again onto the field (‹payee›); on those, a dropdown
  under the line shows the choices and ↑ / ↓ pick another (the rule is
  checked again); Enter (or →) goes back to the value. Elsewhere ↑ / ↓
  move between the lines (coming onto a line, the cursor lands in its
  value), Shift+Tab switches between the rule and the category, Enter on
  the value goes to the category. *(design choice)* The fields are those
  the rules have (payee, description, counter_account, text, amount,
  own_account, date); the ops contains, starts_with and equals (`any_of`
  only on a line that has it, values between `|`).
- **CT-21** At the end of every condition line stand `−` and `+`: → past
  the end of the value reaches them, Enter (or Space) on `−` removes that
  condition, on `+` adds an `and` condition under it (it starts as
  `‹text› ‹contains›` with no value, the cursor in its value). On the
  rule's only line `−` is grey and → skips it (a rule keeps one
  condition). A line without a value is not part of the rule until a
  value is typed.
- **CT-4** Under the rule: "Takes N uncategorised row(s):" and
  those transactions. When the rule leaves some of the shown group's
  transactions out, one line says how many (they come back later).
  *(design choice)*
- **CT-5** The groups come from the transactions themselves (the exact
  payee, else the start of the description, else the counter account),
  never from the AI; the AI only proposes the category. So the screen
  works the same for a user whose AI is poor or missing.

### One-hot

- **CT-6** One line always says whether the rule keeps every transaction
  at exactly one rule: green when it does; a red banner (white on red)
  when it does not: "✗ NOT ONE-HOT: N row(s) would get 2 rules".
  Such a rule is not saved by Enter.

- **CT-7** The banner explains why, deterministically (by the rules'
  conditions and the transactions' fields, never by a model): per other
  rule (at most two, then how many more) the rule as a sentence with its
  category and how many transactions it takes now, and "Why": when the
  conditions alone prove that one rule's transactions all fall inside the
  other's, that (`every row of #1 also matches this rule: 'voorbeeld supermarkt' contains 'voorbeeld'`); else, for the first row both match,
  per rule which field value makes each condition true
  (`payee 'Voorbeeld Supermarkt' contains 'Voorbeeld'`).
  *(design choice: the limits)*

- **CT-8** The banner says, in the user's words, what each key gives the
  rows before one is chosen: `Alt+w: the white rows (N) and the white-yellow rows (M) get <this rule's category> (they had: none, <their categories>)`, and which other rule then books no row any more;
  `Alt+y: the white-yellow rows (M) keep <their categories>; the white rows (N) get <this rule's category>`. When both sides have the same
  category it says `Same category either way: Alt+w / Alt+y only decide which rule books the white-yellow rows.` Rows a choice would leave
  without a rule, or still at two, are named. The result is worked out by
  making the change on a copy of the rules with the same code that saves
  it, so what is shown is what happens.

- **CT-9** After a save the status line says what changed (the rule, the
  rules narrowed and what they keep). *(design choice)* The status line
  is in the bar at the bottom, above the keys, so a tall explanation never
  pushes it off the screen.

- **CT-13** Back from the category tree (Alt+n), after creating or
  picking a category, the status says
  `Category <path>: press Enter to store, Alt+n to change.` A status about
  the category ("Unknown category …: Alt+n creates it.", "Type a
  category …") goes as soon as the category is changed, so it never speaks
  about a category that is not there any more. (User, 2026-11-29: see the
  second text below.)

- **CT-14** Colours: the rows this rule takes ("Takes N uncategorised
  row(s)") are white: they get this rule's category either way. The rows
  another rule has too are listed once, under "N row(s) #27 has too",
  each with the left half of what the terminal shows in white and the
  right half in yellow: Alt+w gives them the white category, Alt+y keeps
  the yellow one. In the sentences this rule's category is white, the
  other rules' categories are yellow. The order: the other rules and
  "Why", the Alt+w / Alt+y / Alt+g lines, then the white-yellow rows, as
  many as the screen shows (so a short terminal cuts rows, never the
  sentences). *(design choice: at most 200 rows are built.)*

- **CT-15** Alt+g gives the rows of the other rule (the yellow side)
  another category, when they are categorised wrong: a prompt in the
  bottom bar `Category for #27 (13 row(s)): <its category now>` with Tab
  completion, the matches under it and Alt+n for the tree; Enter saves
  (only the category of that rule changes, so the rules stay one-hot;
  the file is written at once), Esc stops. With several other rules,
  Alt+g again asks for the next one. While it asks, the other Alt keys do
  nothing. The status says what changed
  (`#27 now gives its 13 row(s) <new> (was <old>).`). The user's own
  rule is changed as before (its category and conditions).

### The rows

- **CT-16** The rows under "Takes N uncategorised row(s)" are a list that
  fills the room the screen has: never a limit while they fit, the rest
  is reached by scrolling. ↓ from the category goes into the list (after
  the choices of CT-24, when there are any); ↓ / ↑
  go through the rows and loop (after the last the first, before the
  first the last); Shift+Tab goes back to the category. Enter saves, as
  everywhere. *(design choice)* The one-hot line and the explanation stay
  under the list, above the bottom bar: on a short terminal the list
  gives up rows first.

### The category

- **CT-24** In the category, ↓ fills in the next choice and ↑ the one
  before; typing then goes on from the category filled in, Enter saves
  it. The choices are the AI suggestions while nothing is typed (the best
  one is in the field to begin with: ↓ ↓ gives the second) and the
  matching categories once something is typed (the dropdown under the
  field; its list stays as it is while going through it). The one filled
  in is marked in the AI suggestions line or in the dropdown. ↑ before the
  first choice brings back what was typed; ↓ after the last goes on to
  the rows. *(design choice: the AI suggestions as the choices before
  anything is typed, since Alt+a.. are gone.)*
- **CT-25** A category typed that does not exist, with one that does one
  letter away at the same depth (one letter added, dropped or changed in
  one part: `abbonnement` / `abonnement`), shows that one in the dropdown
  under the field, after the matches: "`<existing>` one letter off what
  you typed: `<typed part>`", the letter that differs marked (magenta) in
  whichever of the two has it. ↓ fills it in like any choice. Enter on the
  unknown category names it in the status ("…; one letter off, it exists:
  … (↓ fills it in). Alt+n creates …"). The Alt+w and Alt+y lines mark
  the letter where this rule's category and the other rule's are one
  letter apart. *(design choices: a digit changed into another digit
  does not count — years and numbered categories differ on purpose — nor
  does an empty part while typing `a:`; the dropdown lags no key behind
  any more: it was drawn before the matches were worked out again.)*
- **CT-26** When the category in the field has a part that exists with
  siblings one letter apart that exist too (followed along a chain:
  `abonement` / `abonnement` / `abbonnement`), a line under the field
  asks: "Both X and Y exist, one letter apart. Collapse into 1 option?
  Alt+m: pick the one that stays." Alt+m lists them in the bottom bar,
  most used first, each with its rules and rows; ↑ / ↓ pick, Enter
  collapses into the one picked: the sub-categories of the others are
  added under it, their rules get it instead (the same rows, so one-hot
  stays), then they are removed from categories.yaml; the category in
  the field follows. Esc keeps them apart: not asked again this session.
  *(design choices: siblings only, the same depth and parent; receipt
  labels that use a removed spelling are not changed; the order merge →
  rules → remove leaves every category a rule needs when a step fails.)*
- **CT-27** Alt+n's new-category screen, while adding: the category typed
  is shown in the tree itself, where it will be (siblings alphabetical),
  its new branches and leaf highlighted with the typing cursor in the part
  being typed; what exists already looks as always (also a part of what
  is typed that exists). Under the tree only "Enter create Esc stop
  adding" (and an error when a save fails). There is no "Add under …" /
  "creates …" preview and no look-alike or same-name warning, so a
  look-alike is created with one Enter (CT-26 asks to collapse it
  afterwards). This screen is the same in the receipt labeller.
- **CT-30** Ctrl+Delete in a category text (the category, the Alt+g
  prompt, adding in Alt+n's tree) cuts from the cursor up to and
  including the next `:` (up to the end in the last part); on a `:` only
  that `:`. A prefilled AI suggestion becomes text typed: what is before
  the cursor stays. *(design choice: Alt+d does the same, since VS Code's
  terminal sends Ctrl+Delete as Alt+d.)*

### Keys and speed (CT)

- **CT-22** The bottom bar lists the keys that decide or edit and do
  something at that moment (the keys that move the cursor are in the top
  right, CT-28): Alt+w, Alt+y and Alt+g only while the rule overlaps another
  rule. There are no Alt keys for the field, the op, adding or removing a
  condition, taking an AI suggestion or splitting the group (the AI
  suggestions are shown, the best one fills the category).
  *(design choice)* Alt+g follows Alt+w / Alt+y: it only does something
  with a conflict.
- **CT-23** Typing in the rule is never held up by the check of the rule:
  the letters show at once and the rule is checked a moment after the last
  key (0.15 s, *design choice*); a key that saves or decides checks the
  rule as typed first. *(design choice: the numbers, measured on a root of
  about 4000 rows and 300 rules)* A check takes some hundredths of a
  second, saving and going to the next group about a tenth.
- **CT-28** The keys that move the cursor stand in the top right, for the
  place the cursor is at; the keys that decide or edit (CT-22) in the
  bottom right, beside the status. Both are a list, one key a line: its
  icon as a key cap (`←` `→` `↑` `↓` `↑↓`, `⇧⇥` Shift+Tab, `⏎` Enter, `⇥`
  Tab, `⎋` Esc; an Alt key has none), the key's name, what it does
  (`⇧⇥  Shift+Tab rule`); the names are right-aligned so what the keys do
  starts in one column. Never side by side. Top right, on a value: Left
  op, Right − / + icons (+ icon on the only line), Up line above, Down
  line below (category from the last line), Shift+Tab and Enter
  category. On a field or op: Up/Down pick field / op, Left / Right the
  part beside it, Enter value. On − or +: Left / Right the part beside
  it, Up / Down as on the value, Shift+Tab category. In the category: Down
  next choice (rows after the last), Up choice before (as it was, from the
  first choice; else rule), Shift+Tab rule. In the rows: Up/Down rows,
  Shift+Tab category. In the Alt+g prompt: Down / Up through its choices.
  *(design choices: Alt+p, back to the group before, stays bottom right as
  it is the same wherever the cursor is; while Alt+m's list is open its
  keys are the bottom-right list and the top right is empty.)*
- **CT-29** Alt+u takes the last change back, and Alt+u again the one
  before, as far back as the screen was opened: a saved rule (Enter,
  Alt+w, Alt+y: the rule leaves the rules file again and the rules it
  narrowed are as they were), another category by Alt+g, Alt+s / Alt+p, a
  condition added or removed, a field or op picked, what was typed in the
  rule or the category. Undoing a saved rule shows its group again with
  the rule as it was saved, to change it ("go back to the previous rule").
  The status says what was undone. *(design choice)* Typing is one step
  per burst (keys within a second of each other in the same field, picks
  on the same field or op), so an undo takes back a word, not a letter. A
  collapse of spellings (Alt+m) also changes `categories.yaml`: it is not
  undone, and Alt+u never goes back past it. A new category made in the
  tree (Alt+n) stays in `categories.yaml`; the save that categorises the
  very last group still closes the screen, so that one is not undone
  there.

### The user's text

For the quick categorisation I sometimes get a message:
"Another rule already covers this, do you want that other rule to win or do you want this one to yield?"

But to me it is not clear at all what the rule is I am currently evaluating, I just happen to see groups of transactions that I think indeed should be categorised together (I assume because the private AI did that well), however, for users for which the AI does not work well, I think it would be nice if they clearly see what the rule is they are categorising, and that they can easily change the rule.

Furthermore, I want to see what the other rule is and what other transactions are affected by the no yielding/yield decision, and what the result of the decision is.

I also want a red thing to give a warning if I try to create a rule that violates the one-hot principle and ideally deterministically explain why it violates that. (ps. another chat is updating the website).

Later the same day:

If I press alt+n to create a new category, then press enter, and then it goes back to that categorisation menu, it still says "alt+n" creates it. But then it should just say: "press enter to store" press alt+n to change".

Later again (about the banner on a real root, two rules with the
same category; the user pasted the screen; names from the user's own data
are replaced by `<…>` here):

What is that, I see in the bottom at alt+y 13 rows stay with #27, and then a right arrow to \<a category> (which I believe is the exact the category that I typed. Also I don't see the 13 transactions that are those 13 rows.

And for the alt+w it says 13 rows and they would go to from abonnement to abbonnement but I don't see the 13 rows, it is all quite complicated. I expect:

\<transaction 0> colour white
\<transaction 1> colour white
...
\<transaction n> colour white
Get category SOMETHEING_WHITE if you select W. (they had SOMETHING PURPLE

\<transaction 0> colour yellow
\<transaction 1> colour yellow
...
\<transaction n> colour yellow
Get category SOMETHEING_Yellow if you select y. (they had SOMETHING PURPLE, black and green).

(and the transactions of that are in both rows should be white on left half, yellow on right half.

It seems a bit confusing to me.

(I also want the option to correct some group of the 2 if I see it is wrong.).

Otherwise keep the tui as is.

Asked, the user chose "Each row once, coloured" (the rows this rule
takes white, the shared rows half white and half yellow, one line per
key) and "Re-category the other rule" (one key gives the other rule's
rows another category).

Later again (about a payment provider's group of rows that are really
two shops):

If I press down I want to loop through the transactions (never limit the amount of transactions if it fits on 1 page).

If I press right on a transaction I want to move it to another group. pres right right I want to move it to a 3rd group (never allow me to create a nth group if the n-1 th group does not yet exist. (Pressing left moves it again to the original group. (move the transactions to the right accourding to their group like an indentation. (Also do colou of background per group if I start doing that).

Asked, the user chose "One group after another"; for how a group's rule
picks out its rows they were away ("use your best guess"): a word only
that group has.

Later again:

if I type the rule (e.g. press delete or type \<a payee> it is increadibly slow and it glitches, the letters are not typed untill the whole filter query is completed. At least remove the delay between typing the letters, and ideally also make the query faster.

Remove the alt+f alt +o , alt+i, alt+r, alt+a, alt+x and remove alt+w and alt+y from bottom if they are not appropriate in the scenario.
Just let me go left with the selector to the \<payee> \<description fields and the \<contains> etc. fields and then up and down in the dropdown to create different conditions. Add a - and a +icon at the end to remove or add conditions (gray out the - icon if only one rule).

I now understand the grouping is not the right way to go as I should just modify the rule to only filter the transactions I need.

Later again:

in categories, if I press down down I want it to autocomplete to the 2nd suggestion then I want to continue typing on the category.

Asked about changing the rule, the user chose: "Also add/remove 'and'
conditions" (adds a key for an `and` condition line and one to remove
the line the cursor is on; Alt+f/Alt+o act on the focused line).

Later again (after a banner where the rule's category had one letter
more than the other rule's, and an "Unknown category" line under it):

Can you ensure the tui highlights off by one alternatives, and if both exist (in the same nested depth of some:category:leaf ask: do you want to collapse into 1 option? and then let me pick?

Later again (about the Alt+n screen while adding, with its "Add under …"
and "creates …" lines pasted, then the tree pasted):

that shows a weird space always. Just show the tree on top:

And just higlight the branches and leaf that is created new, nothing else (except for the enter create esc stop adding at the bottom. (don't make special whatever there already is in the catalog.

Later again (the shell prompt in front of the command left out):

move the navigation buttons per position in the TUI for the hledger_preprocessor --config config.yaml --categorise-transactions (add icons for the navigation keys).

to the top right, and the decision/edit buttons still in the bottom.

Later again (after the keys stood side by side in the top right):

The arrow to the right for rule is not clear ( I meant : icon, \<shortcut> \<meaning> as a list not horizontally.

also in bottom make navigation a menu in bottom right as a list, not side by side.

Later again:

Add an alt+U button for undo each action and allow to go back to the previous rule.

Later again:

(Ctrl+delete should eat the whole word up to and including) the next:

### Design choices made while building

Retired: **CT-10** (the order under the banner, and the `unless` and
"keeps N" lines of each way out): replaced by CT-8 and CT-14 on the
user's request of 2026-11-29 ("it is all quite complicated").
**CT-3** (Alt+i / Alt+r add and remove a condition; Alt+f / Alt+o change
field and op): replaced by CT-2 and CT-21 on the user's request of
2026-11-29. **CT-17**, **CT-18**, **CT-19**, **CT-20** (rows moved into
groups made by hand with → / ←, indented and coloured, saved one group
after another, each with a drafted word): dropped the same day, the user
"should just modify the rule to only filter the transactions I need".
Alt+x (split the group) and Alt+a.. (take an AI suggestion) went with
them.

- **CT-11** Typing in the category while the banner is up only renames the
  category in the Alt+w and Alt+y lines; the rows each way out moves do not depend on
  it, so they are not worked out again.
- **CT-12** The check is fast because every row's rules are remembered
  between checks (they change only when a rule is saved, and then only for
  the rows of the rules that changed) and the matcher tests conditions
  and `unless` groups in plain Python (same answers as `rule_matches`:
  `test_rule_matcher.py`; the preview equals what saving does:
  `test_rules_explain.py`). The row list makes the lines it shows only.
  See CT-23 for the numbers.
