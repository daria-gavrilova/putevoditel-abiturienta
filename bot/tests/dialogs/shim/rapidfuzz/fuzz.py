# exact equivalent of rapidfuzz.fuzz.ratio (normalized Indel similarity * 100)
def ratio(s1, s2, **kw):
    s1, s2 = str(s1), str(s2)
    n, m = len(s1), len(s2)
    if n + m == 0:
        return 100.0
    prev = [0] * (m + 1)
    for i in range(1, n + 1):
        cur = [0] * (m + 1)
        a = s1[i - 1]
        for j in range(1, m + 1):
            cur[j] = prev[j - 1] + 1 if a == s2[j - 1] else max(prev[j], cur[j - 1])
        prev = cur
    return 200.0 * prev[m] / (n + m)
