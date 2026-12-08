"""아주 작은 QR 코드 생성기 (무선 페어링용 짧은 글자만): 바이트 모드, 오류 정정 L, 버전 1~5.

외부 패키지 없이 쓰려고 직접 구현했다 (알고리즘은 ISO/IEC 18004, Nayuki의 공개 구현을 참고).
encode(text) → [[bool]] (True = 검은 칸), 여백(quiet zone) 없음.
"""

from __future__ import annotations

# 버전: (데이터 코드워드 수, 오류 정정 코드워드 수) — L 등급은 버전 1~5가 모두 블록 1개
EC_L = {1: (19, 7), 2: (34, 10), 3: (55, 15), 4: (80, 20), 5: (108, 26)}
ALIGN = {1: [], 2: [6, 18], 3: [6, 22], 4: [6, 26], 5: [6, 30]}
ECL_BITS_L = 1


def _mul(x: int, y: int) -> int:
    z = 0
    for i in reversed(range(8)):
        z = (z << 1) ^ ((z >> 7) * 0x11D)
        z ^= ((y >> i) & 1) * x
    return z


def _rs_divisor(degree: int) -> list[int]:
    result = [0] * (degree - 1) + [1]
    root = 1
    for _ in range(degree):
        for j in range(len(result)):
            result[j] = _mul(result[j], root)
            if j + 1 < len(result):
                result[j] ^= result[j + 1]
        root = _mul(root, 0x02)
    return result


def _rs_remainder(data: list[int], divisor: list[int]) -> list[int]:
    result = [0] * len(divisor)
    for b in data:
        factor = b ^ result.pop(0)
        result.append(0)
        for i, coef in enumerate(divisor):
            result[i] ^= _mul(coef, factor)
    return result


def _codewords(data: bytes) -> tuple[int, list[int]]:
    for ver, (ndata, nec) in EC_L.items():
        if 4 + 8 + 8 * len(data) <= ndata * 8:
            break
    else:
        raise ValueError("QR에 넣기엔 너무 긴 글자")
    bits = [0, 1, 0, 0] + [(len(data) >> i) & 1 for i in reversed(range(8))]
    for b in data:
        bits += [(b >> i) & 1 for i in reversed(range(8))]
    cap = ndata * 8
    bits += [0] * min(4, cap - len(bits))  # 종료 표시
    bits += [0] * (-len(bits) % 8)
    words = [int("".join(map(str, bits[i:i + 8])), 2) for i in range(0, len(bits), 8)]
    pad = 0xEC
    while len(words) < ndata:
        words.append(pad)
        pad ^= 0xEC ^ 0x11
    return ver, words + _rs_remainder(words, _rs_divisor(nec))


MASKS = [
    lambda x, y: (x + y) % 2 == 0,
    lambda x, y: y % 2 == 0,
    lambda x, y: x % 3 == 0,
    lambda x, y: (x + y) % 3 == 0,
    lambda x, y: (x // 3 + y // 2) % 2 == 0,
    lambda x, y: x * y % 2 + x * y % 3 == 0,
    lambda x, y: (x * y % 2 + x * y % 3) % 2 == 0,
    lambda x, y: ((x + y) % 2 + x * y % 3) % 2 == 0,
]


class _Grid:
    def __init__(self, ver: int):
        self.size = 17 + 4 * ver
        self.m = [[False] * self.size for _ in range(self.size)]
        self.func = [[False] * self.size for _ in range(self.size)]
        self.ver = ver

    def set_f(self, x: int, y: int, dark: bool) -> None:
        self.m[y][x] = dark
        self.func[y][x] = True

    def draw_function(self) -> None:
        n = self.size
        for i in range(n):  # 타이밍 패턴
            self.set_f(6, i, i % 2 == 0)
            self.set_f(i, 6, i % 2 == 0)
        for cx, cy in ((3, 3), (n - 4, 3), (3, n - 4)):  # 찾기 패턴 + 분리 띠
            for dy in range(-4, 5):
                for dx in range(-4, 5):
                    x, y = cx + dx, cy + dy
                    if 0 <= x < n and 0 <= y < n:
                        self.set_f(x, y, max(abs(dx), abs(dy)) not in (2, 4))
        pos = ALIGN[self.ver]
        for i, ay in enumerate(pos):  # 정렬 패턴
            for j, ax in enumerate(pos):
                if (i, j) in ((0, 0), (0, len(pos) - 1), (len(pos) - 1, 0)):
                    continue
                for dy in range(-2, 3):
                    for dx in range(-2, 3):
                        self.set_f(ax + dx, ay + dy, max(abs(dx), abs(dy)) != 1)
        self.draw_format(0)

    def draw_format(self, mask: int) -> None:
        data = ECL_BITS_L << 3 | mask
        rem = data
        for _ in range(10):
            rem = (rem << 1) ^ ((rem >> 9) * 0x537)
        bits = (data << 10 | rem) ^ 0x5412
        bit = lambda i: (bits >> i) & 1 == 1  # noqa: E731
        n = self.size
        for i in range(6):
            self.set_f(8, i, bit(i))
        self.set_f(8, 7, bit(6))
        self.set_f(8, 8, bit(7))
        self.set_f(7, 8, bit(8))
        for i in range(9, 15):
            self.set_f(14 - i, 8, bit(i))
        for i in range(8):
            self.set_f(n - 1 - i, 8, bit(i))
        for i in range(8, 15):
            self.set_f(8, n - 15 + i, bit(i))
        self.set_f(8, n - 8, True)  # 항상 검은 칸

    def draw_data(self, words: list[int]) -> None:
        n, i, total = self.size, 0, len(words) * 8
        right = n - 1
        while right >= 1:
            if right == 6:
                right = 5
            for vert in range(n):
                for j in range(2):
                    x = right - j
                    upward = ((right + 1) & 2) == 0
                    y = n - 1 - vert if upward else vert
                    if not self.func[y][x] and i < total:
                        self.m[y][x] = (words[i >> 3] >> (7 - (i & 7))) & 1 == 1
                        i += 1
            right -= 2

    def apply_mask(self, mask: int) -> None:
        f = MASKS[mask]
        for y in range(self.size):
            for x in range(self.size):
                if not self.func[y][x] and f(x, y):
                    self.m[y][x] = not self.m[y][x]

    def penalty(self) -> int:
        n, m, score = self.size, self.m, 0
        for rows in (m, [list(c) for c in zip(*m)]):  # 같은 색 5칸 이상 연속
            for row in rows:
                run, prev = 0, None
                for v in row:
                    run = run + 1 if v == prev else 1
                    prev = v
                    if run == 5:
                        score += 3
                    elif run > 5:
                        score += 1
        for y in range(n - 1):  # 2×2 같은 색
            for x in range(n - 1):
                if m[y][x] == m[y][x + 1] == m[y + 1][x] == m[y + 1][x + 1]:
                    score += 3
        dark = sum(map(sum, m))
        score += abs(dark * 20 - n * n * 10) // (n * n) * 10  # 검은 칸 비율
        return score


def encode(text: str) -> list[list[bool]]:
    ver, words = _codewords(text.encode("utf-8"))
    best, best_score = None, None
    for mask in range(8):
        g = _Grid(ver)
        g.draw_function()
        g.draw_data(words)
        g.apply_mask(mask)
        g.draw_format(mask)
        s = g.penalty()
        if best_score is None or s < best_score:
            best, best_score = g, s
    return best.m
