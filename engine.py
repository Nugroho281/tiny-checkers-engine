# tiny-checkers entry: 4KB checkers engine (alpha-beta + TT + quiescence).
# Bitboards over the 32 dark squares, sq = rank*4 + (file>>1). Black = side 0.
# A move is (pm, caps): pm = from | to<<5 | crowns<<10, caps = captured mask.
# Fixed-node iterative deepening, 9k nodes/move. Evidence: this exact code
# scored mean Elo 1237 over 7 practice trials (1198-1293). A 160k-node budget
# was tried and REJECTED: it burns the 360 s trial clock in 3-4 games
# (trials t5/t6 rerun at 160k: Elo 373/330, 18/14 losses on time).
import json, os, sys, urllib.request, urllib.error

BUDGET = int(os.environ.get("CK_NODES", "9000"))
KINGV = int(os.environ.get("CK_KINGV", "130"))
TRADE_DIV = int(os.environ.get("CK_TDIV", "96"))
MANV = 100
MATE = 100000
FILES = "abcdefgh"
STEP = [-1] * 128
JUMP = [-1] * 128
for _s in range(32):
    _r = _s >> 2
    _f = (_s & 3) * 2 + (_r & 1)
    for _d, (_dr, _df) in enumerate(((1, -1), (1, 1), (-1, -1), (-1, 1))):
        _r1, _f1 = _r + _dr, _f + _df
        if 0 <= _r1 < 8 and 0 <= _f1 < 8:
            STEP[_s * 4 + _d] = _r1 * 4 + (_f1 >> 1)
        _r2, _f2 = _r + 2 * _dr, _f + 2 * _df
        if 0 <= _r2 < 8 and 0 <= _f2 < 8:
            JUMP[_s * 4 + _d] = _r2 * 4 + (_f2 >> 1)
ADV = [0, 0, 2, 4, 7, 11, 16, 0]
PM = [0] * 32
PK = [0] * 32
for _s in range(32):
    _r = _s >> 2
    _f = (_s & 3) * 2 + (_r & 1)
    _m = ADV[_r]
    if 2 <= _r <= 5 and 2 <= _f <= 5:
        _m += 3
    if _f == 0 or _f == 7:
        _m -= 1
    if _r == 0:
        _m += 8 if _f in (2, 6) else (4 if _f == 4 else 0)
    PM[_s] = _m
    _c = min(_f, 7 - _f) + min(_r, 7 - _r)
    PK[_s] = 3 * _c - 6

NODES = 0
LIMIT = 0
LASTD = 0
TT = {}
KIL = [0] * 256
KILC = [0] * 256
HIS = [0] * 2048


class Abort(Exception):
    pass


def _jmp(a, s, kg, sd, occ, th, tk, out):
    f0 = 0 if kg or sd == 0 else 2
    f1 = 3 if kg else f0 + 1
    any_ = False
    for d in range(f0, f1 + 1):
        l = JUMP[s * 4 + d]
        if l < 0 or (occ >> l) & 1:
            continue
        mid = STEP[s * 4 + d]
        if not (th >> mid) & 1:
            continue
        any_ = True
        t = tk | (1 << mid)
        if not kg and ((sd == 0 and l >= 28) or (sd == 1 and l < 4)):
            out.append((a | (l << 5) | 1024, t))
        else:
            _jmp(a, l, kg, sd, occ & ~(1 << mid), th & ~(1 << mid), t, out)
    if not any_ and tk:
        out.append((a | (s << 5), tk))


def gen(b, w, k, sd):
    us = b if sd == 0 else w
    th = w if sd == 0 else b
    occ = b | w
    ms = []
    m = us
    while m:
        lb = m & -m
        s = lb.bit_length() - 1
        m ^= lb
        kg = (k >> s) & 1
        jl = []
        _jmp(s, s, kg, sd, occ ^ lb, th, 0, jl)
        ms += jl
    if ms:
        seen = set()
        res = []
        for mv in ms:
            if mv not in seen:
                seen.add(mv)
                res.append(mv)
        return res
    m = us
    while m:
        lb = m & -m
        s = lb.bit_length() - 1
        m ^= lb
        kg = (k >> s) & 1
        f0 = 0 if kg or sd == 0 else 2
        f1 = 3 if kg else f0 + 1
        for d in range(f0, f1 + 1):
            t = STEP[s * 4 + d]
            if t >= 0 and not (occ >> t) & 1:
                cr = 1024 if (not kg and ((sd == 0 and t >= 28) or (sd == 1 and t < 4))) else 0
                ms.append((s | (t << 5) | cr, 0))
    return ms


def ev(b, w, k, sd):
    mat = 0
    pos = 0
    m = b
    while m:
        lb = m & -m
        s = lb.bit_length() - 1
        m ^= lb
        if (k >> s) & 1:
            mat += KINGV
            pos += PK[s]
        else:
            mat += MANV
            pos += PM[s]
    m = w
    while m:
        lb = m & -m
        s = lb.bit_length() - 1
        m ^= lb
        if (k >> s) & 1:
            mat -= KINGV
            pos -= PK[31 - s]
        else:
            mat -= MANV
            pos -= PM[31 - s]
    pc = (b | w).bit_count()
    t = mat * (24 - pc)
    tr = t // TRADE_DIV if t >= 0 else -((-t) // TRADE_DIV)
    sc = mat + pos + tr
    return sc if sd == 0 else -sc


def do_move(b, w, k, sd, pm, caps):
    f = pm & 31
    t = (pm >> 5) & 31
    if sd == 0:
        nb = (b ^ (1 << f)) | (1 << t)
        nw = w & ~caps
    else:
        nw = (w ^ (1 << f)) | (1 << t)
        nb = b & ~caps
    nk = k & ~caps
    if (k >> f) & 1:
        nk ^= (1 << f) | (1 << t)
    elif (pm >> 10) & 1:
        nk |= 1 << t
    return nb, nw, nk


def has_cap(b, w, k, sd):
    us = b if sd == 0 else w
    th = w if sd == 0 else b
    occ = b | w
    m = us
    while m:
        lb = m & -m
        s = lb.bit_length() - 1
        m ^= lb
        kg = (k >> s) & 1
        f0 = 0 if kg or sd == 0 else 2
        f1 = 3 if kg else f0 + 1
        for d in range(f0, f1 + 1):
            l = JUMP[s * 4 + d]
            if l >= 0 and not (occ >> l) & 1 and (th >> STEP[s * 4 + d]) & 1:
                return True
    return False


def has_step(b, w, k, sd):
    us = b if sd == 0 else w
    occ = b | w
    m = us
    while m:
        lb = m & -m
        s = lb.bit_length() - 1
        m ^= lb
        kg = (k >> s) & 1
        f0 = 0 if kg or sd == 0 else 2
        f1 = 3 if kg else f0 + 1
        for d in range(f0, f1 + 1):
            t = STEP[s * 4 + d]
            if t >= 0 and not (occ >> t) & 1:
                return True
    return False


def neg(b, w, k, sd, q, gp, dep, al, be, ply):
    global NODES
    NODES += 1
    if LIMIT and NODES >= LIMIT:
        raise Abort
    if q >= 40:
        return 0
    if gp >= 400:
        return 0
    if ply >= 128:
        if not has_step(b, w, k, sd) and not has_cap(b, w, k, sd):
            return -MATE + ply
        return ev(b, w, k, sd)
    if dep <= 0 and not has_cap(b, w, k, sd):
        if not has_step(b, w, k, sd):
            return -MATE + ply
        return ev(b, w, k, sd)
    if dep < 0:
        dep = 0
    left = 400 - gp if gp > 272 else 0
    key = (b, w, k, sd, q, left)
    e = TT.get(key)
    ttm = -1
    ttc = 0
    if e is not None:
        if e[1] >= dep:
            s = e[0]
            if s > MATE - 128:
                s -= ply
            elif s < -MATE + 128:
                s += ply
            if e[2] == 1 or (e[2] == 2 and s >= be) or (e[2] == 3 and s <= al):
                return s
        ttm = e[3]
        ttc = e[4]
    mv = gen(b, w, k, sd)
    if not mv:
        return -MATE + ply
    cap = mv[0][1] != 0
    if dep <= 0 and not cap:
        return ev(b, w, k, sd)
    sc = []
    for pm, caps in mv:
        if pm == ttm and caps == ttc:
            sc.append((6 << 30, pm, caps))
        elif caps:
            sc.append(((5 << 30) + (caps.bit_count() * 4 + (caps & k).bit_count()) * 2 + ((pm >> 10) & 1), pm, caps))
        elif (pm >> 10) & 1:
            sc.append((4 << 30, pm, caps))
        elif pm == KIL[ply * 2] and caps == KILC[ply * 2]:
            sc.append(((3 << 30) + 1, pm, caps))
        elif pm == KIL[ply * 2 + 1] and caps == KILC[ply * 2 + 1]:
            sc.append((3 << 30, pm, caps))
        else:
            sc.append((HIS[sd * 1024 + (pm & 1023)], pm, caps))
    sc.sort(reverse=True)
    a0 = al
    best = -MATE - 1
    bpm = sc[0][1]
    bcaps = sc[0][2]
    for _j, (_, pm, caps) in enumerate(sc):
        nb, nw, nk = do_move(b, w, k, sd, pm, caps)
        if _j == 0:
            s = -neg(nb, nw, nk, sd ^ 1, 0 if caps else q + 1, gp + 1, dep - 1, -be, -al, ply + 1)
        else:
            s = -neg(nb, nw, nk, sd ^ 1, 0 if caps else q + 1, gp + 1, dep - 1, -al - 1, -al, ply + 1)
            if al < s < be:
                s = -neg(nb, nw, nk, sd ^ 1, 0 if caps else q + 1, gp + 1, dep - 1, -be, -al, ply + 1)
        if s > best:
            best = s
            bpm = pm
            bcaps = caps
        if s > al:
            al = s
        if al >= be:
            if not caps and not ((pm >> 10) & 1):
                if not (KIL[ply * 2] == pm and KILC[ply * 2] == 0):
                    KIL[ply * 2 + 1] = KIL[ply * 2]
                    KILC[ply * 2 + 1] = KILC[ply * 2]
                    KIL[ply * 2] = pm
                    KILC[ply * 2] = 0
                HIS[sd * 1024 + (pm & 1023)] += dep * dep + 1
            break
    bs = best + ply if best > MATE - 128 else (best - ply if best < -MATE + 128 else best)
    fl = 3 if best <= a0 else (2 if best >= be else 1)
    TT[key] = (bs, dep, fl, bpm, bcaps)
    return best


def root(b, w, k, sd, q, gp):
    global NODES, LIMIT, LASTD
    mv = gen(b, w, k, sd)
    if len(mv) == 1:
        return mv[0]
    order = mv[:]
    sc = [0] * len(order)
    best = order[0]
    NODES = 0
    LASTD = 0
    for d in range(1, 65):
        LIMIT = 0 if d == 1 else BUDGET
        try:
            al = -MATE - 1
            for i, (pm, caps) in enumerate(order):
                nb, nw, nk = do_move(b, w, k, sd, pm, caps)
                s = -neg(nb, nw, nk, sd ^ 1, 0 if caps else q + 1, gp + 1, d - 1, -MATE - 1, -al, 1)
                sc[i] = s
                if s > al:
                    al = s
        except Abort:
            break
        idx = sorted(range(len(order)), key=lambda i: -sc[i])
        order = [order[i] for i in idx]
        sc = [sc[i] for i in idx]
        best = order[0]
        LASTD = d
        if sc[0] >= MATE - 128:
            break
    return best


def parse_pos(position):
    s = position.split()
    b = w = k = 0
    for i, ch in enumerate(s[0]):
        if ch == 'b':
            b |= 1 << i
        elif ch == 'B':
            b |= 1 << i
            k |= 1 << i
        elif ch == 'w':
            w |= 1 << i
        elif ch == 'W':
            w |= 1 << i
            k |= 1 << i
    sd = 0 if s[1] == 'b' else 1
    return b, w, k, sd, int(s[2])


def sqname(s):
    r = s >> 2
    f = (s & 3) * 2 + (r & 1)
    return FILES[f] + str(r + 1)


def path_of(b, w, k, sd, pm, caps):
    """Reconstruct the jump path for a root move (used once per move)."""
    f = pm & 31
    t = (pm >> 5) & 31
    if not caps:
        return (f, t)
    kg = (k >> f) & 1
    occ = (b | w) & ~caps & ~(1 << f)
    out = []

    def dfs(cur, rem, pa):
        if not rem:
            if cur == t:
                out.append(pa)
                return True
            return False
        f0 = 0 if kg or sd == 0 else 2
        f1 = 3 if kg else f0 + 1
        for d in range(f0, f1 + 1):
            l = JUMP[cur * 4 + d]
            if l < 0 or (occ >> l) & 1:
                continue
            mid = STEP[cur * 4 + d]
            if not (rem >> mid) & 1:
                continue
            r2 = rem & ~(1 << mid)
            if not kg and ((sd == 0 and l >= 28) or (sd == 1 and l < 4)):
                if not r2 and l == t:
                    out.append(pa + (l,))
                    return True
                continue
            if dfs(l, r2, pa + (l,)):
                return True
        return False

    dfs(f, caps, (f,))
    return out[0] if out else (f, t)


def choose(position, gp):
    b, w, k, sd, q = parse_pos(position)
    pm, caps = root(b, w, k, sd, q, gp)
    return "".join(sqname(s) for s in path_of(b, w, k, sd, pm, caps))


if __name__ == "__main__":
    ENV_URL = os.environ.get("MAKEFUN_ENV_URL") or sys.exit("MAKEFUN_ENV_URL is not set")

    def post(path, body):
        req = urllib.request.Request(
            ENV_URL + path, data=json.dumps(body).encode(),
            headers={"content-type": "application/json"})
        try:
            with urllib.request.urlopen(req) as res:
                return json.load(res)
        except urllib.error.HTTPError as e:
            sys.exit(f"{path}: HTTP {e.code} {e.read().decode(errors='replace')}")

    while True:
        g = post("/game", {})
        if g["status"] == "done":
            break
        while g["status"] == "your_move":
            mv = choose(g["position"], g["plies"])
            if mv not in g["legal_moves"]:
                sys.stderr.write(f"GEN MISMATCH {g['position']} chose {mv} legal={g['legal_moves']}\n")
                mv = g["legal_moves"][0]
            g = post("/move", {"game": g["game"], "move": mv})
        print(f"game {g['game']}: {g['outcome']} by {g['reason']} level={g.get('opponent')} clock_left={g.get('clock_left_ms')}", file=sys.stderr)
    print(f"done: {g.get('wins')} won, {g.get('draws')} drawn, {g.get('losses')} lost", file=sys.stderr)
