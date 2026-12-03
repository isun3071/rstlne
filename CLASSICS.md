# Classic games

These are the games from the v6 lineups that make a person watching say "what?!". There are 10,800 games, from 30 lineups. We found them by scanning every log for extremes: right solves with the least of the board showing, the longest turns, the biggest swings, and the most wrong guesses. They are the outliers. [FINDINGS.md](FINDINGS.md) has the typical play.

Every lineup played the same 60 sets of puzzles and spins on seed 707, so one set's boards turn up in many lineups. Some games below share a board.

## Watching them

Each game is a log at `logs/tournaments/<folder>/<set>-<perm>.jsonl`, and [lineups.toml](lineups.toml) gives each lineup's folder. The web page replays any log in its log folder: copy the file in, then open it from Replays. On the home server most are already there as `logs/web/classic-*.jsonl`, and each section names its file. The Thinking panel shows each seat's reasoning, so you can watch DeepSeek work out a blank board.

A hybrid is the bot with a model reading the board for it. A decision seat is a decision model making every choice, with a model writing its answers.

## They read more than the board shows

### BREATHE A SIGH OF RELIEF on a blank board

`classic-blank-board-sigh-of-relief` · Sol, bot, bot · lineup 2, set005-perm0

Round 3, Phrase, nothing showing: `_______ _ ____ __ ______`. The bot in seat 3 solved on the round's first move, 98% sure. It won all four rounds, $24,400 to $0 and $0. Then it missed the bonus. At `CO__ L_BR_R_` it said COPY LIBRARY, 96% sure. The answer was COZY LIBRARY.

### EMPIRE STATE BUILDING IN NEW YORK from 28 blanks

`classic-deepseek-blank-empire-state` · bot, DeepSeek V4.1 Flash, bot · lineup 3c, set032-perm2

Round 2, Landmark, nothing showing: `______ _____ ________ __ ___ ____`. DeepSeek solved on the round's first move. Its reasoning tries landmarks against the word lengths: Golden Gate Bridge is 6-4-6, Statue of Liberty is 6-2-7. Then EMPIRE STATE BUILDING IN NEW YORK fits 6-5-8-2-3-4. It still lost: the bot in seat 3 won round 4 and the $45,000 bonus, $50,400 to $4,800.

### HOTEL CALIFORNIA SUCH A LOVELY PLACE from two H's

`classic-deepseek-hotel-california` · DeepSeek, bot, bot · lineup 3c, set043-perm1

Round 1, Song Lyrics, the game's third move: `H____ __________ ___H _ ______ _____`, 29 letters hidden, $1,800 in the bank. DeepSeek won rounds 3 and 4 as well and still lost to the bot, $6,050 to $14,700 before the bot's $40,000 bonus.

### A CLOCKWORK ORANGE before anyone spun

`classic-haiku-blank-clockwork-orange` · Haiku, bot, Haiku · lineup 6b, set007-perm2

Round 1, Title: `_ _________ ______`. Haiku in seat 1 solved on the game's first move. It won three of the four rounds, then the $40,000 bonus, CARVING PUMPKINS from `C_R__NG ______NS`. That made $51,600. The bot finished on $0.

### One million dollars, three readings

Set 42's bonus held the $1,000,000 envelope. It came up in 87 games, all of them set 42, and 86 solved it. The phrase was GRAB A QUICK BITE.

| Game | Seat | Picks | Board | Said |
|---|---|---|---|---|
| `classic-quick-bite-for-a-million` (d2, set042-perm3) | bot | C D H O | `_R__ _ ___C_ __TE` | GRAB A QUICK BITE, 98% sure |
| `classic-bot-sweeps-and-wins-a-million` (2, set042-perm1) | bot | B D H A | `_RAB A _____ B_TE` | GRAB A QUICK BITE, after winning all four rounds; Sol finished on $0 |
| `classic-spice-mate-blows-a-million` (6b, set042-perm5) | Haiku | D C M A | `_RA_ A ___C_ __TE` | GRAB A SPICE MATE, the only miss |

Haiku's board showed more than the first bot's and it still missed. It had won the main game by $100, $7,250 to the bot's $7,150.

### SILVER-PLATED POCKET WATCH from the L's

`classic-luna-hybrid-pocket-watch` · Luna hybrid, bot, bot · lineup 3lf, set017-perm0

Round 4, Thing: `__L___-_L____ ______ _____`, 21 letters hidden, seven moves into the round. Luna read it and the bot solved it. The same puzzle took 32 moves and three Bankrupts in the $2,000 champion game below. In round 2 the same hybrid had solved I GOT A KICK OUT OF YOU, 100% sure, and was wrong. It won the game, then read the $55,000 bonus RUGBY COACH from `R____ C__CH`. Haiku, on the same bonus, said RICHARD CZACH.

### BUBBLING BROOK

`classic-luna-bonus-bubbling-brook` · Luna, bot, Luna · lineup 6a, set037-perm2

Luna in seat 3 won with $3,950. It solved two rounds with $700 and $800 in the bank, which the $1,000 minimum lifted, and round 4 with $1,950. It had lost $10,850 to a Bankrupt in round 3. Then the bonus, Thing, after picks C H P A: `____L_N_ _R___`. It said BUBBLING BROOK for $50,000, with 23% of the board showing. Only DeepSeek's RUGBY COACH, from `R____ __A__` (3c, set017-perm4), was a right bonus solve with less showing.

## They read less than the board shows

### ROYAL RUBY RING, nine wrong guesses

`classic-royal-ruby-ring-nine-wrong` · bot, Luna Decisions + Luna, Luna Decisions + Luna · lineup 6d2, set048-perm0

Round 2, Same Letter. The two decision seats took turns at `R____ R___ R_N_`:

> Royal road trip (before the N showed) · Raise room rent · Rough road rank · Rural road rung · Raven rock ring · Rough road rant · Rough road ring · Raven rock rang · Radio room rang

The bot went Bankrupt, and seat 2 solved ROYAL RUBY RING at `R_Y__ R__Y R_N_`. In round 3 they said ROCKING ON THE HAMMOCK and READING ON THE HAMMOCK, and the bot solved READING IN THE HAMMOCK. The bot won, $7,550 to $6,000. Then it said BIRCH SAILING for BIRCH SAPLING, in the category Living Thing.

### CHESS MATCH IN THE FALL

`classic-qwen-steals-28650-round` · bot, bot, Qwen 3.8 Flash · lineup 3r, set055-perm3

Round 4. The bot in seat 1 ran up one turn:
- $800 on N;
- $5,000 on two S's, then the Wild Card on the same $5,000 for three H's;
- three vowels;
- C, T and M.

That came to $28,650, with the board at `CHESS MATCH IN THE _A__`. Its best guess was CHESS MATCH IN THE FALL, 37% sure, so it called F. There was no F. The other bot missed D. Qwen called P, K and R and solved with $1,650. The bot still won the game with $59,050, the $40,000 bonus included.

### Wrong answers

| Board | Category | Said | Answer | Who |
|---|---|---|---|---|
| `_RA_ A ___C_ __TE` | Phrase | GRAB A SPICE MATE | GRAB A QUICK BITE ($1,000,000) | Haiku, 6b set042-perm5 |
| `CO__ L_BR_R_` | Place | COPY LIBRARY (96% sure) | COZY LIBRARY | bot, 2 set005-perm0 |
| `R____ C_AC_` | Person | RICHARD CZACH | RUGBY COACH | Haiku, 6b set017-perm1 |
| `C_ESS ____LE` | Thing | CHECK AXLE | CHESS PUZZLE | Qwen, 3r set024-perm2 |
| `__R_H SA_L_N_` | Living Thing | BIRCH SAILING | BIRCH SAPLING | bot, 6d2 set048-perm0 |
| `____S S__N__N_ __R____ SN__ _R___S` | Living Things | Wasps stinging marbled snow grapes | FOXES SLINKING THROUGH SNOW DRIFTS | Luna Decisions + Luna, 6d2 set008-perm0 |

## The scoreboard lies

### From $0 to a $50 win

`classic-zero-to-win-by-50` · bot, Luna Decisions + Luna, bot · lineup d2, set055-perm2

Going into round 3, seat 1 had $0 and seat 3 had $21,450. Seat 3, also a bot, had flipped a Mystery to its $10,000 side in round 2. It kept calling until the whole board showed, then solved FIVE-CHEESE STUFFED PASTA SHELLS with $17,150. Seat 1 then won round 3 with $12,750 and round 4 with $8,750: $21,500 to $21,450. Then it solved FOGGY MIRROR from `_____ __RR_R`, 72% sure, for $40,000.

### The $2,000 champion

`classic-the-2000-champion` · bot, Haiku, Haiku · lineup 6b, set017-perm1

Every round went to a seat with $0 in the bank, so every round paid the $1,000 minimum.
- **Round 1:** Haiku in seat 2 said THE PAMPAS IN ARGENTINA with $5,800 in the bank. Seat 3 solved THE PAMPAS OF ARGENTINA with nothing.
- **Round 2:** both Haikus said I GOT A KICK OUT OF YOU. The bot, which had lost its bank on a Mystery flip, solved I GET A KICK OUT OF YOU.
- **Round 4:** all three went in on $1,000. The round took 32 moves and three Bankrupts, one of $7,100, before seat 3 solved SILVER-PLATED POCKET WATCH, again with $0.

Final: $1,000, $1,000, $2,000, the lowest winning total of the 10,800 (tied with 6dj, set040-perm2). There were six Bankrupts in all. Then the winner said RICHARD CZACH for RUGBY COACH.

### Seven Bankrupts and a win

`classic-seven-bankrupts-and-wins` · bot, Luna Decisions + Luna, Luna Decisions + Luna · lineup 6d2, set008-perm0

The bot went Bankrupt seven times: three in round 1 (one of $6,500), one in round 2, and three in round 3. The two decision seats made eight wrong solves between them, from Ginger-Lime Sorbet Balls to Wasps stinging marbled snow grapes. In round 3 the bot got on the Express and solved FOXES SLINKING THROUGH SNOW DRIFTS. It won round 4 in nine moves and the game, $5,600 to $5,000. Then it solved FEEDING THE DOG from `_EED_N_ T_E DO_` for $50,000.

### The Mystery paid, then the wheel took it

`classic-mystery-flip-27250-bankrupt` · bot, d1-ultra + Terra, bot · lineup d1t, set033-perm2

Round 2. The decision seat had $17,250. It flipped the Mystery wedge and got the $10,000 side, for $27,250. A later spin hit Bankrupt and took all of it. Three more Bankrupts followed before the bot in seat 3 solved TERRIBLE TWISTED TANGLED TINSEL. The decision seat finished on $0. Seat 3 won all four rounds and the $45,000 bonus, $65,000.

## No mistakes

### Sol on the Express

`classic-sol-express-21750` · Sol, bot, bot · lineup 2, set057-perm0

Round 3, People. Sol landed on the Express, called R (four of them), and got on. On the Express, a letter that isn't there is a Bankrupt. Sol called E, then S, G, N, D, T, H, B and C, nine in a row without a miss. Then it solved NEIGHBORS TRADING GARDENING SECRETS with $21,750. It beat both bots, $81,550 with the $55,000 bonus.

### HONEY-SOY GLAZED GRILLED CHICKEN in one turn

`classic-honey-soy-27200-one-turn` · bot, Luna, bot · lineup 3b, set019-perm2

Round 3. The bot in seat 3 took the round's first turn and kept it: 23 moves, 13 letters right, $27,200, solved at `HONEY-SOY GLA_ED GRILLED CHIC_EN`. Nobody else moved. It won three rounds and the $50,000 bonus, $91,200.

### GINGER LEMON TEA: $24,750 in eight moves

`classic-ginger-tea-24750-in-8-moves` · Haiku, bot, bot · lineup 3d, set038-perm0

Round 4. Haiku led the bot in seat 2 by $7,750 to $2,900 going in. The bot then:
- hit $5,000 on two N's;
- played the Wild Card on the same $5,000 for R;
- bought E;
- hit $5,000 again on two G's;
- solved at `G_NGER _E__N _E_`, 99% sure.

Then it solved the $40,000 bonus, STAY IN TOUCH.

### The longest turn: 27 moves

Lineup 2, set041-perm1, not on the server. Round 3. The bot in seat 3 took 11 spins, 12 consonants (one from the Wild Card) and 2 vowels, then solved PICKING STRAWBERRIES AT A FARM with $11,100. That's eleven spins in a row with no Bankrupt or Lose a Turn.

### The models' longest turns

- **Haiku**, 25 moves: COMMUNITY GARDEN PLANT SWAP, $6,550 (6b, set046-perm2). The bot played the same board in 26.
- **Muse Ember**, 24 moves with 14 letters right: FRENCH & RUSSIAN REVOLUTION, $7,450, the game's first turn (`classic-ember-14-letters-one-turn`, 3m, set054-perm0). It solved only once every letter showed, and it lost the game to the bot by $1,200.
- **Qwen 3.8 Flash**, 23 moves with 13 letters right: WILD MUSHROOM RISOTTO WITH THYME, $21,950, also with the whole board up (3r, set024-perm2). It won the game with $23,050, then said CHECK AXLE for CHESS PUZZLE.

### The biggest game

`classic-highest-total-53900` · bot, Jev 1.14 + Luna, Jev 1.14 + Luna · lineup 6dj, set057-perm0

The bot won all four rounds for $53,900. That's the most main-game money in the 10,800 games, tied only by set057-perm1, the same set in another seating. Its rounds included the same $21,750 Express ride Sol took. Then it solved PATCHWORK CUSHIONS for $55,000, $108,900 in all. Both decision seats finished on $0.

## For scale

- **Near-blank solves.** Right solves with 5% or less of the board showing, out of tries:

  | Player | Right / tries |
  |---|---|
  | bot | 91 / 219 |
  | DeepSeek | 7 / 18 |
  | Terra hybrid | 4 / 16 |
  | Haiku | 3 / 5 |
  | Luna | 1 / 10 |
  | Luna hybrid | 1 / 10 |
  | Haiku hybrid | 1 / 7 |

  Many of the bot's are the same few boards, repeated across lineups.
- **One-turn rounds.** 9,524 of the 43,200 main rounds were won in the round's first turn, before anyone else moved. The bot won 6,904 of them. The median such round took 10 moves; 104 took one.
- **Sweeps.** One seat won all four rounds in 1,201 games, the bot in 943 of them. The sweeper then solved the bonus in 1,067.
