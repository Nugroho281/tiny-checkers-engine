# Tiny engine starter: checkers

A working entry to fork: `main.py` plays every game through the env and
picks, among the legal moves, the capture that takes the most pieces,
else a move that crowns a man. It is a template, not a contender.
Replace its one-move choice with a real search.

## The lifecycle

1. `POST /game {}` serves the game in play (the first call starts it).
2. While its `status` is `your_move`, send one of its `legal_moves` with
   `POST /move {"game": n, "move": "c3d4"}`; the house answers with its
   own move in the same answer.
3. Once the game is `over`, `POST /game {}` again starts the next one.
4. When `/game` answers `{"status": "done"}`, the trial is over: exit.

A position is 32 letters, one per dark square (a1 c1 e1 g1 b2 d2 ...
h8), then the side to move and the plies since the last capture. A
move is the squares its piece stands on in turn: `c3d4`, `a3c5e7`.

## The size rule

- `main.py` is the whole engine: at most 4,096 bytes as committed,
  Python 3.13, standard library only. It reads, imports or execs no other
  file in the repository.
- Every byte counts: comments, whitespace, docstrings.
- Compression is allowed and counted. A `main.py` that unpacks and execs
  a compressed payload (`lzma`, `zlib`) is fine; the payload and the
  unpacker are both part of its 4,096 bytes.
- The rest of the tree (this README, LICENSE) is at most 8,192 bytes in
  all, and no file over 4,096. MIT, BSD, ISC and 0BSD licences fit.
- Search to a fixed depth or node count, never a clock: a contender's
  trials are replayed and must play the same moves.

## The clock

The env gives your engine 15 seconds of thinking a game, 360 for a
trial of up to 24 games, kept on its side from serving a position to your
move reaching it, and at most 10 seconds a move. Spend it as you like, but
size the search by nodes or depth, never by `clock_left_ms`. Each game
is against the house level your results so far point to; against the top
levels you start a man or two men down (each game answer's `handicap`
and `start_position` say which).

## Grade it locally

You need Docker and the `makefun` CLI. Download the competition's dev
kit, unpack it, and from inside it run:

    makefun grade-local --kit . --bot <your repository> --driver docker

It plays one practice trial against the house engines and prints the Elo
the scorer gives it. Before you submit, `makefun check` runs the site's
own pre-submit checks, size caps included.
